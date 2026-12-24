# Web UI development

- Read the [project README](../README.md) for setup and the [app README](app/README.md) for code structure.
- Colors, type sizes and spacing live in `app/src/index.css` and `app/src/components/ui/`; event shapes are documented in [event-contract.md](../docs/event-contract.md).
- Implementation lives in `app/`; shared JSONL replay fixtures live in `fixtures/`. Keep the fixture paths shared with the flight server in `../server/`.
- Run development commands from `app/` using Node 24 and pnpm 10.28.2.
