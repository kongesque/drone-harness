# UI state map

All images are 1440 × 900. Each entry path describes the observed offline preview; a full route specification is unavailable. State numbers are stable visual reference IDs.

## Main flows

```mermaid
flowchart LR
  S01["01 Shell"] --> S02["02 Search"]
  S01 --> S04["04 New Bot empty"]
  S04 --> S05["05 New Bot ready"]
  S05 --> S06["06 Bot chat"]
  S06 --> S07["07 Draft"]
  S07 --> S08["08 Composer menu"]
  S06 --> S10["10 Bot settings"]
  S10 --> S11["11 Avatar editor"]
  S11 --> S12["12 Generate"]
  S11 --> S13["13 Upload"]
  S06 --> S14["14 Details"]
  S06 --> S15["15 Context menu"]
  S15 --> S16["16 Delete confirmation"]
  S01 --> S17["17 Account menu"]
  S17 --> S18["18 Support"]
  S17 --> S21["21 General settings"]
  S21 --> S27["27 Computer"]
  S21 --> S29["29 Updates"]
  S01 --> S30["30 Connect Apps"]
  S30 --> S31["31 App details"]
  S30 --> S32["32 Your plugins"]
  S30 --> S33["33 Search no results"]
  S02 --> S34["34 New group"]
  S34 --> S35["35 Recipient chip"]
  S01 --> S36["36 Compact sidebar"]
```

## Shell and chat

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 01 | [Main window](screenshots/01-main-window.jpg) | Open the app preview. | Base shell: left Bot roster, account control and Connect apps at the bottom; chat composer at the bottom of the main pane. |
| 02 | [Search](screenshots/02-search.jpg) | Click Search at the top of the sidebar, or press Cmd+K. | Search popover with Bots, actions, settings, and theme commands. |
| 06 | [Bot conversation — empty](screenshots/06-bot-chat-empty.jpg) | Click Create in state 05. | New Bot is selected and its conversation is open. No completed AI reply is represented. |
| 07 | [Conversation — unsent draft](screenshots/07-composer-draft.jpg) | Enter Help me plan a product launch. in the composer without sending. | Draft text is visible and Send is enabled. |
| 08 | [Composer actions](screenshots/08-composer-menu.jpg) | Click + / Composer actions beside the chat input. | Menu contains Attach files and Teach a task. |
| 34 | [New group chat](screenshots/34-new-group-chat.jpg) | Search → New group chat. | New-chat recipient selector and composer. |
| 35 | [Group chat — recipient selected](screenshots/35-group-recipient-selected.jpg) | In New group chat, select Preview Bot. | Recipient chip is added and can be removed; input remains available for more recipients. |
| 36 | [Compact sidebar](screenshots/36-compact-sidebar.jpg) | Press Cmd+B from the main shell. | Compact sidebar variant. Press Cmd+B again to restore the expanded layout. |

## Bots and avatars

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 04 | [New Bot — empty](screenshots/04-new-bot-empty.jpg) | Click the sidebar + / New Bot button, or Cmd+N. | Name is empty and Create is disabled. Avatar selection is already visible. |
| 05 | [New Bot — name and avatar selected](screenshots/05-new-bot-ready.jpg) | In New Bot, enter Design Assistant and choose the violet sparkle avatar. | Create is enabled. Compare directly with state 04. |
| 10 | [Bot settings](screenshots/10-bot-settings.jpg) | Select a Bot → conversation title / details → Bot settings. | Right-side settings pane with avatar, name input and notifications toggle. The last-opened details subview may be remembered. |
| 11 | [Bot avatar editor](screenshots/11-avatar-editor.jpg) | In Bot settings, click the avatar, then choose the Bot tab. | Avatar editor popover contains shape and color selections. |
| 12 | [Avatar — Generate tab](screenshots/12-avatar-generate.jpg) | Avatar editor → Generate tab. | Prompt field and Generate button. Image generation was not invoked. |
| 13 | [Avatar — Upload tab](screenshots/13-avatar-upload.jpg) | Avatar editor → Upload tab. | Drop/paste area and Browse files button. No file was uploaded. |
| 14 | [Bot details and routines](screenshots/14-bot-details.jpg) | Open conversation details; if Settings is shown, click Back to details. | Right pane contains a computer preview and Routines. The computer is an offline waking placeholder. |
| 15 | [Bot context menu](screenshots/15-bot-context-menu.jpg) | Right-click a Bot in the sidebar. | Context menu for pinning, unread, rename, conversation ID, hiding and deletion. |
| 16 | [Delete Bot confirmation — dummy Bot](screenshots/16-delete-confirmation.jpg) | Bot context menu → Delete. | Destructive-action confirmation. Cancel returns to the underlying chat. The delete action was not confirmed. |

