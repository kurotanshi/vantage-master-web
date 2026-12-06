"""Rename a CJK font to PMingLiU so Wine's zh_TW defaults pick it up.

Under code page 950 Wine maps "MS Shell Dlg" to PMingLiU and links Tahoma etc. to
"MINGLIU.TTC,PMingLiu" (matched by file name and family), so a font shipped as
MINGLIU.TTC with that family name needs no further font configuration.

usage: python3 make-font.py ZhengGeDianHei-16.ttf OUT
"""
import sys

from fontTools.ttLib import TTFont

FAMILY = "PMingLiU"
NAMES = {1: FAMILY, 3: FAMILY, 4: FAMILY, 6: FAMILY, 16: FAMILY}  # name IDs; 2 (style) stays "Regular"


def main(src: str, dst: str) -> None:
    font = TTFont(src)
    # The game asks GDI for a positive 16 px cell height. Match the typeface's
    # em to that cell so each dot occupies one pixel at its native size.
    metrics = font["OS/2"]
    # Wine uses these flags to decode TextOutA. The upstream font advertises
    # only CP936, while the game's translated strings are encoded in CP950.
    metrics.ulCodePageRange1 = 1 << 20  # Traditional Chinese (Big5)
    metrics.usWinAscent = font["hhea"].ascent = metrics.sTypoAscender
    metrics.usWinDescent = -metrics.sTypoDescender
    font["hhea"].descent = metrics.sTypoDescender
    name = font["name"]
    for record in name.names:
        if record.nameID in NAMES:
            record.string = NAMES[record.nameID]
    font.save(dst)


if __name__ == "__main__":
    main(*sys.argv[1:])
