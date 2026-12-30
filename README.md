# LiveJP Caption (`v2.0.0`) — 日／英直播全地端即時翻譯懸浮字幕

專為 Windows 使用者在 Chrome 觀看 **YouTube / Twitch** 日文與英文直播（VTuber 雜談、遊戲實況等）打造的即時翻譯懸浮字幕桌面應用程式。

支援 **100% 本機離線運行**（Faster-Whisper / SenseVoice-Small + Ollama），也可切換為 **雲端 API**（Gemini / OpenAI / Groq / DeepSeek / OpenRouter），開箱即用。

---

## v2.0.0 主要特色
* **只抓 Chrome 瀏覽器音訊**：透過 Windows 11 Process Loopback（`bin/chrome_audio.exe`），自動排除 Discord 語音與遊戲音效，並支援 Chrome 視窗 PID 變動自動重連（亦可切換一般系統音訊）。
* **多引擎語音辨識＋即時熱切換**：支援 `Whisper large-v3-turbo` / `large-v3`（CUDA FP16 高精度）與 `SenseVoice-Small`（ONNX CPU 超低延遲多語辨識），執行中可直接熱切換模型免重開。
* **日／英辨識語言自動切換**：預設「自動」模式依 Chrome 直播標題與語音零耗時自動切換日文／英文辨識，亦可手動鎖定日文或英文。
* **逐詞即時預覽＋半句段落即切即翻**：說話過程中每 0.45 秒即時更新原文預覽，講到自然半句／段落立即切出翻譯一次（不反覆重翻三次），切到下一句時若揭露前句有誤再原地自動修正。
* **0.1 秒級純文字極速串流翻譯**：支援本機 **Ollama**（推薦純指令不思考模型 `qwen3:4b-instruct-2507-q4_K_M`，單句僅 ~0.1～0.18 秒）與**雲端 OpenAI-compatible API**，搭配最新優先佇列，絕不卡在舊句。
* **極簡黑邊白字固定槽位懸浮視窗**：
  * **固定槽位不跳動**：中文尚未翻出時保留空白位置，翻好直接原地填入，日文絕不往上頂跳。
  * **全自動畫面版面偵測**：自動辨識 YouTube 一般模式（左影片＋右聊天室自動偏左對齊）、劇院模式與全螢幕，切離直播分頁或停播時瞬間自動隱藏清空。
  * 左上角 **3×3 九點拖曳手把**、右下角調寬度、`Ctrl + 滾輪` 縮放字體、預設點擊穿透鎖定，並支援 `.txt` / `.srt` 雙語字幕匯出。
* **多 Excel 自訂詞彙表＋讀音模糊校正**：將 `.xlsx` 放進 `glossary/` 資料夾即自動合併載入（內建 Hololive、VSPO 全員日文原名與直播用語），搭配 `pykakasi` 平假名讀音模糊校正自動修正人名同音錯字並保留敬稱。

---

## 系統需求
* **作業系統**：Windows 10 / Windows 11（64-bit，僅擷取 Chrome 音訊需 Windows 10 2004+ / Windows 11）
* **Python**：Python 3.11 或 3.12（建議安裝 Python 3.11）
* **GPU（建議）**：NVIDIA 顯卡（支援 CUDA，無顯卡亦可切換 `sensevoice-small` 以 CPU 流暢執行）
* **翻譯後端（二選一）**：
  * **本機免費離線**：安裝 [Ollama](https://ollama.com/) 並下載翻譯模型（推薦 `ollama pull qwen3:4b-instruct-2507-q4_K_M`）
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
雙擊資料夾內的 **`setup.bat`**，腳本會自動建立 `.venv` 虛擬環境、安裝相依套件、下載預設模型、產生詞彙表並編譯啟動檔。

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
