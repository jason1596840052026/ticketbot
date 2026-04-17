# TicketBOT Priority Roadmap (2026-04-11)

## P0 - 立即維持穩定（已完成）

- [x] Tixcraft 多場次監控（ITZY/IVE）
- [x] 僅在釋票/張數增加時通知
- [x] 通知內容含日期、區域、價位、張數
- [x] Telegram 通知
- [x] Discord Webhook 通知
- [x] LINE Push 通知（token + user id）
- [x] blocked/soft-lock 偵測與退避冷卻
- [x] 背景執行腳本（start/status/stop）
- [x] README 操作手冊與決策紀錄

## P1 - 近期建議（未完成）

- [ ] 加「健康檢查 heartbeat」通知（例如每 10 分鐘）
- [ ] 加每 target 的最近檢查時間/最後狀態落盤（便於追查 18:50 當下在做什麼）
- [ ] 建立一鍵 manual-verify 流程（出現連續 blocked 時引導）
- [ ] Git 初始化與可推 GitHub 版本（先清理 secrets）

## P2 - 體驗提升（未完成）

- [ ] 僅對「設定檔」做 hot reload（不重啟套用 monitors.yaml）
- [ ] 簡易 GUI（管理 targets、啟停監控、查看日志）
- [ ] 打包 exe（給非工程用戶）

## P3 - 架構擴充（未完成）

- [ ] 通知抽象層（Telegram/Discord/LINE 共用 provider interface）
- [ ] 多平台 connector（遠大/ibon/交通票務/機票）
- [ ] 雲端部署模板（Docker + watchdog + log retention）

## 目前建議執行順序

1. 先做 P1 的狀態落盤與 heartbeat（可快速提升可觀測性）。
2. 再做 P2 的 config hot reload（降低調整成本）。
3. 之後再做 GUI/exe。
4. 最後才做多平台 connector。
