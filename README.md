# TicketBOT (Tixcraft -> Telegram / Discord / LINE)

TicketBOT 是一個拓元場次監控工具。  
它會定期檢查 `ticket/area` 頁面，只有在「有票釋出」或「可購張數有變化」時才通知，避免重複洗版。

## 功能

- 多場次同時監控（YAML 設定）
- 通知通道：Telegram / Discord / LINE
- 通知內容包含：場次時間、區域、價位、張數
- 支援區域/價位關鍵字過濾（含排除 `身障`、`輪椅`）
- 內建 SQLite 記錄（`watches` / `check_logs` / `notifications` / `worker_runs`）

## 系統需求（Windows 10）

- Python 3.11+（建議 3.12 / 3.13）
- PowerShell
- 可連網（需連 Telegram/Discord/LINE API 與拓元）

## 快速啟動（第一次）

```powershell
cd C:\projects\TicketBOT
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
Copy-Item .env.example .env -Force
Copy-Item config\monitors.example.yaml config\monitors.yaml -Force
```

編輯 `.env`（填入你自己的值）：

```env
TG_BOT_TOKEN=your_telegram_bot_token
TG_CHAT_ID=your_chat_id
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/xxx/yyy
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token
LINE_USER_ID=your_line_user_id
```

## 監控設定檔說明

- `config/monitors.example.yaml`：公開範本，可提交到 GitHub。
- `config/monitors.yaml`：你的實際本地設定（已在 `.gitignore`，不會上傳）。

常用欄位：

- `url`：拓元場次網址（`https://tixcraft.com/ticket/area/...`）
- `enabled`：是否啟用
- `include_prices` / `exclude_prices`：價位白名單/黑名單
- `include_area_keywords` / `exclude_area_keywords`：區域關鍵字白名單/黑名單

## 執行方式

單次檢查（不發通知）：

```powershell
python main.py --config config/monitors.yaml --once --dry-run
```

單次檢查（會發通知）：

```powershell
python main.py --config config/monitors.yaml --once
```

持續監控：

```powershell
python main.py --config config/monitors.yaml
```

需要手動過驗證時：

```powershell
python main.py --config config/monitors.yaml --manual-verify --once --notify-initial
```

## 背景執行（建議）

啟動：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_monitor.ps1
```

查狀態：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/status_monitor.ps1
```

停止：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop_monitor.ps1
```

## SQLite 記錄

`runtime.sqlite_file` 預設為 `./state/monitor_records.sqlite3`。  
可用下列指令快速看是否有寫入：

```powershell
python -c "import sqlite3; db=sqlite3.connect(r'state/monitor_records.sqlite3'); c=db.cursor(); [print(t, c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]) for t in ['watches','check_logs','notifications','worker_runs']]"
```

## 上傳 GitHub 注意事項

本專案採用「公開版 + 本地版」模式：

- 可公開：`README.md`、`app/`、`scripts/`、`config/monitors.example.yaml`
- 本地私有（已忽略）：`.env`、`config/monitors.yaml`、瀏覽器 profile、`state/`、`logs/`
- 本地完整筆記：`README.local.md`、`docs/*.local.md`

提交前請再次確認沒有真實 token/webhook。
