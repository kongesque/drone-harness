# Grok Bot web UI reference pack

36 original screenshots at **1440 × 900 pixels**, organized for an agent recreating the web UI. Captured from Grok Bot 0.79.4 on November 11, 2026 using a separate offline preview with dummy data. The preview label has been removed.

## Files available in this checkout

This folder preserves the reference documentation and manifest. The original `screenshots/` directory and reference `index.html` are **not included** in this checkout, so their links below describe the original pack. For the running Drone Harness app, see the [project README](../../README.md).

## Original pack entry points

- **[index.html](index.html)** — self-contained visual browser. Open it in any browser; no server or packages are required. Filter by group or title, click an image, and use the arrow keys to move between states.
- **[STATE-MAP.md](STATE-MAP.md)** — entry actions, parent states, observed behavior, and links to all 36 images.
- **[DESIGN-NOTES.md](DESIGN-NOTES.md)** — screenshot measurements, reusable components, and suggested implementation order.
- **[manifest.json](manifest.json)** — machine-readable IDs, relative paths, groups, transitions, dimensions, and SHA-256 hashes.
- **[screenshots/](screenshots/)** — unchanged full-resolution JPEGs with stable numbered filenames.
- **AGENTS.md** — short entry point for coding agents (now a section of the [repository AGENTS.md](../../AGENTS.md)).

## Useful starting references

| Area | Main reference | Related states |
|---|---|---|
| App shell | [01](screenshots/01-main-window.jpg) | 02, 06–08, 34–36 |
| Bot creation | [05](screenshots/05-new-bot-ready.jpg) | 04, 06 |
| Bot details and avatar editor | [11](screenshots/11-avatar-editor.jpg) | 10–16 |
| Account and support | [17](screenshots/17-account-menu.jpg) | 03, 18–20 |
| Settings | [21](screenshots/21-settings-general.jpg) | 22–29 |
| App catalog | [30](screenshots/30-connect-apps.jpg) | 31–33 |

## Prompt to give a coding agent

> Recreate the Grok Bot web UI using this reference pack. Read AGENTS.md, STATE-MAP.md and DESIGN-NOTES.md, then inspect the screenshots for the component you are building. Use manifest.json for stable state IDs and image paths. Match the screenshots at a 1440 × 900 browser viewport. Implement the visible interactions with local dummy data and reusable components. Treat cloud/loading/error placeholders as offline limitations, and identify any behavior that the references do not establish.

## Coverage and limits

The screenshots document visible UI states, not a full backend specification. There are no authenticated cloud sessions, completed AI replies, full live catalogs, paid-account data, or external sign-in/onboarding captures. States 09, 14, 27 and 33 include offline limitations; consult STATE-MAP.md before interpreting them. The Bot names, email address, draft prompt, and timestamps are sample content.

Treat the pixels as the visual reference. Measurements in DESIGN-NOTES.md are approximate readings from screenshots, not exported Figma tokens. Compare at the baseline size first; responsive layouts outside that size have not been captured. Keep the screenshots unchanged so later comparisons remain reproducible.
