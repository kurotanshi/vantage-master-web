"""python3 scripts/test_scripts.py"""

import importlib.util
import pathlib
import struct
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lz = load("falcom_lz")
ps = load("patch-scripts")


def raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


# Literal bytes above 0x7F (Big5 lead bytes) round-trip, and so do repeated runs.
sample = b"\x00" * 40 + " <Hill> \nHi.\n".encode("ascii") + b"\x00" * 8
sample += b"\x29\x00\x00\x00" + "Name %M".encode("ascii") + b"\x00\x0a"
sample += "精靈主".encode("cp950") + b"\xe0\x81\xff"
assert lz.decompress(lz.compress(sample)) == sample
assert lz.decompress(lz.compress(b"")) == b""
# A chunk that starts with 0x00 is the bitstream image codec, not a script.
assert raises(lambda: lz.decompress(b"\x04\x00\x00\x00\x00"))


def archive(script: bytes, slot: int = 256) -> tuple[bytes, bytes]:
    packed = lz.compress(script)
    assert len(packed) <= slot
    count = 1
    directory = bytearray(b"LB DIR\x1a\x00" + struct.pack("<II", count, 0))
    name = b"MAP000  ._SC".ljust(16, b"\x00")
    directory += name + struct.pack("<IIIII", len(packed), slot, slot, 0, 16 + count * 4)
    data = bytearray(b"LB DAT\x1a\x00" + struct.pack("<II", count, 0))
    offset = 16 + count * 4
    data += struct.pack("<I", offset)
    data += packed + bytes(slot - len(packed))
    return bytes(directory), bytes(data)


script = b"Hill" + b"\x00" * 20
script += b" <Hill> \nA short line.\n" + b"\x00" * 30
script += b"\x29\x00\x00\x00Hello %M.\x00\x0a\x00\x00\x00"
directory, data = archive(script)
with tempfile.TemporaryDirectory() as tmp:
    folder = pathlib.Path(tmp)
    (folder / "D.DIR").write_bytes(directory)
    (folder / "D.DAT").write_bytes(data)
    table = folder / "t.tsv"
    table.write_text(
        "name\tHill\t丘陵\n"
        "help\t <Hill> \\nA short line.\\n\t <丘陵>\\n短短一行。\\n\n"
        "say\tHello %M.\t%M好。\n",
        encoding="utf-8",
    )
    ps.main(["patch-scripts.py", str(folder / "D.DIR"), str(folder / "D.DAT"), str(table)])
    out_dir = (folder / "D.DIR").read_bytes()
    out_dat = (folder / "D.DAT").read_bytes()
    compressed, _slot, _same, _stamp, offset = struct.unpack_from("<IIIII", out_dir, 32)
    text = lz.decompress(out_dat[offset : offset + compressed])
    assert text.startswith("丘陵".encode("cp950") + b"\x00")
    assert " <丘陵>\n短短一行。\n".encode("cp950") in text
    assert "%M好。".encode("cp950") in text
    assert b"Hello" not in text

    # A name longer than the slot, and a line that drops %M, both fail.
    wide = folder / "wide.tsv"
    wide.write_text("name\tHill\t" + "名" * 30 + "\n", encoding="utf-8")
    (folder / "D.DIR").write_bytes(directory)
    (folder / "D.DAT").write_bytes(data)
    try:
        ps.main(["patch-scripts.py", str(folder / "D.DIR"), str(folder / "D.DAT"), str(wide)])
        raise SystemExit("wide name should fail")
    except SystemExit as exc:
        assert "slot" in str(exc)

    dropped = folder / "drop.tsv"
    dropped.write_text("say\tHello %M.\t你好。\n", encoding="utf-8")
    (folder / "D.DIR").write_bytes(directory)
    (folder / "D.DAT").write_bytes(data)
    try:
        ps.main(["patch-scripts.py", str(folder / "D.DIR"), str(folder / "D.DAT"), str(dropped)])
        raise SystemExit("dropped %M should fail")
    except SystemExit as exc:
        assert "%M" in str(exc)

print("ok")
