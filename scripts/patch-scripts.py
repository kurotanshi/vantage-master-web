"""Replace strings in Vantage Master V2 ._SC scripts inside an LB DIR/DAT pair.

The scripts are Falcom byte-LZ chunks (see scripts/falcom_lz.py). Map names and
the two description blocks in DATA10 sit in fixed buffers padded with NULs.
Scenario lines in DATA09 follow the opcode 29 00 00 00 and end at the next NUL.
Big5 is written only as literal bytes, so lead bytes (>= 0x81) are not opcodes.

Table rows are ``kind <TAB> english <TAB> chinese`` (``\\n`` / ``\\r`` escapes,
``#`` comments, empty chinese skips the row):

    name   leading C string (the map or master name). Must fit the NUL-padded slot.
    help   one description block, including its `` <Title>`` header. The Big5 text
           must fit in the original block, each line at most 66 bytes (the widest
           line the game ships, drawn at 8 px per byte), and no extra lines.
    say    one scenario line. Big5 must be no longer than the English, so the
           dialogue box cannot grow. A line that contains ``%M`` (the player's
           name) must still contain it.

Every non-empty row has to match at least once or the build fails. Offsets in
the archive stay put: a recompressed chunk must fit the entry's existing slot.

usage: python3 patch-scripts.py DIR DAT [DIR DAT ...] table.tsv
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import importlib.util

_LZ_PATH = Path(__file__).with_name("falcom_lz.py")
_spec = importlib.util.spec_from_file_location("falcom_lz", _LZ_PATH)
if _spec is None or _spec.loader is None:
    raise ImportError(f"cannot load {_LZ_PATH}")
_lz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lz)

# Widest description line in the shipping scripts. The battle window draws 8 px per byte.
HELP_LINE_BYTES = 66
# Byte after a scenario string: another line, a newline opcode, or opcode 0x16.
_SAY_NEXT = frozenset((0x29, 0x0A, 0x16))
_SAY_MARK = b"\x29\x00\x00\x00"
_ENTRY = 36
_NAME_LEN = 16


def unescape(text: str) -> str:
    return text.replace("\\n", "\n").replace("\\r", "\r")


def _encode(text: str, where: str) -> bytes:
    try:
        return text.encode("cp950")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{where}: not Big5: {text!r}") from exc


def load_table(path: str) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    with open(path, encoding="utf-8", newline="") as handle:
        for lineno, row in enumerate(csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE), 1):
            if not row or row[0].startswith("#") or len(row) < 3 or not row[2]:
                continue
            kind, english, chinese = row[0], unescape(row[1]), unescape(row[2])
            if kind not in ("name", "help", "say"):
                raise ValueError(f"{path}:{lineno}: unknown kind {kind!r}")
            if kind == "say" and ("\n" in chinese or "\x00" in chinese):
                raise ValueError(f"{path}:{lineno}: scenario lines stay on one line")
            rows.append((kind, english, chinese))
    return rows


def _read_entries(directory: bytes) -> tuple[bytes, list[bytearray]]:
    if directory[:6] != b"LB DIR":
        raise ValueError("not an LB DIR")
    count = int.from_bytes(directory[8:12], "little")
    header = directory[:16]
    entries = [bytearray(directory[16 + index * _ENTRY : 16 + (index + 1) * _ENTRY]) for index in range(count)]
    if 16 + count * _ENTRY != len(directory):
        raise ValueError("directory size does not match the entry count")
    return header, entries


def _entry_name(entry: bytes) -> str:
    return entry[:_NAME_LEN].split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def _slot(entry: bytes) -> tuple[int, int, int]:
    compressed, slot, _same, _stamp, offset = (
        int.from_bytes(entry[16 + word * 4 : 20 + word * 4], "little") for word in range(5)
    )
    return compressed, slot, offset


def _set_compressed(entry: bytearray, size: int) -> None:
    entry[16:20] = size.to_bytes(4, "little")


def patch_name(data: bytearray, names: dict[str, bytes]) -> set[tuple[str, str]]:
    """Replace the leading C string when it is a known map or master name."""
    end = data.find(0)
    if end < 0:
        return set()
    slot = end
    while slot < len(data) and data[slot] == 0:
        slot += 1
    try:
        english = data[:end].decode("ascii")
    except UnicodeDecodeError:
        return set()
    new = names.get(english)
    if new is None:
        return set()
    if len(new) >= slot:
        raise ValueError(f"name {english!r} is {len(new)} bytes, slot holds {slot - 1}")
    data[:slot] = new + bytes(slot - len(new))
    return {("name", english)}


def patch_help(data: bytearray, helps: dict[str, str]) -> set[tuple[str, str]]:
    """Replace NUL-terminated description blocks. Longer keys win when one is a prefix."""
    found: set[tuple[str, str]] = set()
    for english in sorted(helps, key=len, reverse=True):
        old = english.encode("ascii")
        start = 0
        while True:
            at = data.find(old, start)
            if at < 0:
                break
            if at + len(old) >= len(data) or data[at + len(old)] != 0:
                start = at + 1
                continue
            block = at + len(old)
            while block < len(data) and data[block] == 0:
                block += 1
            chinese = helps[english]
            old_lines = english.split("\n")
            new_lines = chinese.split("\n")
            if len(new_lines) > len(old_lines):
                raise ValueError(f"help grew from {len(old_lines)} to {len(new_lines)} lines: {english[:40]!r}")
            for line in new_lines:
                width = len(line.encode("cp950"))
                if width > HELP_LINE_BYTES:
                    raise ValueError(f"help line is {width} bytes, max {HELP_LINE_BYTES}: {line!r}")
            new = _encode(chinese, "help")
            if len(new) >= block - at:
                raise ValueError(f"help is {len(new)} bytes, block holds {block - at - 1}: {english[:40]!r}")
            data[at:block] = new + bytes(block - at - len(new))
            found.add(("help", english))
            start = block
    return found


def patch_say(data: bytearray, says: dict[str, bytes]) -> set[tuple[str, str]]:
    """Replace scenario lines. Matches are applied from the end so earlier offsets stay valid."""
    found: set[tuple[str, str]] = set()
    spans: list[tuple[int, int, str]] = []
    index = 0
    while True:
        at = data.find(_SAY_MARK, index)
        if at < 0:
            break
        end = data.find(b"\x00", at + 4)
        if end < 0:
            break
        nxt = data[end + 1] if end + 1 < len(data) else 0
        index = end + 1
        if nxt not in _SAY_NEXT:
            continue
        raw = data[at + 4 : end]
        try:
            english = raw.decode("ascii")
        except UnicodeDecodeError:
            continue
        if english not in says:
            continue
        spans.append((at + 4, end, english))
    for start, end, english in reversed(spans):
        new = says[english]
        if len(new) > end - start:
            raise ValueError(f"line is {len(new)} bytes, original is {end - start}: {english!r}")
        if b"%M" in data[start:end] and b"%M" not in new:
            raise ValueError(f"line drops %M: {english!r}")
        data[start:end] = new
        found.add(("say", english))
    return found


def patch_bytes(
    data: bytes, names: dict[str, bytes], helps: dict[str, str], says: dict[str, bytes]
) -> tuple[bytes, set[tuple[str, str]]]:
    buf = bytearray(data)
    found = patch_name(buf, names) | patch_help(buf, helps) | patch_say(buf, says)
    return bytes(buf), found


def patch_archive(
    directory: Path, archive: Path, names: dict[str, bytes], helps: dict[str, str], says: dict[str, bytes]
) -> set[tuple[str, str]]:
    header, entries = _read_entries(directory.read_bytes())
    data = bytearray(archive.read_bytes())
    if data[:6] != b"LB DAT":
        raise ValueError(f"{archive} is not an LB DAT")
    found: set[tuple[str, str]] = set()
    for entry in entries:
        name = _entry_name(entry)
        compressed, slot, offset = _slot(entry)
        if compressed == 0 or not name.endswith("._SC"):
            continue
        blob = bytes(data[offset : offset + compressed])
        if len(blob) != compressed:
            raise ValueError(f"{name}: truncated at {offset}")
        text = _lz.decompress(blob)
        patched, hit = patch_bytes(text, names, helps, says)
        found |= hit
        if patched == text:
            continue
        packed = _lz.compress(patched)
        if len(packed) > slot:
            raise ValueError(f"{name}: compressed to {len(packed)} bytes, slot is {slot}")
        data[offset : offset + slot] = packed + bytes(slot - len(packed))
        _set_compressed(entry, len(packed))
    directory.write_bytes(header + b"".join(entries))
    archive.write_bytes(data)
    return found


def main(argv: list[str]) -> None:
    if len(argv) < 4 or len(argv) % 2 != 0:
        sys.exit("usage: patch-scripts.py DIR DAT [DIR DAT ...] table.tsv")
    table = argv[-1]
    try:
        rows = load_table(table)
    except (OSError, ValueError, csv.Error) as exc:
        sys.exit(f"{table}: {exc}")
    names = {en: _encode(zh, "name") for kind, en, zh in rows if kind == "name"}
    helps = {en: zh for kind, en, zh in rows if kind == "help"}
    says = {en: _encode(zh, "say") for kind, en, zh in rows if kind == "say"}
    found: set[tuple[str, str]] = set()
    pairs = argv[1:-1]
    try:
        for index in range(0, len(pairs), 2):
            found |= patch_archive(Path(pairs[index]), Path(pairs[index + 1]), names, helps, says)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    for kind, english, _chinese in rows:
        if (kind, english) not in found:
            sys.exit(f"{table}: not found: {kind} {english[:80]!r}")
    print(f"patched {len(found)} strings")


if __name__ == "__main__":
    main(sys.argv)
