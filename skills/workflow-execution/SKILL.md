---
name: workflow-execution
description: >
  Run long, multi-step, recurring, or stateful agent work without losing progress across
  compactions, crashes, or handoffs. Use when a task processes many items (leads, files,
  outreach, migrations), runs long research, operates on a schedule/webhook, or drives a
  browser. Uses a standardized `work/<task-name>/` layout with a static plan (`AGENTS.md`),
  a bounded live state file (`STATE.md`), true write-ahead logging (`ledger.jsonl` or
  `ledger.md`), concurrency locks, and explicit paths for stateless shells.
---

# Workflow Execution

**Core principle: files on disk are the source of truth, not your context window.**
Write state as you work so a fresh agent (or you, after compaction or a crash) can resume by reading a small set of files, never by remembering.

**The handoff test:** could a fresh agent take over from `work/<task-name>/` alone, without double-sending or re-doing work? If not, fix the folder.

## When to use this

**Required** when a task:
- processes a batch of items (leads, emails, files, tickets, records),
- is research-heavy or spans multiple turns, wakes, or days,
- runs on a schedule, webhook, or multi-agent handoff, or
- drives a browser (browser runs are slow, interruptible, and easy to double-execute).

**Not required** for quick one-shot tasks. Inside a code repository with short edits, git and the repo files are usually sufficient state.

## Standard folder layout

Use a kebab-case folder at `work/<task-name>/` (or `~/work/<task-name>/` for cross-project personal/ops tasks).

```text
work/<task-name>/
├── AGENTS.md        # Static plan & rules (write once; never append run logs here)
├── STATE.md         # Live snapshot & cursor (<= 100 lines, overwritten in place)
├── ledger.jsonl     # Append-only event log (default for >20 items or multi-run)
├── findings.md      # Optional: dated, sourced research notes
├── decisions.md     # Optional: choices made or ruled out, with reasons
├── evidence/        # Raw downloads, screenshots, receipts, exports, helper scripts
└── archive/         # Rotated older ledgers if a Markdown ledger grows large
```

For small one-shot tasks (<= 20 items, single session), a compact Markdown table in `ledger.md` is fine instead of `ledger.jsonl`.

### Stateless shell rule (no persistent `cd`)

Do not rely on `cd` persisting across tool calls. Many agent runners start each shell command in a fresh session.
Declare `TASK_DIR` explicitly and address files directly:

```bash
TASK_DIR="work/<task-name>" # or "$HOME/work/<task-name>"
tail -n 20 "$TASK_DIR/ledger.jsonl"
```

## 1. `AGENTS.md` — static plan (write once)

Keep `AGENTS.md` short and stable. **Never append chronological run logs or status updates to `AGENTS.md`.** Put changing state in `STATE.md` and history in the ledger.

Include only five sections:
- **Goal** — one or two sentences stating the done-condition.
- **Schema** — what one unit of work is and its fields (e.g., `id, target, status, receipt, note`).
- **Status vocabulary** — a small closed set (e.g., `todo / in_progress / done / waiting / skipped / failed / uncertain`) with one line per status.
- **Logging & concurrency rules** — ledger format (`ledger.jsonl` or `ledger.md`), write-ahead rule, and lock rule for external actions.
- **Resume protocol** — exact files to read first (`AGENTS.md`, `STATE.md`, last 20 lines of the ledger) and how to reconcile before acting.

## 2. `STATE.md` — live snapshot (<= 100 lines)

`STATE.md` holds the current picture so a resuming agent never has to scan a huge ledger. **Overwrite `STATE.md` in place** after each meaningful milestone; keep it at or under 100 lines.

Required fields:

```markdown
# State: <task-name>
- **Status:** active | waiting | done | archived
- **Last updated:** YYYY-MM-DDTHH:MM:SSZ
- **Owner thread:** <conversation or session ID>
- **Active schedules:** <cron/automation IDs, or none>
- **Cursor:** <exact next item ID or next concrete step>

## Summary
- Counts or current key facts (3–6 bullets max)

## Open blockers / Waiting on
- Item or dependency + next check trigger
```

## 3. True write-ahead ledger (intent before action)

