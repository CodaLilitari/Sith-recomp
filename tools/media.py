"""Stage only the files named and hashed in the selected retail CD profile."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from tempfile import NamedTemporaryFile, TemporaryFile

PROFILES = Path(__file__).resolve().parents[1] / "profiles"
GAMES = ("indy", "jkdf2", "mots", "droidworks")
BLOCK = 1024 * 1024


def safe_name(name):
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or str(path) != name
            or any(ord(c) < 32 or c in '\\:*?"<>|' for c in name)
            or any(p in (".", "..") or p.endswith((" ", ".")) or
                   PureWindowsPath(p).is_reserved() for p in path.parts)):
        raise ValueError(f"Invalid media path {name!r}.")
    return path


def destination(row):
    return row.get("target", row["path"])


def profile(game):
    if game not in GAMES:
        raise ValueError("Unknown game.")
    info = json.loads((PROFILES / (game + ".json")).read_text(encoding="utf-8"))
    player = safe_name(info["player"])
    if (info["id"] != game or len(player.parts) != 1 or player.suffix != ".exe"
            or not info["volumes"]):
        raise ValueError("Invalid game profile.")
    targets, folders = set(), set()
    for disc in info["volumes"]:
        seen = set()
        for row in disc["files"]:
            key = str(safe_name(row["path"])).casefold()
            target = safe_name(destination(row).casefold())
            if key in seen or target in targets or target in folders or targets.intersection(target.parents):
                raise ValueError(f"Conflicting profile paths for {row['path']}.")
            if (not re.fullmatch("[a-f0-9]{64}", row["sha256"])
                    or not isinstance(row["size"], int) or row["size"] <= 0):
                raise ValueError(f"Invalid fingerprint for {row['path']}.")
            seen.add(key)
            targets.add(target)
            folders.update(target.parents)
    engine_row(info)
    return info


def engine_row(info):
    rows = [r for r in info["volumes"][0]["files"] if destination(r) == info["engine"]]
    if len(rows) != 1:
        raise ValueError("Expected one engine on the first disc.")
    return rows[0]


def file_key(name):
    # ISO 9660 file version numbers are absent in some extracted trees.
    return re.sub(r";[0-9]+$", "", name).casefold()


def unique(items, part, parent):
    matches = [item for name, item in items if file_key(name) == file_key(part)]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {part} in {parent}.")
    return matches[0]


def folder_reader(source):
    def op(name):
        path = source
        for part in safe_name(name).parts:
            child = unique(((x.name, x) for x in path.iterdir()), part, path)
            path = child.resolve(strict=True)
            if not path.is_relative_to(source):
                raise ValueError(f"File points outside the supplied disc: {name}")
        if not path.is_file():
            raise ValueError(f"Missing disc file: {name}")
        return path.open("rb")

    return op


def unpack_mode1(track, image):
    """Accept a single raw data track. Audio and mixed-sector images are unsupported."""
    sync = b"\x00" + b"\xff" * 10 + b"\x00"
    while data := track.read(2352 * 256):
        if len(data) % 2352:
            raise ValueError("Incomplete raw CD sector.")
        block = bytearray()
        for start in range(0, len(data), 2352):
            if data[start:start + 12] != sync or data[start + 15] != 1:
                raise ValueError("Expected a single MODE1/2352 data track.")
            block.extend(data[start + 16:start + 2064])
        image.write(block)
    image.seek(0)


@contextmanager
def iso_image(source, scratch):
    with source.open("rb") as inp:
        if source.suffix.casefold() == ".bin":
            with TemporaryFile(dir=scratch) as image:
                unpack_mode1(inp, image)
                yield image
        elif source.suffix.casefold() == ".iso":
            yield inp
        else:
            raise ValueError("Use a disc folder, ISO or a separate MODE1/2352 .bin data track.")


class Extent:
    """A bounded view of one contiguous file in an open ISO."""

    def __init__(self, stream, offset, size):
        stream.seek(offset)
        self.stream = stream
        self.remaining = size

    def read(self, count):
        data = self.stream.read(min(count, self.remaining))
        self.remaining -= len(data)
        return data


@contextmanager
def reader(source, label, scratch):
    source = source.resolve(strict=True)
    if source.is_dir():
        yield folder_reader(source)
        return

    import pycdlib
    with iso_image(source, scratch) as image:
        length = image.seek(0, 2)
        image.seek(0)
        iso = pycdlib.PyCdlib()
        iso.open_fp(image)
        try:
            actual = iso.pvd.volume_identifier.decode("ascii").rstrip(" \x00")
            if actual.casefold() != label.casefold():
                raise ValueError(f"Expected {label}, found {actual}. Check the disc order.")
            limit = iso.pvd.space_size * 2048
            if iso.logical_block_size != 2048 or length < limit or length % 2048:
                raise ValueError(f"Truncated or unsupported CD image for {label}.")

            @contextmanager
            def op(name):
                parent = "/"
                for part in safe_name(name).parts:
                    children = iso.list_children(iso_path=parent)
                    rec = unique(((x.file_identifier().decode("ascii"), x) for x in children
                                  if not x.is_dot() and not x.is_dotdot()), part, parent)
                    parent = parent.rstrip("/") + "/" + rec.file_identifier().decode("ascii")
                offset = rec.extent_location() * 2048
                if (not rec.is_file() or rec.file_unit_size or rec.interleave_gap_size or rec.xattr_len
                        or rec.data_continuation or rec.file_flags & 0x80 or offset < 0
                        or offset + rec.data_length > limit):
                    raise ValueError(f"Unexpected or incomplete ISO extent for {name}.")
                yield Extent(image, offset, rec.data_length)

            yield op
        finally:
            iso.close()


def verify_stream(src, row, out=None):
    h = sha256()
    size = 0
    while data := src.read(BLOCK):
        size += len(data)
        if size > row["size"]:
            raise ValueError(f"File too long: {row['path']}.")
        h.update(data)
        if out is not None:
            out.write(data)
    if size != row["size"] or h.hexdigest() != row["sha256"]:
        raise ValueError(f"Wrong size or SHA-256 for {row['path']}. Check the disc edition.")


def put(src, root, row):
    target = root / safe_name(destination(row))
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.parent.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Invalid output location for {target.name}.")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Refusing to overwrite {target}.")
    f = NamedTemporaryFile(dir=target.parent, delete=False)
    path = Path(f.name)
    try:
        with f:
            verify_stream(src, row, f)
        path.rename(target)
    finally:
        path.unlink(missing_ok=True)


def check_inputs(info, sources, engine_only):
    volumes = info["volumes"][:1] if engine_only else info["volumes"]
    if len(sources) != len(volumes):
        labels = ", ".join(v["label"] for v in volumes)
        raise ValueError(f"Supply these discs in order for {info['title']}: {labels}.")
    if not engine_only and any(x.is_file() and x.suffix.lower() == ".exe" for x in sources):
        raise ValueError("An engine EXE alone is only sufficient for --lift-only.")
    return volumes


def stage(game, info, sources, *, engine_only=False):
    volumes = check_inputs(info, sources, engine_only)
    game.mkdir()
    for volume, source in zip(volumes, sources):
        rows = [engine_row(info)] if engine_only else volume["files"]
        if engine_only and source.is_file() and source.suffix.lower() == ".exe":
            with source.open("rb") as f:
                put(f, game, rows[0])
        else:
            with reader(source, volume["label"], game.parent / "tmp") as op:
                for row in rows:
                    with op(row["path"]) as src:
                        put(src, game, row)
        print(f"Verified {len(rows)} files from {volume['label']}.", flush=True)
    if not engine_only and info["id"] == "indy":
        for name in ("SaveGames", "ScreenShots"):
            (game / name).mkdir()
    return game / info["engine"]


def verify(game, info):
    for volume in info["volumes"]:
        for row in volume["files"]:
            path = game / safe_name(destination(row))
            if not path.resolve().is_relative_to(game.resolve()):
                raise ValueError(f"Unexpected link at {path}.")
            with path.open("rb") as f:
                verify_stream(f, row)
