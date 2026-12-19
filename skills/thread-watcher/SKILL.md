---
name: thread-watcher
description: >
  Watch any webpage chat thread (Teams, Slack, Discord, Intercom, LinkedIn, etc.) in
  near-realtime using a background Chrome tab, an in-page MutationObserver, and a local
  Python daemon that wakes an agent or runs a callback command when new messages arrive.
  Includes zero-disruption tab handling, visual tab marking, and a fallback timer pattern.
---

# Thread Watcher

Watch any live webpage chat for new messages in near-realtime without disrupting the user's active browser tab.

## How It Works

1. **Background tab (visibly marked)**: Keep the target chat open in an existing background tab in Chrome. Never call `select_page` with `bringToFront: true`. By default, the watcher marks the tab with a green target favicon and a `🟢 ` title prefix (maintained even when the SPA updates `document.title`) so the user can spot it in a crowded tab bar and avoid closing it. Customize with `--tab-prefix` or disable with `--no-mark-tab`.
2. **In-page `MutationObserver`**: Inject a lightweight observer into the tab that watches the message list DOM and appends unseen messages to `window.__tw[<namespace>].queue`.
3. **Local Python daemon**: Run `scripts/watch_webpage_chat.py` in the background. Every `--poll-seconds` (default 10s), it calls a local Chrome DevTools MCP HTTP endpoint (default `http://127.0.0.1:9225/mcp`, override with `--mcp-url` or `THREAD_WATCHER_MCP_URL`) to ensure the observer is installed and drain the queue.
4. **Deduplication**: Filter out IDs already recorded in the cursor JSON file (`seenIds` / `seenFallbacks`).
5. **Agent wake-up / callback**: When fresh messages arrive, wake the target agent thread or pipe the message JSON to a custom command (`--notify-cmd`). Pass `--debounce-seconds` and `--max-wait-seconds` (for example, `180` and `240`) to batch bursts into a single `[DIGEST]` every 3–4 minutes instead of waking on every message.
6. **Fallback / reinforcement timer**: Set a recurring fallback timer so the setup self-heals if the daemon exits, Chrome restarts, or the tab closes/reloads. Use a relaxed cadence — **once daily** (e.g. `0 9 * * *`) by default, or **3x/day** (e.g. `0 8,13,18 * * *`) for active, time-sensitive chats.

This two-part bridge avoids browser Content Security Policy (CSP) blocks on `localhost` and keeps auth tokens out of browser page JavaScript.

## Included Scripts and Templates

All paths below are relative to this skill folder:

- `scripts/watch_webpage_chat.py` — Main polling daemon and `MutationObserver` injector.
- `scripts/send_agy_message.py` — Generic Antigravity `thread-bridge` wake sender (configure via `AGY_BRIDGE_URL` / `AGY_BRIDGE_TOKEN_FILE` or CLI flags).
- `templates/notify_webhook.py` — Starter `--notify-cmd` handler that reads event JSON on `stdin` and forwards it to `THREAD_WATCHER_WEBHOOK_URL` (or prints a summary).
- `templates/selectors-slack.json` — Example selector config for Slack (copy and adapt for Discord, Intercom, LinkedIn, etc.).
- `templates/cursor.example.json` — Starter cursor JSON file (`seenIds`, `seenFallbacks`, `lastCheckedAt`).

### Built-in Presets
- `teams`: Microsoft Teams (`https://teams.cloud.microsoft/`)
- `messenger`: Facebook Messenger (`https://www.messenger.com/`, open thread view)
- `instagram`: Instagram Direct (`https://www.instagram.com/direct/t/...`, open thread view)
- `generic`: Generic ARIA/semantic chat list (`[role="log"]`, `[role="listitem"]`)

For any other web app (Slack, Discord, Intercom, LinkedIn, WhatsApp Web, etc.), copy `templates/selectors-slack.json`, customize the CSS selectors, and pass `--selectors-file <path.json>`.

### Batching / Debouncing Digests
For rapid back-and-forth chats (like Messenger or Instagram), batch incoming bursts into one digest instead of waking on every bubble:
- `--debounce-seconds 180`: wait 3 minutes of quiet after the latest unseen message before dispatching.
- `--max-wait-seconds 240`: flush no later than 4 minutes after the first unseen message in a continuous burst.
- `--ignore-id-regex ", You:"`: skip self-sent bubbles (for Messenger) so only incoming replies trigger wakes.

### Health Check / One-Shot Test

```bash
python3 scripts/watch_webpage_chat.py \
  --preset messenger \
  --title-contains "<contact or group name>" \
  --cursor-file /path/to/cursor.json \
  --once --dry-run
```

## Agent Adapters

### Custom / Webhook (Default)

Use `--agent custom --notify-cmd "<command>"`. When unseen messages arrive, the daemon pipes a JSON object `{"label": "...", "messages": [...]}` to the command's `stdin`:

```bash
THREAD_WATCHER_WEBHOOK_URL="https://example.com/webhook" \
python3 scripts/watch_webpage_chat.py \
  --preset generic \
  --selectors-file templates/selectors-slack.json \
  --title-contains "<chat title substring>" \
  --label "<short label>" \
  --cursor-file /path/to/cursor.json \
  --agent custom \
  --notify-cmd "python3 templates/notify_webhook.py"
```

If `--notify-cmd` is omitted with `--agent custom`, the daemon prints each event JSON line to `stdout`.

### Antigravity (`agy`)

1. **Seed cursor file**: Copy `templates/cursor.example.json` to your task folder and seed `seenIds` from the current messages in the tab.
2. **Start the realtime daemon** (`run_command` with `IsDaemon: true`, `WaitMsBeforeAsync: 500`):
   ```bash
   python3 scripts/watch_webpage_chat.py \
     --preset teams \
     --title-contains "<chat title substring>" \
     --label "<short label>" \
     --cursor-file /path/to/cursor.json \
     --agent agy \
     --thread-id <monitor-conversation-id> \
     --forward-to <owning-conversation-id>
   ```
   By default, `--agent agy` uses the bundled `scripts/send_agy_message.py` (override with `--agy-send-script` or `THREAD_WATCHER_AGY_SEND_SCRIPT`).
3. **Handle `[REALTIME]` wakes**:
   - Inspect the tab via `chrome-devtools:evaluate_script` (`waitForStableDom: false`) to capture full message text and any inline images (e.g. `blob:` images via `<canvas>.toDataURL('image/png')`).
   - Forward unseen messages to the owning thread via `send_message(Recipient="<owning-conversation-id>", Message=...)`.
   - Update `seenIds` and `lastCheckedAt` in the cursor file.
   - Do not reply in the watched chat unless explicitly instructed.
4. **Set a fallback / reinforcement timer**: Arm a relaxed daemon cron (`0 9 * * *` by default, or `0 8,13,18 * * *` for active chats) that:
   - Verifies the watcher daemon is still running and restarts it if it exited.
   - Checks open pages and reopens the chat in a background tab if the watched tab was closed.
   - Runs a one-shot DOM check to catch any missed messages and verify `window.__tw[<namespace>]` is installed.

### Codex / Claude Code

Use `--agent custom --notify-cmd "<your-wake-command>"` (adapting `templates/notify_webhook.py`) to route incoming message JSON into your Codex or Claude Code wake hook, webhook, or local script.
