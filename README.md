# Stream Caption (`v3.5.2`) — 全 Windows 通用直播／影片全地端即時翻譯懸浮字幕

專為 Windows 使用者觀看 **任意瀏覽器（Chrome / Edge / Firefox / Brave 等）與獨立影片播放器（VLC / PotPlayer / MPC / mpv 等）** 日文與英文直播、影片（VTuber 雜談、動畫、日劇、遊戲實況）打造的即時翻譯懸浮字幕桌面應用程式。

支援 **100% 免裝 Ollama 本機離線運行**（內嵌 `llama.cpp` Vulkan GPU 引擎 + `Qwen3-4B-Instruct` 翻譯模型 + 直連 CTranslate2 Whisper / 純 ONNX SenseVoice-Small），也可切換為 **外部 Ollama** 或 **雲端 API**（Gemini / OpenAI / Groq / DeepSeek / OpenRouter），開箱即用。

---

## v3.5.2 主要特色
* **`setup.bat` 免手動安裝 Python 3.11（徹底免疫 `WindowsApps` 假執行檔與 Python 3.13～3.15 衝突）**：
  * 若電腦尚未安裝 Python 3.11/3.12（或已裝最新版 Python 3.13/3.14/3.15），雙擊 `setup.bat` 會自動透過獨立版 `uv` 下載乾淨的獨立 Python 3.11 並極速建置 `.venv`，完全不影響系統原本的 Python 環境，並清楚顯示 `[1/5]`～`[5/5]` 安裝進度與精準錯誤訊息。
