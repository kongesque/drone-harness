# Agent entry point

This folder contains the user's visual reference pack for recreating Grok Bot's web UI.

1. Read `README.md`, then use `STATE-MAP.md` to choose the relevant screen group.
2. Read `DESIGN-NOTES.md` for layout/component guidance. Inspect the actual JPEGs before implementing a component.
3. Use `manifest.json` for state IDs, relative image paths, dimensions, entry actions, and offline limitations. Open targeted screenshots instead of loading all 36 at once.
4. Preserve the original JPEGs and their stable filenames. Put implementation files in the destination requested by the user.
5. For visual comparisons, use a browser viewport of 1440 × 900. Reproduce the visible structure, spacing, colors, typography, and interaction states with reusable components.
6. The pack uses dummy data. Cloud loading indicators and unavailable-setting messages are not evidence of the intended steady state. Do not infer backend behavior or unseen screens from them.
7. The most useful baseline files are `01-main-window`, `05-new-bot-ready`, `11-avatar-editor`, `21-settings-general`, and `30-connect-apps` under `screenshots/`.
