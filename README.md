# LiveJP Caption — 日文直播全地端即時翻譯懸浮字幕

專為 Windows 使用者在 Chrome 觀看 **YouTube / Twitch** 日文直播（VTuber 雜談、遊戲實況等）打造的即時翻譯懸浮字幕桌面應用程式。

支援 **100% 本機離線運行**（Faster-Whisper + Ollama），也可切換為 **雲端 API**（Gemini / OpenAI / Groq / DeepSeek / OpenRouter），開箱即用。

---

## 主要特色
* **只抓 Chrome 瀏覽器音訊**：透過 Windows 11 Process Loopback（`bin/chrome_audio.exe`），自動排除 Discord 語音與遊戲音效（亦可切換一般系統音訊）。
* **高精度日文語音辨識**：採用 `faster-whisper`（CUDA FP16 加速），支援 `large-v3-turbo`、`large-v3`、`anime-whisper` 與 `kotoba-whisper`，執行中可直接熱切換模型。
* **智慧翻譯與上下文修正**：支援本機 **Ollama**（JSON Schema 結構化串流輸出 + KV-Cache 優化）與**雲端 OpenAI-compatible API**；自動讀取 Chrome 分頁標題、記住前文脈絡，並可依後句語意自動修正前一句翻譯。
* **極簡黑邊白字懸浮視窗**：
  * 左上角 **3×3 九點拖曳手把**（滑鼠移入顯示，不干擾畫面）、右下角調寬度、`Ctrl + 滾輪` 縮放字體。
  * 自動追蹤 Chrome 視窗（支援一般／劇院／全螢幕對齊），切換到非直播視窗或沒播影片時自動隱藏。
  * 支援點擊穿透鎖定、日文漢字假名標音（Furigana）、多人連動說話者多色標示，以及 `.txt` / `.srt` 字幕匯出。
* **多 Excel 自訂詞彙表**：將 `.xlsx` 放進 `glossary/` 資料夾即自動合併載入（內建 Hololive、VSPO、直播用語、VALORANT 與 LoL 術語與角色對照，並支援「語音辨識校正」工作表自動修錯字）。

---

## 系統需求
* **作業系統**：Windows 10 / Windows 11（64-bit，僅擷取 Chrome 音訊需 Windows 10 2004+ / Windows 11）
* **Python**：Python 3.11 或 3.12（建議安裝 Python 3.11）
* **GPU（建議）**：NVIDIA 顯卡（支援 CUDA，無顯卡亦可自動降級 CPU 執行）
* **翻譯後端（二選一）**：
  * **本機免費離線**：安裝 [Ollama](https://ollama.com/) 並下載翻譯模型（例如 `ollama pull gemma3:12b` 或 `ollama pull qwen3:8b`）
  * **免裝 Ollama（雲端 API）**：準備 Gemini / Groq / OpenAI / OpenRouter 等 API Key

---

## 快速安裝與啟動

### 1. 下載專案
點擊 GitHub 頁面右上角 **Code → Download ZIP** 解壓縮，或使用 Git：
```powershell
git clone https://github.com/ethan8875/mandarin-subtitle.git
cd mandarin-subtitle
```

### 2. 一鍵安裝環境
雙擊資料夾內的 **`setup.bat`**，腳本會自動建立 `.venv` 虛擬環境、安裝所有相依套件、產生預設詞彙表並編譯啟動檔。

### 3. 啟動程式
安裝完成後，直接雙擊 **`LiveJP_Caption.exe`** 即可使用！（若使用本機 Ollama，請先確認 Ollama 正在背景運行。）

---

## 快捷鍵（全螢幕觀看可用）
| 快捷鍵 | 功能 |
| :--- | :--- |
| `Alt + P` | 暫停 / 繼續辨識 |
| `Alt + H` | 隱藏 / 顯示字幕視窗 |
| `Alt + L` | 鎖定 / 解鎖字幕點擊穿透 |

更多詳細操作說明請參閱 [操作手冊.md](操作手冊.md)。

---

## 授權條款
本專案採用 [MIT License](LICENSE) 開源授權。