* **正式更名為 `Stream Caption` ＋ 補丁獨立發佈**：
  * 專案更名為 **Stream Caption**（啟動檔為 `Stream_Caption.exe`，老用戶透過自動更新器可無痛相容重啟）；大型選配語言補丁（`VTuber-Patch`）獨立於專屬 Release Tag（[`patch-vtuber-jp-v1`](https://github.com/ethan8875/stream-caption/releases/tag/patch-vtuber-jp-v1)），主程式改版不再重複上傳補丁。
* **獨立外掛式「日文直播口語補丁」(`patches/vtuber_jp/`)**：
  * 不動原本的 `Qwen3-4B` 基礎模型，針對日文直播、雜談與遊戲實況口語習慣微調出僅 **`63 MB`** 的獨立 LoRA 補丁；200 句驗證集 `eval_loss` 自 `3.72 → 1.69`、實機 40 句盲測 Bigram F1 提升 **`+19.1%`**、簡體外洩歸零、日文人名與專有名詞精準保留，並可於設定面板一鍵熱開關。
* **免費免上架瀏覽器擴充 `extension/`（1px 貼底鎖定 ＋ 切無影片分頁秒隱藏）**：
  * 僅限 YouTube 與 Twitch（零敏感權限、不截圖、不存取其他網站），自動以 1px DOM 座標貼齊影片最下緣並鎖定底邊錨點（長句換行 **0px 跳動**）；未安裝擴充時自動鎖灰並退回穩定的手動拖曳模式。
  * 新增「切離無影片分頁自動隱藏」開關：切到 YouTube 首頁／推薦頁／無影片分頁時 200ms 內立即隱藏清空（關閉開關則切換分頁仍持續顯示）。
* **內建 3 秒一鍵自動更新器（`UpdateOnly.zip` 僅 `100 KB`）**：
  * 啟動背景自動檢查 GitHub 最新版，老用戶在底部點一下按鈕即可只下載 ~100 KB 程式碼更新檔安全覆蓋（**絕對保留 `config.json`、自訂詞庫、模型與 `.venv`**）並自動重啟。
* **專案安全瘦身**：移除 7 個非 server 用 `llama.cpp` DLL 與冗餘快取，實測全功能零減損。
* **徹底修復內建引擎死鎖逾時＋翻譯提速至 35ms 級**：
  * 修復 `llama-server.exe` 在 Windows 下因 `stderr` 4 KB 匿名管線塞滿導致翻十幾句就永久 `timed out` 死鎖的嚴重 bug，改為非阻塞日誌檔案寫入。
  * 修正 HTTP/1.1 Keep-Alive 串流收尾，實測連續 25 句內建翻譯零逾時、中位數延遲降至 **`35 ms`**。
* **三層純字幕防火牆＋內建引擎穩定性強化**：
  * 翻譯逾時、網路異常、系統提示詞或 AI 自言自語**全面攔截**，僅顯示於設定面板頂部狀態列，確保懸浮字幕與歷史紀錄只會出現真正的語音原文與繁中譯文。
  * 內建 `llama-server` 升級為雙槽並行（`-np 2`）並放寬首包逾時至 `15 秒`，解決高負載下偶發逾時問題。
* **不限 Chrome！全 Windows 通用瀏覽器與影片播放器支援**：
  * **自動追蹤各大瀏覽器與影音平台**：支援 Chrome、Edge、Firefox、Brave、Opera、Vivaldi 等，涵蓋 YouTube、Twitch、Bilibili、Niconico、TwitCasting、Abema、Netflix、Disney+、動畫瘋等網站。
  * **自動支援本機影片播放器**：支援 VLC、PotPlayer、MPC-HC / MPC-BE、mpv、Windows 媒體播放器等，並可在選單直接**指定鎖定電腦上任意開啟中的視窗**。
  * **專屬音訊隔離不變**：透過 Windows Process Loopback 只擷取目標瀏覽器或播放器音訊，依然完全排除 Discord 語音與背景遊戲音效。
* **免安裝 Ollama！內建本機翻譯引擎（Vulkan GPU 加速）**：
  * 內嵌 `llama.cpp` (`llama-server.exe` Vulkan) 與 `Qwen3-4B-Instruct` 翻譯模型，啟動字幕時自動背景喚醒並預熱、關閉程式時自動釋放顯存，跨 NVIDIA / AMD / Intel 顯卡皆可加速。
  * 首次下載語音／翻譯模型時，頂部狀態列即時顯示**下載百分比與 MB 進度**，清楚掌握下載狀態；同時保留**外部 Ollama** 與**雲端 API** 三後端即時切換。
* **「墨石播控 / Sumi-Studio」全新原生桌面介面**：
  * **Win11 無縫深色視窗**：透過 Win32 DWM API 整合深色標題列與暖炭墨／和紙白／漆器朱紅配色系統，搭配統一 1.65px HiDPI SVG 圖示、即時延遲遙測列、膠囊分頁、無框設定卡片與平滑開關。
  * **編輯器級雙語歷史紀錄視窗**：自繪逐字稿卡片搭配等寬時間戳膠囊、`已修正` 狀態徽章與 `.txt` / `.srt` 匯出。
  * **三層廣電級抗光暈懸浮字幕**：廣角環境光陰影＋核心投影＋微輪廓抗光暈渲染，未鎖定時顯示 36×20 霧面六點膠囊拖曳把手與 L 型細線縮放角標，維持 `0px` 固定槽位不跳動。
* **單語特化模型自動路由（自動／日文／英文／CPU）**：移除繁瑣語言選單，依 Chrome 直播標題零耗時自動切換日文特化 **`Kotoba-Whisper v2.0`**（實測中位數 `109 ms`）或英文特化 **`Distil-Whisper large-v3`**，遇模糊標題先由零顯存 CPU **`SenseVoice-Small`** 首句秒判語種再背景熱切換鎖定。
* **極致輕量化架構（體積縮減 58%、程式碼精簡 67%）**：全面拔除 `scipy`、`faster-whisper`、`av` (FFmpeg)、`sherpa-onnx`、`nvidia-cudnn`、`openpyxl`、`requests` 等冗餘相依，改採純 NumPy 訊號處理與 Python 標準庫 `.xlsx`／Keep-Alive `http.client`，功能 100% 完整保留。
* **只抓 Chrome 瀏覽器音訊＋無漂移多相重採樣**：透過 Windows 11 Process Loopback（`bin/chrome_audio.exe`），自動排除 Discord 語音與遊戲音效並支援 PID 自動重連；系統音訊模式採用純 NumPy Kaiser 多相串流重採樣（`-101 dB` 抗混疊、零 44.1kHz 漂移）。
* **高音頻 VTuber 友善 VAD＋心理聲學語音增強**：
  * **高音諧波補救閘門＋雙向防削波 AGC**：解決 Silero VAD 對高音調／尖叫系 VTuber 漏檢與突發大叫削波問題，同時對純靜音、噪音與 BGM 維持零誤觸。
  * **零相位語音頻帶濾波＋Parseval Soft-Knee AGC**：濾除 `<65Hz` 遊戲爆炸／拍桌重低音、自適應高頻清晰度均衡，並採 Valley-Seeking 低谷無縫切句與 6 秒連續去重。
* **雙引擎極速辨識＋即時熱切換**：直連 `ctranslate2.models.Whisper`（CUDA FP16，預覽極速＋定稿無損高精度）與純 `onnxruntime` `SenseVoice-Small`（附真實 CTC 信心度防幻覺），支援執行中熱切換。
* **0.1 秒級純文字極速串流翻譯**：採用標準庫持久 Keep-Alive 連線支援本機 **Ollama**（推薦 `qwen3:4b-instruct-2507-q4_K_M`，單句僅 ~0.09～0.18 秒）與**雲端 OpenAI-compatible API**，純單行輸出零思考／元文字外洩。
* **極簡黑邊白字固定槽位懸浮視窗**：
  * **固定槽位不跳動**：中文尚未翻出時保留空白位置，翻好直接原地填入，日文絕不往上頂跳。
  * **全自動畫面版面偵測**：自動辨識 YouTube 一般模式（左影片＋右聊天室自動偏左對齊）、劇院模式與全螢幕，切離直播分頁或停播時瞬間自動隱藏清空，支援 `Ctrl + 滾輪` 縮放字體與預設點擊穿透鎖定。
* **多 Excel 自訂詞彙表＋三箱 VTuber 音韻校正**：內建 `glossary/vtuber_glossary.xlsx` 共 **364 筆詞條**（完整涵蓋 **Hololive**、**VSPO**、**彩虹社 NIJISANJI** 活躍成員日文原名與直播用語），搭配 84 筆難讀漢字正確讀音覆蓋與雙層音韻骨架校正，自動修正同音錯字並保留 `ちゃん / くん / さん / 様` 等敬稱。

---

## 系統需求
* **作業系統**：Windows 10 / Windows 11（64-bit，僅擷取 Chrome 音訊需 Windows 10 2004+ / Windows 11）
* **Python**：**免手動安裝**（若本機沒有 Python 3.11 / 3.12，或已裝 Python 3.13+，`setup.bat` 會自動準備獨立 Python 3.11，不影響系統原本環境）
* **GPU（建議）**：NVIDIA 顯卡（支援 CUDA，無顯卡亦可切換 `sensevoice-small` 以 CPU 流暢執行）
* **翻譯後端（三選一，預設免額外安裝）**：
  * **內建本機（預設，免裝 Ollama）**：首次啟動自動下載 `llama-server` 與 `Qwen3-4B-Instruct`（約 2.4 GB），全離線免費使用
  * **外部 Ollama**：已安裝 [Ollama](https://ollama.com/) 者可自由切換本機其他模型
  * **雲端 API（免顯卡／免下載）**：填入 Gemini / Groq / OpenAI / OpenRouter 等 API Key 即可使用

---

## 快速安裝與啟動

### 1. 依電腦規格下載對應版本（含下載與完整空間佔用參考）
前往 **[Releases 最新版本頁面](https://github.com/ethan8875/stream-caption/releases/latest)**，依你的電腦挑 **1 個** `.zip` 下載並解壓縮：

| 下載檔案 | 適合對象 | `.zip` 下載大小 | 跑完 `setup.bat` | **載完日文模型後總佔用** | 說明 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`Stream_Caption-v3.5.2-Embedded-GPU.zip`**（推薦） | 有獨顯、**不想裝 Ollama** | `22.4 MB` | 約 `1.25 GB` | **約 `5.2 GB`**<br>（含英文台約 `6.6 GB`） | 內含 `llama-server` Vulkan 引擎，免裝 Ollama，全離線免費。 |
| **`Stream_Caption-v3.5.2-Ollama-Cloud.zip`** | 已裝 Ollama 或只用雲端 API | `0.13 MB` | 約 `1.19 GB` | **約 `2.7 GB`**<br>（含英文台約 `4.15 GB`） | 輕量版，外接本機 Ollama 或 Gemini / Groq API。 |
| **`Stream_Caption-v3.5.2-CPU-Laptop.zip`** | **無 NVIDIA 獨顯**筆電／文書機 | `0.13 MB` | **約 `400 MB`** | **約 `400 MB`** | 跳過 736 MB CUDA DLL，預設 CPU `SenseVoice` ＋ 雲端 API。 |
| **`Stream_Caption-v3.5.2-UpdateOnly.zip`**（老用戶） | 已安裝舊版者 | **`0.10 MB`** | 免重跑 | **幾乎 +0 MB** | 軟體內建一鍵自動更新用（亦可手動覆蓋，不影響設定與詞庫）。 |

> **選配外掛補丁（獨立發佈，不隨主程式重傳）**：想強化日文 VTuber 口語翻譯者，可至 **[`patch-vtuber-jp-v1` 獨立補丁頁](https://github.com/ethan8875/stream-caption/releases/tag/patch-vtuber-jp-v1)** 下載 `Stream_Caption-VTuber-Patch-v1.0.0.zip`（`48.3 MB`，解壓 `+63 MB` 放入專案根目錄即可於設定面板一鍵開啟）。

> 進階使用者也可直接 `git clone https://github.com/ethan8875/stream-caption.git`。

### 2. 一鍵安裝環境
解壓縮後，雙擊資料夾內的 **`setup.bat`**（**免預先安裝 Python**），腳本會自動準備獨立 Python 3.11、建立 `.venv` 虛擬環境、安裝所需套件並準備執行檔。

### 3. 啟動程式
安裝完成後，直接雙擊 **`Stream_Caption.exe`** 即可使用！
- 選擇 **內建本機** 時**不需另外安裝或啟動 Ollama**；第一次按下「啟動字幕」會自動下載 `Qwen3-4B` 與語音模型，頂部狀態列會即時顯示**下載進度百分比（`%`）與 MB 數**，下載完畢後即 100% 離線運行。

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
