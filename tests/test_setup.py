"""Redistributable tests. These fixtures do not use retail data."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pycdlib

import setup_port
from tools import lift_game, media


def record(name, target, content):
    return dict(path=name, target=target, size=len(content), sha256=sha256(content).hexdigest())


def fixture():
    return dict(id="example", title="Fixture", engine="Fixture.exe", volumes=[
        dict(label="FIRST", files=[record("Data/Engine.exe", "Fixture.exe", b"first")]),
        dict(label="SECOND", files=[record("Movie/Clip.dat", "Movie/Clip.dat", b"second")])
    ])


class Setup(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.work = Path(td.name).resolve()
        (self.work / "tmp").mkdir()
        self.cd1 = self.work / "one"
        (self.cd1 / "DATA").mkdir(parents=True)
        (self.cd1 / "DATA/engine.exe;1").write_bytes(b"first")
        self.cd2 = self.work / "two"
        (self.cd2 / "Movie").mkdir(parents=True)
        (self.cd2 / "Movie/Clip.dat").write_bytes(b"second")
        (self.cd2 / "README.TXT").write_text("Do not import")
        self.game = self.work / "game"

    def test_profiles(self):
        for name, counts in dict(indy=[19, 1], jkdf2=[30, 18], mots=[46, 22], droidworks=[32]).items():
            p = media.profile(name)
            self.assertEqual(counts, [len(v["files"]) for v in p["volumes"]])
            self.assertEqual(lift_game.digest(p), media.engine_row(p)["sha256"])
            self.assertEqual(len(set(lift_game.roots(p))), 3)
        v = media.profile("mots")["volumes"][1]
        self.assertEqual(v["label"], "JEDI_2")
        hashes = {r["path"]: r["sha256"] for r in v["files"]}
        for f in media.profile("jkdf2")["volumes"][1]["files"]:
            self.assertEqual(hashes[f["path"]], f["sha256"])
        with self.assertRaises(ValueError):
            media.profile("../indy")

    def test_game_records(self):
        records = list(setup_port.ROOT.glob(".recomp*.json"))
        games = {media.profile(i)["title"]: media.profile(i) for i in media.GAMES}
        self.assertEqual(len(records), len(games))
        for record in records:
            info = json.loads(record.read_text(encoding="utf-8"))
            p = games.pop(info["game"])
            self.assertEqual(info["type"], "recomp")
            self.assertEqual(info["original"]["revision"], p["edition"])
            engine, = info["original"]["files"]
            self.assertEqual(engine["name"], Path(p["engine"]).name)
            self.assertEqual(engine["size"], media.engine_row(p)["size"])
            self.assertRegex(engine["sha1"], r"^[0-9a-f]{40}$")
            self.assertRegex(engine["crc32"], r"^[0-9a-f]{8}$")
        self.assertFalse(games)

    def test_output_is_separate_and_fresh(self):
        with self.assertRaises(ValueError):
            setup_port.external(setup_port.ROOT / "somewhere")
        with self.assertRaises(FileExistsError):
            setup_port.external(self.work)
        self.assertEqual(setup_port.external(self.game), self.game)
        (self.work / ".git").touch()
        with self.assertRaises(ValueError):
            setup_port.external(self.game)

    def test_select_and_recheck(self):
        path = media.stage(self.game, fixture(), [self.cd1, self.cd2])
        media.verify(self.game, fixture())
        self.assertEqual(path.read_bytes(), b"first")
        self.assertFalse((self.game / "README.TXT").exists())
        with self.assertRaises(FileExistsError):
            media.stage(self.game, fixture(), [self.cd1, self.cd2])
        path.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            media.verify(self.game, fixture())

    def test_bare_exe_requires_lift(self):
        path = self.work / "original.exe"
        path.write_bytes(b"first")
        with self.assertRaises(ValueError):
            media.stage(self.game, fixture(), [path, self.cd2])
        self.assertEqual(media.stage(self.game, fixture(), [path], engine_only=True).read_bytes(), b"first")

    def test_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "FIRST, SECOND"):
            media.check_inputs(fixture(), [self.cd1], False)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            media.stage(self.game, fixture(), [self.cd2, self.cd1])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            media.put(BytesIO(b"wrong"), self.game, fixture()["volumes"][0]["files"][0])
        self.assertEqual(list(self.game.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "long"):
            media.verify_stream(BytesIO(b"xxxxxx"), fixture()["volumes"][0]["files"][0])
        (self.cd1 / "DATA/ENGINE.EXE;2").write_bytes(b"more")
        with self.assertRaises(ValueError):
            media.folder_reader(self.cd1)("data/engine.exe")

    def test_no_path_aliases(self):
        for name in ("", ".", "..", "Data//x", "Data/a/../b", "C:/x", "Data/x:ads", "CON",
                     "Data\\x", "/absolute", "a/./b", "a/aux.txt", "renamed. ", "a\nb"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                media.safe_name(name)
        for path in (setup_port.ROOT / "work", self.cd1):
            with self.assertRaises((ValueError, FileExistsError)):
                setup_port.external(path)
        (self.work / ".git").write_text("placeholder")
        with self.assertRaisesRegex(ValueError, "outside Git"):
            setup_port.external(self.work / "a" / "build")

    def test_iso_volume_and_last_extent(self):
        path = self.work / "entire.iso"
        img = pycdlib.PyCdlib()
        img.new(vol_ident="FIRST")
        img.add_directory(iso_path="/DATA")
        img.add_fp(BytesIO(b"first"), 5, iso_path="/DATA/ENGINE.EXE;1")
        img.write(str(path))
        img.close()
        with media.reader(path, "first", self.work) as op:
            with op("Data/engine.exe") as data:
                self.assertEqual(data.read(500), b"first")
                self.assertEqual(data.read(500), b"")
        with self.assertRaisesRegex(ValueError, "disc order"):
            with media.reader(path, "SECOND", self.work):
                pass
        with path.open("r+b") as stream:
            stream.truncate(path.stat().st_size - 2048)
        with self.assertRaisesRegex(ValueError, "Truncated"):
            with media.reader(path, "FIRST", self.work):
                pass

    def test_raw_sectors(self):
        prefix = b"\0" + b"\xff"*10 + b"\0" + b"\0\2\0\1"
        block = prefix + b"x"*2048 + bytes(288)
        out = BytesIO()
        media.unpack_mode1(BytesIO(block * 257), out)
        self.assertEqual(out.read(), b"x"*2048*257)
        for track in (block[:-1], bytes(2352), block[:15] + b"\2" + block[16:]):
            with self.assertRaises(ValueError):
                media.unpack_mode1(BytesIO(track), BytesIO())

    def test_archive_pin_precedes_unpack(self):
        wrong = self.work / "wrong.zip"
        wrong.write_bytes(b"not the toolkit")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            setup_port.toolkit(self.work, wrong)
        self.assertFalse((self.work / "toolkit").exists())

    def test_early_exit_is_not_startup(self):
        self.game.mkdir()
        with patch("setup_port.subprocess.run") as run:
            run.return_value.returncode = 0
            with self.assertRaisesRegex(ValueError, "execution evidence"):
                setup_port.run_player(self.work, "Dummy.exe", "--startup")

    def prepare_smoke(self):
        self.game.mkdir()
        (self.game / "profile").write_bytes(b"original")
        (self.work / "build").mkdir()
        (self.work / "build/Dummy.exe").write_bytes(b"program")
        return self.work / "proof"

    def test_smoke_timeout_closes_private_run(self):
        proof = self.prepare_smoke()

        def timeout(command, *, cwd, timeout, **kwargs):
            self.assertEqual(command, [proof / "Check.exe", "--smoke"])
            self.assertEqual(cwd, proof / "game")
            self.assertTrue((proof / "smoke.allow").is_file())
            self.assertGreater(timeout, 360)
            (cwd / "profile").write_bytes(b"test")
            raise subprocess.TimeoutExpired(command, timeout)

        with patch("setup_port.subprocess.run", side_effect=timeout):
            with self.assertRaises(subprocess.TimeoutExpired):
                setup_port.run_player(self.work, "Dummy.exe", "--smoke")
        self.assertFalse((proof / "smoke.allow").exists())
        self.assertEqual((self.game / "profile").read_bytes(), b"original")

    def test_zero_exit_with_no_render_cannot_pass_smoke(self):
        proof = self.prepare_smoke()
        with patch("setup_port.subprocess.run") as run:
            run.return_value.returncode = 0
            with self.assertRaisesRegex(ValueError, "execution evidence"):
                setup_port.run_player(self.work, "Dummy.exe", "--smoke")
        self.assertFalse((proof / "smoke.allow").exists())

    def test_dispatch_header_is_per_image(self):
        for name in media.GAMES:
            p = media.profile(name)
            entries = sorted(lift_game.roots(p))
            lift_game.write_dispatch(self.work, entries, p)
            header = (self.work / "game_profile.h").read_text()
            self.assertIn(f"GAME_{name.upper()} 1", header)
            self.assertIn(f'ENGINE "{p["engine"]}"', header)
            self.assertIn("N_DISPATCH 3u", header)
            self.assertIn(lift_game.digest(p), header)

    def test_unexpected_catalog_is_rejected(self):
        with patch("tools.lift_game.indy_switch", return_value={7}):
            for funcs in ([], [{"address": 7, "calls_to": []}, {"address": 1, "calls_to": [7]}]):
                with self.assertRaisesRegex(ValueError, "exclusions"):
                    lift_game.clean_catalog(None, {"functions": funcs}, "indy")


if __name__ == "__main__":
    unittest.main()
