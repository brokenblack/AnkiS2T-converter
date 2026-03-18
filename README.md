# Anki 中文工具箱

Anki 插件，提供兩個功能：
1. **簡體 → 繁體轉換**：使用 OpenCC 將筆記卡片的簡體中文轉換為繁體中文（台灣用語）
2. **英文 → 繁體翻譯**：透過 Groq 或 Gemini API 將英文欄位翻譯成繁體中文，附加在原文下方

---

## 功能介紹

### 🔄 簡繁轉換
- 依**筆記類型**選取要處理的卡片
- 可選擇特定欄位或全部欄位
- 支援四種 OpenCC 模式：`s2twp`（台灣用語，推薦）、`s2tw`、`s2hk`、`s2t`
- 執行前可先預覽變更內容

### 🌐 英文翻譯
- 支援 **Groq**（`llama-3.3-70b-versatile` 等）及 **Gemini**（`gemini-2.0-flash` 等）
- 模型可自由選擇或手動輸入
- 翻譯結果換行附加在原文下方，原文保留
- 自動略過非英文欄位及已有翻譯的欄位，防止重複翻譯
- token 免費用量耗盡時顯示友善提示訊息

---

## 安裝方式

### 1. 安裝 OpenCC
在終端機執行（使用 **Anki 內建的 Python**，不是系統 Python）：

**Mac / Linux**
```bash
# 找到 Anki 的 Python 路徑後執行
/Applications/Anki.app/Contents/MacOS/python3 -m pip install opencc-python-reimplemented
```

**或是**：直接安裝插件，插件啟動時會嘗試自動安裝 OpenCC。

### 2. 安裝插件
1. 下載 [最新版 `.ankiaddon`](https://github.com/你的帳號/anki-chinese-toolkit/releases)
2. Anki → **工具 → 附加元件 → 從檔案安裝**
3. 選擇下載的 `.ankiaddon` 檔案
4. 重啟 Anki

---

## 取得 API Key

### Groq（免費）
1. 前往 [console.groq.com](https://console.groq.com)
2. 登入 → **API Keys** → **Create API Key**
3. 複製 `gsk_...` 格式的 Key

### Gemini（免費，推薦）
1. 前往 [aistudio.google.com](https://aistudio.google.com)
2. 左側 **Get API Key** → **Create API Key**
3. 複製 `AIzaSy...` 格式的 Key
4. 可用模型清單：[Gemini 模型文件](https://ai.google.dev/gemini-api/docs/models?hl=zh-tw)

---

## 使用方式

1. Anki → **工具 → 中文工具箱（簡繁轉換 ／ 英文翻譯）**
2. 選擇功能分頁
3. 選擇筆記類型與欄位
4. 點擊執行

> ⚠️ **重要**：轉換與翻譯操作不可逆，請在執行前備份 Anki 資料庫（`檔案 → 建立備份`）。

---

## 注意事項

- 翻譯功能需要網路連線
- 卡片內的 HTML 標籤會被保護，不會被誤轉
- 已有翻譯的欄位不會重複處理

---

## 開發環境

- Anki 23.10+
- Python 3.9+
- [opencc-python-reimplemented](https://github.com/benny-lo/opencc-python-reimplemented)

---

## License

MIT
