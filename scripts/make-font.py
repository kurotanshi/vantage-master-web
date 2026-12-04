"""Rename a CJK font to PMingLiU so Wine's zh_TW defaults pick it up.

Under code page 950 Wine maps "MS Shell Dlg" to PMingLiU and links Tahoma etc. to
"MINGLIU.TTC,PMingLiu" (matched by file name and family), so a font shipped as
MINGLIU.TTC with that family name needs no further font configuration.

usage: python3 make-font.py IN.otf OUT
"""
import sys

from fontTools.ttLib import TTFont

FAMILY = "PMingLiU"
NAMES = {1: FAMILY, 3: FAMILY, 4: FAMILY, 6: FAMILY, 16: FAMILY}  # name IDs; 2 (style) stays "Regular"


def main(src: str, dst: str) -> None:
    font = TTFont(src)
    name = font["name"]
    for record in name.names:
        if record.nameID in NAMES:
            record.string = NAMES[record.nameID]
    font.save(dst)


if __name__ == "__main__":
    main(*sys.argv[1:])
