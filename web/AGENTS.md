# Web UI development

- Read the [project README](../README.md) for setup and the [app README](app/README.md) for code structure.
- Architecture and UI decisions live in [design-decisions.md](../docs/design-decisions.md); event shapes are documented in [event-contract.md](../docs/event-contract.md).
- Implementation lives in `app/`; shared JSONL replay fixtures live in `fixtures/`. Keep the fixture paths shared with the flight server in `../server/`.
- Run development commands from `app/` using Node 24 and pnpm 10.28.2.
- Original visual reference notes live in `../docs/ui-reference/`. The screenshots and gallery described there are not included in this checkout.
