# Open-source Reference Notes (Public)

This document summarizes how external open-source projects were referenced.

## What to Learn

1. **Connector modularization**
- Separate monitoring logic by platform.
- Keep a common normalized output for notifier and state handling.

2. **Document layering**
- Separate user guide, architecture notes, and roadmap.
- Keep public docs concise and operation-oriented.

3. **Packaging direction**
- Consider future CLI/GUI packaging after monitoring stability is proven.

## What Not to Copy Directly

1. **Platform-specific selectors/flows**
- Ticket platforms differ heavily; direct copy often breaks.

2. **Overly large scope too early**
- Prioritize stable monitoring before adding high-risk automation features.

3. **Aggressive automation**
- High-frequency or order-automation behavior can increase lock risk.

## Recommended Path

1. Keep this repo focused on monitor + notify.
2. Add observability and reliability first.
3. Expand to more platforms later with independent throttling policies.

## Notes

- Private/local evaluation details are kept in `OPEN_SOURCE_REFERENCE_NOTES.local.md` and are not published.