Writing *after* an action leaves a crash window where an email, message, payment, or form submit succeeded externally with no local record. Use true write-ahead logging for every external side effect:

1. **Check before acting:** look up the item ID in the ledger (`grep` / `jq` / Python). Never act blind.
2. **Write intent first:** before executing an external action, append an `in_progress` line with timestamp, item ID, intended action, and target.
3. **Execute the action.**
4. **Write completion immediately:** append a `done` line with the external receipt/message/booking ID, or a `failed` / `uncertain` line with the exact error and reason.
5. **Always record the reason** on every `skipped`, `failed`, or `uncertain` entry so "why" survives.

### JSONL format (default for >20 items or multi-run tasks)

One compact JSON object per line in `ledger.jsonl`:

```json
{"ts":"2026-12-07T23:00:00Z","id":"vendor-01","status":"in_progress","action":"send_email","target":"ops@example.com"}
{"ts":"2026-12-07T23:00:04Z","id":"vendor-01","status":"done","action":"send_email","receipt":"msg_19c8a...","note":"Sent quote request"}
```

To inspect state without blowing context:
- Read only recent activity on resume: `tail -n 20 "$TASK_DIR/ledger.jsonl"`
- Look up one item before acting: `grep '"id":"vendor-01"' "$TASK_DIR/ledger.jsonl"`
- Compute current per-item status (latest entry per `id`) with a one-line script when needed.

### Keeping ledgers bounded

- Never read an entire 50+ KB ledger into context on every wake. Rely on `STATE.md` for current state and query `ledger.jsonl` for specific IDs.
- If a `ledger.md` file exceeds ~200 lines (~20 KB), move older entries to `archive/ledger-YYYY-MM-DD.md` (or switch to `ledger.jsonl`) and refresh `STATE.md`.
- On recurring wakes where nothing changed, update `Last updated` in `STATE.md` instead of appending repetitive no-op rows to the ledger.

## 4. Ownership and concurrency

When schedules, webhooks, or multiple agents can touch the same task folder:
- Record `Owner thread` and `Active schedules` in `STATE.md`.
- Before any run that sends external messages or mutates remote state, acquire an atomic lock directory (`mkdir "$TASK_DIR/.lock"`) and write `owner.json` (`session`, `pid`, `started_at`, `action`) inside it.
- If `$TASK_DIR/.lock` already exists and is fresh (< 15 minutes old, or its PID is alive), exit cleanly without acting. If it is stale, inspect live state first, then clear and re-acquire.
- Remove `$TASK_DIR/.lock` as soon as the run finishes (including on error).

## 5. Research variant

For investigations or comparisons without a fixed item list:
- Keep `AGENTS.md` (question, scope, decision criteria) and `STATE.md` (current status, open questions, next step).
- Log verified facts with date and source URL/path in `findings.md`.
- Log choices made or ruled out (with reasons) in `decisions.md`.
- Save downloaded PDFs, exports, and screenshots in `evidence/`.

## 6. Resume protocol

On every new session, scheduled wake, or post-compaction re-entry:
1. Read `$TASK_DIR/AGENTS.md` and `$TASK_DIR/STATE.md`.
2. Read the last 20 lines of `$TASK_DIR/ledger.jsonl` (or `ledger.md` if small).
3. If the latest record for any item is `in_progress` or `uncertain`, reconcile against the live external system (sent mail, message history, remote page) before retrying.
4. Acquire `$TASK_DIR/.lock` if performing external actions.
5. Continue from the cursor in `STATE.md`.

## 7. Task completion and lifecycle

When a task reaches its done-condition:
1. Update `STATE.md`: set `Status: done`, write the final summary, and verify `Active schedules: none` (cancel any task-specific schedules you no longer need).
2. Remove any `.lock` directory and temporary files.
3. Move finished task folders from `work/<task-name>/` to `work/archive/<task-name>/` (or set `Status: archived` if external scripts reference the path) so active folders stay easy to scan.

## Keep it lean

Write only what the next agent needs to act accurately: IDs, statuses, receipts, reasons, and next actions. Skip essays and play-by-play narration.
