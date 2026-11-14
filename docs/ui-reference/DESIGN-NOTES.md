# Design and implementation notes

These observations come from the screenshots. The JPEGs are the source of truth; the dimensions below are approximate visual measurements at the 1440 × 900 baseline.

## Layout anchors

| Element | Approximate reference | Screenshots |
|---|---|---|
| Expanded sidebar | 320 px wide, full height | 01, 06, 07 |
| Conversation details pane | 320 px wide, attached to the right edge | 10–14 |
| New Bot dialog | 440 × 580 px, centered near x=500/y=160 | 04–05 |
| Settings dialog | 900 × 700 px, centered near x=270/y=100 | 21–29 |
| Settings navigation | About 200 px wide within the dialog | 21, 27, 29 |
| Composer | Near the lower edge of the conversation pane; pill-shaped outer container | 01, 07–08 |
| Main conversation title | Centered within the conversation area, not across the whole browser | 06–14 |

The conversation area contracts when the details pane opens. Sidebar width and compact mode affect the available chat area; avoid positioning everything against the page's absolute center. Dialogs dim the existing app behind them. Settings content scrolls inside its dialog rather than expanding the full page.

## Visual vocabulary

- Dark neutral surfaces: the most frequent raw JPEG samples are approximately `#121212` for the canvas, `#0e0e0e` for the sidebar, and `#1f1f1f` for raised cards. These are screenshot samples, not guaranteed source tokens.
- Thin low-contrast borders and separators; rounded cards and dialogs; circular or pill-shaped controls.
- Small system sans-serif text with a restrained hierarchy. Start near 13–14 px for ordinary controls and validate against the images.
- Muted secondary text and inactive states. Avoid increasing contrast uniformly: hierarchy comes from both surface and text differences.
- Colorful geometric Bot avatars with dark eyes. The editor shows 13 shapes and 11 colors. State 05 uses a violet sparkle; the empty dialog in state 04 has a different preselected avatar.
- Light appearance is represented by state 23. Use state 21 versus 23 to compare the same surface in two themes.
- Icons are small and visually subordinate. Match their size, stroke weight and alignment to the screenshot before choosing a replacement icon library.

## Reusable component inventory

| Component family | States |
|---|---|
| App shell, roster row, sidebar footer, compact layout | 01, 06, 36 |
| Command search and action list | 02, 34 |
| Composer, draft and action menu | 06–08 |
| Dialog backdrop, header, footer and confirmation actions | 03–05, 16, 19–20, 28 |
| Bot details and settings panel | 10, 14 |
| Avatar preview, shape grid, color grid, tab switcher | 04–05, 11–13 |
| Nested menu and context menu | 15, 17–18 |
| Settings navigation, section cards, setting row, switch and picker | 21–29 |
| Catalog, app card, app details, installed empty state and no-result search | 30–33 |
| Recipient input, suggestion list and removable chip | 34–35 |

## Suggested build order

1. Establish theme primitives and the expanded shell against state 01; add the compact variant from 36.
2. Build the chat title/composer and sample Bot selection against 06–08.
3. Build one reusable dialog system, then implement New Bot, confirmations, About and feedback.
4. Add the right details pane, avatar tabs, shape/color selection and Bot context menu.
5. Add the settings shell, its three sections and the searchable/selectable controls.
6. Add Connect Apps and group-recipient controls.
7. Compare representative states at 1440 × 900, then check the state-to-state behavior described in STATE-MAP.md.

## Observed interaction checks

- State 04 → 05: entering a name changes Create from disabled to enabled.
- State 06 → 07: typing a draft exposes an enabled Send control.
- State 10 → 11 → 12/13: the avatar popover switches among Bot, Generate and Upload content.
- State 15 → 16: Delete opens a separate confirmation; Cancel returns to chat.
- State 21 → 22 → 23: theme selection changes the visible theme.
- State 34 → 35: selecting a recipient adds a removable chip.
- State 01 ↔ 36: Cmd+B changes the sidebar layout.

## Do not mistake offline artifacts for product requirements

State 09 never reaches a remote desktop; state 14 shows a waking computer; state 27 contains an unavailable local-machine setting; state 33 lacks the live catalog. State 06 may show a pending greeting/activity indicator. These are reference limitations. Build explicit local placeholders for these areas if needed, and keep assumed behavior distinct from the interactions actually evidenced by the screenshots.
