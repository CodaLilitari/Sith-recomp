"""Build a local Sith reference player from your own supported CD data."""
import argparse
from hashlib import sha256
from importlib.metadata import version, PackageNotFoundError
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.dont_write_bytecode = True
from tools import build_host, lift_game, media

ROOT = Path(__file__).resolve().parent
PIN_URL = "https://codeload.github.com/CodaLilitari/pcrecomp/zip/" + lift_game.PIN


def external(path):
    target = Path(path).expanduser().resolve()
    if target.is_relative_to(ROOT) or ROOT.is_relative_to(target):
        raise ValueError("Choose a separate directory outside the source checkout.")
    for parent in [target, *target.parents]:
        if (parent / ".git").exists():
            raise ValueError(f"Keep builds outside Git checkouts: {parent}")
    if target.exists():
        raise FileExistsError("Choose a new work directory. Existing builds and saves are left alone.")
    return target


def dependencies():
    for spec in (ROOT / "requirements.txt").read_text().splitlines():
        name, want = spec.split("==")
        if version(name) != want:
            raise ValueError(f"Expected {spec}. Install requirements.txt in a clean environment.")


def toolkit(work, archive):
    if not archive:
        archive = work / "pcrecomp.zip"
        print("Fetching the pinned PCRecomp toolkit.", flush=True)
        with urllib.request.urlopen(PIN_URL, timeout=60) as src, archive.open("xb") as dest:
            for _ in range(16):
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dest.write(chunk)
            else:
                raise ValueError("Unexpectedly large PCRecomp archive.")
    folder = work / "toolkit"
    # Check the complete archive before importing or extracting any toolkit code.
    with archive.open("rb") as source:
        if sha256(source.read(16 * 1024 * 1024 + 1)).hexdigest() != lift_game.ARCHIVE_SHA:
            raise ValueError("Toolchain archive SHA-256 mismatch.")
        with zipfile.ZipFile(source) as z:
            for name in z.namelist():
                if (not name.startswith("pcrecomp-" + lift_game.PIN + "/")
                        or ".." in PurePosixPath(name).parts or ":" in name or "\\" in name):
                    raise ValueError("Invalid PCRecomp archive layout.")
            z.extractall(folder)
    return folder / ("pcrecomp-" + lift_game.PIN)


def run_player(work, player, mode):
    proof = work / "proof"
    proof.mkdir(exist_ok=True)
    program = work / "build" / player
    game = work / "game"
    if mode == "--smoke":
        # Do not mix synthetic input, session mute, profile or configuration with play.
        game = proof / "game"
        shutil.copytree(work / "game", game)
        program = proof / "Check.exe"
        shutil.copyfile(work / "build" / player, program)
    env = dict(os.environ)
    env.pop("NATIVE32_HEADLESS", None)
    output = proof / (mode[2:] + ".log")
    print(f"Running {mode}. Details in {output}", flush=True)
    with output.open("xb") as log:
        marker = proof / "smoke.allow" if mode == "--smoke" else None
        if marker:
            marker.touch(exist_ok=False)
        try:
            rec = subprocess.run([program, mode], cwd=game, stdout=log, env=env,
                                 stderr=subprocess.STDOUT, timeout=425 if marker else 165)
        finally:
            if marker:
                marker.unlink(missing_ok=True)
    rec.check_returncode()
    content = output.read_text(encoding="utf-8", errors="replace")
    expected = {"--verify": ("Verified SHA-256",),
                "--startup": ("Translated PE entry", "Translated WinMain"),
                "--smoke": ("Translated PE entry", "Translated WinMain", "Engine startup",
                            "Smoke rendered", "Exit 0. Entry=1 WinMain=1 startup=1")}
    if any(x not in content for x in expected[mode]):
        raise ValueError(f"Missing {mode} execution evidence. See {output}.")
    if mode == "--smoke":
        frame = proof / "frame.bmp"
        if frame.stat().st_size != 54 + 640 * 480 * 4:
            raise ValueError("Unexpected private capture size.")
        print(f"Inspect the private guest frame at {frame}.", flush=True)


def launcher(work, player):
    if not player.isascii() or not player.removesuffix(".exe").isalnum() or not player.endswith(".exe"):
        raise ValueError("Invalid host executable name.")
    lines = [
        "@echo off", "setlocal DisableDelayedExpansion", 'pushd "%~dp0game" || exit /b 1',
        'set "TEMP=%~dp0tmp"', 'set "TMP=%~dp0tmp"', f'"..\\build\\{player}" --play',
        'set "rc=%errorlevel%"', "popd", 'if not "%rc%"=="0" echo Game returned %rc%.',
        "exit /b %rc%", "",
    ]
    (work / "Play.cmd").write_bytes("\r\n".join(lines).encode("ascii"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", choices=media.GAMES, help="Choose a retail profile.")
    parser.add_argument("discs", nargs="+", type=Path, help="Disc folders, ISOs or MODE1 data tracks")
    parser.add_argument("--work", type=Path, required=True, help="New output directory outside Git")
    parser.add_argument("--toolkit-zip", type=Path, help="Offline archive of the pinned PCRecomp commit")
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument("--stage-only", action="store_true", help="Verify and copy the listed files only")
    stage.add_argument("--lift-only", action="store_true", help="Translate only. Supply one first disc or engine EXE")
    stage.add_argument("--smoke", action="store_true", help="Test a private copy after building and save one frame")
    args = parser.parse_args(argv)
    if sys.maxsize < 2**32 or sys.version_info < (3, 10):
        parser.error("Use a 64-bit Python 3.10 or newer.")
    info = media.profile(args.game)
    work = external(args.work)
    build = not args.lift_only and not args.stage_only
    if build:
        if os.name != "nt":
            parser.error("Use Windows for a player, or choose --lift-only or --stage-only.")
        if not str(work).isascii() or len(str(work)) > 90:
            parser.error("Use a short ASCII work path (at most 90 characters) for legacy file APIs.")
        build_host.check_compiler()
    sources = [p.expanduser().resolve(strict=True) for p in args.discs]
    media.check_inputs(info, sources, args.lift_only)
    if any(work.is_relative_to(s) for s in sources):
        raise ValueError("Choose a work directory outside your disc folders.")
    offline = args.toolkit_zip.expanduser().resolve(strict=True) if args.toolkit_zip else None
    dependencies()
    work.mkdir(parents=True)
    scratch = work / "tmp"
    scratch.mkdir()
    os.environ.update(TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch),
                      PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    tempfile.tempdir = str(scratch)
    print(f"{info['title']} ({info['edition']})", flush=True)
    game = work / "game"
    exe = media.stage(game, info, sources, engine_only=args.lift_only)
    if args.stage_only:
        media.verify(game, info)
        return
    kit = toolkit(work, offline)
    lift_game.translate(work, kit, exe, info)
    print(f"Translation report: {work / 'lift.json'}", flush=True)
    if args.lift_only:
        return
    player = info["player"]
    build_host.build(work, kit, player)
    media.verify(game, info)
    for option in ("--verify", "--startup"):
        run_player(work, player, option)
    launcher(work, player)
    print(f"Ready: {work / 'Play.cmd'}", flush=True)
    if args.smoke:
        run_player(work, player, "--smoke")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, PackageNotFoundError, subprocess.SubprocessError,
            zipfile.BadZipFile) as exc:
        sys.exit(f"Setup failed: {exc}")
