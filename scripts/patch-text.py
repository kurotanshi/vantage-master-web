"""Replace game strings in place from a TSV of: kind <TAB> english <TAB> translation.

kind = ansi   NUL-terminated string in the exe; translation is encoded as Big5 (cp950).
              It may use the NUL padding after the original. The game draws text with
              8 px per byte, so multi-line text (fixed-size text boxes) may be at most as
              wide (in bytes) as its longest original line, with no more lines than the
              original. Tight single-line labels are up to the translator.
       utf16  dialog/menu resource text; translation is space-padded to the same length
              so the resource layout does not shift.
       hex    code patch: english/translation are hex bytes of equal length; the pattern
              must occur exactly once.
Only whole strings match (not the tail of a longer one). An empty translation skips the row.
"\\n" and "\\r" in the TSV mean newline and carriage return. Every row must match, or the
build fails.

usage: python3 patch-text.py IN.exe OUT.exe table.tsv
"""
import csv
import re
import sys

ASCII = rb"[\x20-\x7e\r\n]"


def unescape(s: str) -> str:
    return s.replace("\\n", "\n").replace("\\r", "\r")


def check_layout(en: str, zh: str) -> None:
    en_lines, zh_lines = en.split("\n"), zh.split("\n")
    width = max(len(line) for line in en_lines)
    if len(zh_lines) > len(en_lines):
        raise ValueError(f"{len(zh_lines)} lines, max {len(en_lines)}: {en!r}")
    for line in zh_lines:
        if len(line.encode("cp950")) > width:
            raise ValueError(f"line {line!r} is wider than {width}: {en!r}")


def patch_ansi(data: bytes, en: str, zh: str) -> tuple[bytes, int]:
    if "\n" in en:
        check_layout(en, zh)
    new = zh.encode("cp950")
    pattern = re.compile(rb"(?<!" + ASCII + rb")" + re.escape(en.encode("ascii")) + rb"\x00+")

    def repl(m: re.Match) -> bytes:
        if len(new) >= len(m.group()):
            raise ValueError(f"translation is {len(new)} bytes, max {len(m.group()) - 1}: {en!r}")
        return new.ljust(len(m.group()), b"\0")

    return pattern.subn(repl, data)


def patch_utf16(data: bytes, en: str, zh: str) -> tuple[bytes, int]:
    if len(zh) > len(en):
        raise ValueError(f"translation is {len(zh)} chars, max {len(en)}: {en!r}")
    old = en.encode("utf-16-le") + b"\0\0"
    new = zh.ljust(len(en)).encode("utf-16-le") + b"\0\0"
    out, count, pos = bytearray(data), 0, 0
    while (i := data.find(old, pos)) >= 0:
        pos = i + 1
        # resource strings are word aligned; skip tails of longer strings
        if i % 2 or (i >= 2 and re.fullmatch(ASCII, data[i - 2:i - 1]) and data[i - 1] == 0):
            continue
        out[i:i + len(old)] = new
        count += 1
    return bytes(out), count


def patch(data: bytes, kind: str, en: str, zh: str) -> tuple[bytes, int]:
    if kind == "ansi":
        return patch_ansi(data, en, zh)
    if kind == "utf16":
        return patch_utf16(data, en, zh)
    if kind == "hex":
        old, new = bytes.fromhex(en), bytes.fromhex(zh)
        if len(old) != len(new) or data.count(old) != 1:
            raise ValueError(f"hex patch must be same length and match once: {en}")
        return data.replace(old, new), 1
    raise ValueError(f"unknown kind {kind!r}")


def main(src: str, dst: str, table: str) -> None:
    data = open(src, "rb").read()
    size = len(data)
    with open(table, encoding="utf-8", newline="") as f:
        for lineno, row in enumerate(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE), 1):
            if not row or row[0].startswith("#") or not row[2]:
                continue
            kind, en, zh = row
            try:
                data, count = patch(data, kind, unescape(en), unescape(zh))
            except (ValueError, UnicodeEncodeError) as e:
                sys.exit(f"{table}:{lineno}: {e}")
            if count == 0:
                sys.exit(f"{table}:{lineno}: not found: {en!r}")
    assert len(data) == size
    open(dst, "wb").write(data)


if __name__ == "__main__":
    main(*sys.argv[1:])
