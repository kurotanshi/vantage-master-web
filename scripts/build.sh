#!/usr/bin/env bash
# Build the browser version into dist/.
#   scripts/build.sh /path/to/VMOnline.exe
# Needs: curl, zip, 7zz, fluidsynth, ffmpeg  (brew install sevenzip fluid-synth ffmpeg),
#        python3 with fontTools  (pip3 install fonttools)
set -euo pipefail

BW_TAG="26R1.0"
BW_ZIP="Boxedwine26R1Web.zip"
BW_URL="https://github.com/danoon2/Boxedwine/releases/download/${BW_TAG}/${BW_ZIP}"
SF2_URL="https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/684543d5e5efaef08d02be50dcda8d552478fa60/GeneralUser-GS.sf2"
FONT_RELEASE="https://github.com/yzdnn/ZhengGeDianHei-16/releases/download/v1.1.0"
FONT_LICENSE_URL="https://raw.githubusercontent.com/yzdnn/ZhengGeDianHei-16/v1.1.0/OFL.txt"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$ROOT/VMOnline.exe}"
CACHE="$ROOT/.cache"
DIST="$ROOT/dist"

[[ -f "$SRC" ]] || { echo "找不到遊戲檔: $SRC" >&2; exit 1; }
for cmd in curl zip 7zz fluidsynth ffmpeg; do
  command -v "$cmd" >/dev/null || { echo "缺少 $cmd (brew install sevenzip fluid-synth ffmpeg)" >&2; exit 1; }
done
python3 -c 'import fontTools' 2>/dev/null || { echo "缺少 fontTools (pip3 install fonttools)" >&2; exit 1; }

mkdir -p "$CACHE"
[[ -f "$CACHE/$BW_ZIP" ]] || curl -fL -o "$CACHE/$BW_ZIP" "$BW_URL"
[[ -f "$CACHE/GeneralUser-GS.sf2" ]] || curl -fL -o "$CACHE/GeneralUser-GS.sf2" "$SF2_URL"
[[ -f "$CACHE/ZhengGeDianHei-16.ttf" ]] || curl -fL -o "$CACHE/ZhengGeDianHei-16.ttf" "$FONT_RELEASE/ZhengGeDianHei-16.ttf"
[[ -f "$CACHE/ZhengGeDianHei-16-OFL.txt" ]] || curl -fL -o "$CACHE/ZhengGeDianHei-16-OFL.txt" "$FONT_LICENSE_URL"

rm -rf "$DIST" "$CACHE/bw" "$CACHE/game"
7zz x -y -o"$CACHE/bw" "$CACHE/$BW_ZIP" 'SingleThreaded/*' >/dev/null
7zz x -y -o"$CACHE/game" "$SRC" >/dev/null

mkdir -p "$DIST"
cp "$CACHE"/bw/SingleThreaded/{boxedwine.html,boxedwine.js,boxedwine.wasm,boxedwine.zip,boxedwine-shell.js,boxedwine.css} "$DIST/"
cp "$ROOT"/web/* "$DIST/"
# Stock Wine registry; vm.js seeds it on first run (see patchRegistry).
unzip -p "$DIST/boxedwine.zip" home/username/.wine/system.reg > "$DIST/system.reg"
# index.html = upstream page + our vm.js, which must run before boxedwine.js.
sed -e 's#<script async#<script src="vm.js"></script>\
<script async#' \
    -e 's#</head>#<link rel="stylesheet" href="vm.css"></head>#' \
    -e 's#<title>BoxedWine</title>#<title>Vantage Master V2</title>#' \
    "$DIST/boxedwine.html" > "$DIST/index.html"

# App zip: folder name must match the zip name so the shell sets the working dir to it.
mv "$CACHE/game/VMO_WIN" "$CACHE/game/vmv2"
(cd "$CACHE/game" && zip -qr -X "$DIST/vmv2.zip" vmv2)

# Traditional Chinese (?lang=zh): same game with translated/patched exe, plus a CJK font
# named the way Wine's zh_TW defaults expect (see scripts/make-font.py).
# ponytail: vmv2zh.zip repeats the whole 19 MB game for one changed exe; overlay just the exe
# if download size matters.
cp -R "$CACHE/game/vmv2" "$CACHE/game/vmv2zh"
python3 "$ROOT/scripts/patch-text.py" "$CACHE/game/vmv2/vmv2.exe" "$CACHE/game/vmv2zh/vmv2.exe" "$ROOT/i18n/zh_TW.tsv"
# Map names, map help and scenario lines live in compressed ._SC scripts.
python3 "$ROOT/scripts/patch-scripts.py" \
  "$CACHE/game/vmv2zh/DATA10.DIR" "$CACHE/game/vmv2zh/DATA10.DAT" \
  "$CACHE/game/vmv2zh/DATA09.DIR" "$CACHE/game/vmv2zh/DATA09.DAT" \
  "$ROOT/i18n/scripts_zh_TW.tsv"
(cd "$CACHE/game" && zip -qr -X "$DIST/vmv2zh.zip" vmv2zh)
mkdir -p "$DIST/fonts"
python3 "$ROOT/scripts/make-font.py" "$CACHE/ZhengGeDianHei-16.ttf" "$DIST/fonts/zh-pixel-16-big5.ttf"
cp "$CACHE/ZhengGeDianHei-16-OFL.txt" "$DIST/fonts/"

# BGM: Boxedwine's web MIDI device is silent, so pre-render the MIDI tracks; vm.js plays them.
mkdir -p "$CACHE/bgm" "$DIST/bgm"
for mid in "$CACHE"/game/vmv2/MIDI/*.MID; do
  out="$CACHE/bgm/$(basename "$mid" .MID).mp3"
  if [[ ! -f "$out" ]]; then
    echo "轉檔 $(basename "$mid")"
    fluidsynth -ni -q -g 1.0 -r 44100 -F "$CACHE/bgm/tmp.wav" "$CACHE/GeneralUser-GS.sf2" "$mid"
    ffmpeg -nostdin -loglevel error -y -i "$CACHE/bgm/tmp.wav" -af loudnorm=I=-18:TP=-1.5 -ar 44100 -b:a 128k "$out"
  fi
  cp "$out" "$DIST/bgm/"
done
rm -f "$CACHE/bgm/tmp.wav"

echo "完成: $DIST  (本機測試: python3 -m http.server -d dist 8000，中文版加 ?lang=zh；dist/ 含遊戲檔案，僅供自用)"
