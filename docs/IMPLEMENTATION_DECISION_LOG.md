# Implementation Decision Log (Public)

This file records the major technical decisions of TicketBOT in a publish-safe format.

## Scope

- Focus on monitoring and notification stability first.
- Keep architecture extendable for future notification channels and platforms.

## Key Decisions

1. **Browser-based monitoring**
- Direct HTTP scraping is unreliable for protected pages.
- Playwright is used for page loading and anti-bot challenge tolerance.

2. **Change-only notification**
- Notify only when ticket availability changes (including quantity change).
- Avoid repeated duplicate messages.

3. **Multi-channel notification**
- Support Telegram, Discord, and LINE with the same message flow.
- Channel failures should not crash the monitor process.

4. **Safety-first backoff**
- Add blocked detection and cooldown/backoff to reduce lock risk.
- Keep intervals conservative for long-running stability.

5. **Operational visibility**
- Add background start/status/stop scripts for Windows operation.
- Persist runtime data to SQLite (`watches`, `check_logs`, `notifications`, `worker_runs`).

6. **Config-driven workflow**
- Manage targets via YAML.
- Support filtering by price and area keywords.

## Current Status

- Core monitor is runnable.
- Multi-target checks are supported.
- Runtime logs and SQLite records are available for troubleshooting.

## Notes

- Private/local operation notes are kept in `IMPLEMENTATION_DECISION_LOG.local.md` and are not published.
