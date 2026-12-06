# Vantage Master V2 瀏覽器版

讓 Falcom 的 Windows 95/98 遊戲《Vantage Master V2》（魔喚精靈）在瀏覽器裡執行，並附繁體中文化修補。遊戲在 [Boxedwine](https://github.com/danoon2/Boxedwine)（WebAssembly 版 Wine）中執行，不修改模擬器本身。

本 repo 只有建置腳本、修補工具和翻譯表，不含遊戲檔案。建置時需要官方的 `VMOnline.exe`，可以從 Falcom 的[下載頁面](https://www.falcom.co.jp/vantage/download.html)取得。

## 建置

需要：

- `curl`、`zip`
- `7zz`、`fluidsynth`、`ffmpeg`：`brew install sevenzip fluid-synth ffmpeg`
- Python 3 與 fontTools：`pip3 install fonttools`

```sh
scripts/build.sh /path/to/VMOnline.exe
python3 -m http.server -d dist 8000
```

開啟 http://localhost:8000/ 。

`dist/` 內含完整的遊戲檔案，只供自己使用，請不要公開散佈。想玩的人可以自行下載官方 exe，用本專案建置自己的版本。

第一次建置會下載以下檔案，並存進 `.cache/`：

- Boxedwine 26R1.0
- GeneralUser GS 音色庫
- 正格點黑 16 點陣字型

## 網址參數

| 參數 | 說明 |
|---|---|
| `?lang=zh` | 繁體中文版 |
| `?resolution=1280x960` | 指定解析度。預設依瀏覽器視窗大小自動決定，最小 640x480，1:1 顯示 |
| `?console` | 顯示模擬器 log |
| `?winedebug=+foo` | 額外的 Wine 除錯頻道 |

存檔放在瀏覽器的 IndexedDB 裡，清除網站資料會一併清掉存檔。

## 運作方式

- **模擬器**：用 Boxedwine 的單執行緒版本，多執行緒版本在音效初始化時會當掉。
- **背景音樂**：Boxedwine 網頁版的 MIDI 輸出沒有聲音。建置時先用 FluidSynth 把 `MIDI/*.MID` 轉成 MP3。執行時 `web/vm.js` 讀取 Wine 的 MCI 追蹤訊息，同步播放對應的 MP3。
- **登錄檔**：Wine 映像裡沒有 `reg.exe`，所以在 Wine 啟動前直接改寫 `system.reg`。目前會把背景音樂裝置設為 MIDI，中文版另外設定字型替代。

## 中文化

- `i18n/glossary.tsv`：名詞表，包括精靈、精靈主、職業、魔法、道具、地形等名稱。
- `i18n/zh_TW.tsv`：執行檔翻譯表，每行格式為 `類型<TAB>英文<TAB>中文`。中文欄留空的行會略過。
- `i18n/scripts_zh_TW.tsv`：腳本翻譯表。`name` 是地圖或對戰對手的名稱，`help` 是地圖說明，`say` 是劇情對白。
- `scripts/patch-text.py`：建置時依翻譯表修改執行檔。
- `scripts/patch-scripts.py`：解開 `DATA10`、`DATA09` 裡的腳本，換上中文後再壓回去。
- `scripts/make-font.py`：將正格點黑 16 的字框對齊遊戲的 16 像素格線，並改名為 PMingLiU，讓 Wine 的 zh_TW 預設設定直接套用。[字型來源與授權](https://github.com/yzdnn/ZhengGeDianHei-16)

`patch-text.py` 支援三種類型：

| 類型 | 用途 | 限制 |
|---|---|---|
| `ansi` | 執行檔內的字串，轉成 Big5 | 不能比原字串長（可用到原字串後的對齊空白）。多行文字每行寬度不能超過原文最長一行，行數也不能增加 |
| `utf16` | 對話框與選單 | 字數不能比原文多 |
| `hex` | 程式碼修補 | 長度相同，且在執行檔中只能出現一次 |

不符合規則時建置會失敗，並指出是哪一行。

翻譯表裡有三處 `hex` 修補，用途是讓遊戲畫面能畫出中文：

- 一處修正中文字的顏色，否則字是空白的。
- 兩處取消字型的固定字寬，否則中文會被擠成半形寬。

測試：

```sh
python3 scripts/test_patch_text.py
```

## 進度

- [x] 瀏覽器執行、背景音樂、存檔保存
- [x] 依視窗大小自動調整解析度
- [x] 執行檔字串、對話框、選單的中文化
- [x] 地圖名稱與地圖說明（`DATA10.DAT` 的 `_SC` 腳本）
- [x] 劇情對白（`DATA09.DAT` 的 `_SC` 腳本）
- [ ] 圖片上的文字（READY、SHORT 等按鈕，以及開場畫面）
- [ ] 連線對戰（未測試）