## Account and support

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 03 | [Keyboard shortcuts](screenshots/03-keyboard-shortcuts.jpg) | Search → Keyboard shortcuts, or Cmd+/. | Shortcut reference dialog. Capture shows the macOS shortcut labels. |
| 17 | [Account menu](screenshots/17-account-menu.jpg) | Click the account/avatar button at the bottom-left. | Account menu with mobile, support, settings, add-account and logout actions. |
| 18 | [Support submenu](screenshots/18-support-menu.jpg) | Account menu → Support. | Nested submenu for help, shortcuts, feedback and About. |
| 19 | [About Grok Bot](screenshots/19-about.jpg) | Account menu → Support → About. | Small About dialog with version and Copy version info. |
| 20 | [Send feedback dialog](screenshots/20-feedback.jpg) | Account menu → Support → Send Feedback. | Feedback textarea, optional checkboxes, Cancel and disabled Send Feedback. |

## Settings

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 21 | [General settings](screenshots/21-settings-general.jpg) | Account menu → Settings → General. | Centered settings dialog with its own navigation and vertically scrollable content. |
| 22 | [Theme menu](screenshots/22-theme-options.jpg) | General settings → Theme dropdown. | Follow System / Light / Dark options. |
| 23 | [General settings — light theme](screenshots/23-settings-light-theme.jpg) | General settings → Theme → Light. | The captured light variant. Other screenshots predominantly use the dark theme. |
| 24 | [Language options](screenshots/24-language-menu.jpg) | General settings → Language. | Searchable language picker overlay. |
| 25 | [Timezone picker](screenshots/25-timezone-menu.jpg) | General settings → Timezone. | Searchable timezone picker with an Auto-detect option. |
| 26 | [Microphone options](screenshots/26-microphone-menu.jpg) | General settings → Microphone. | Device selector; the available device labels reflect the preview environment. |
| 27 | [Computer settings — offline](screenshots/27-settings-computer.jpg) | Settings → Computer. | Your computer and Bot computer sections. Local-machine setting and cloud-computer actions are limited by the offline preview. |
| 28 | [Reset computer confirmation](screenshots/28-reset-computer-confirmation.jpg) | Computer settings → Reset Bot’s Computer. | Confirmation dialog only. The reset action was not confirmed. |
| 29 | [Updates settings](screenshots/29-settings-updates.jpg) | Settings → Updates. | Automatic Updates toggle and current client version with Check for Updates. |

## Apps and plugins

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 30 | [Connect Apps — offline catalog](screenshots/30-connect-apps.jpg) | Click Connect apps at the bottom-left. | Catalog shell, search and category controls. Only the bundled offline app entry is available. |
| 31 | [App details — 1Password](screenshots/31-app-details.jpg) | Connect Apps → Open 1Password. | App details, description, connect action and information list. No account was connected. |
| 32 | [Your plugins — empty](screenshots/32-your-plugins.jpg) | Connect Apps → Your plugins. | Installed plugins empty state and private-skills section. |
| 33 | [App search — no offline results](screenshots/33-app-search-empty.jpg) | Connect Apps → search for calendar. | No-result search popover over the catalog. The live catalog is unavailable. |

## Computer placeholder

| State | Screenshot | How to enter | What this capture establishes |
|---|---|---|---|
| 09 | [Computer fullscreen — offline placeholder](screenshots/09-computer-fullscreen-offline.jpg) | Composer actions → Teach a task. | Fullscreen computer handoff remains at a switching/loading placeholder because no cloud computer is connected. |

## Navigation conventions

Close/X, Cancel, or Back returns to the preceding surface where those controls are visible. Context menus open by right-clicking a sidebar Bot. Settings and Connect Apps are overlays over the shell. macOS shortcut labels in these captures should be adapted if the clone targets other operating systems. No action connected a real account, sent feedback, uploaded a file, deleted a Bot, or reset a computer.
