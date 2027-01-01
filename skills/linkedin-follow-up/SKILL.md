---
name: linkedin-follow-up
description: >
  Automated, reply-aware follow-up bumps for LinkedIn /messaging/ threads. Scrapes the live
  inbox DOM directly (no browser extension required), stops immediately if the recipient
  replied, verifies exact touch counts inside each thread, and sends spaced follow-ups on a
  T+N day cadence.
---

# LinkedIn: Follow Up on Message Threads

Scan `/messaging/` for outbound threads where the other person has not replied yet, verify the touch count and elapsed days, and send a short follow-up bump (for example, nudging on a coffee chat or sharing a helpful link).

## 0. Prerequisites & defaults

- **Real logged-in Chrome profile:** attach via Chrome DevTools MCP, Claude-in-Chrome, or Codex Chrome.
- **No browser extension dependency:** reads the live `/messaging/` DOM directly so both outbound messages and inbound replies are visible.

Default flags:

| Flag | Default | Meaning |
|---|---|---|
| `--min-days N` | `5` | Minimum days since your last message before sending the next touch (e.g. Touch 1 at T+0, Touch 2 at T+5, Touch 3 at T+10) |
| `--max-touches N` | `3` | Maximum total outbound messages per thread before stopping permanently |
| `--cap N` | `25` | Optional per-run send cap |
| `--oldest-first` | `on` | Process older un-bumped threads first |

## 1. Open `/messaging/` and scrape the virtualized list

Navigate to `https://www.linkedin.com/messaging/` and wait 3 seconds.

### Handling list virtualization and search

1. **Scroll with real wheel events:** LinkedIn's left conversation pane virtualizes (~10–15 threads at first), and programmatic `scrollTo` does not reliably trigger lazy-loading. Scroll the left conversation column (~x=300, y=500) with real mouse-wheel events, ~10–20 ticks at a time.
2. **Union multiple scrapes:** a single DOM snapshot can omit ~10–15 threads across virtualization gaps. Re-scrape after scrolling and merge into a `Map` keyed by participant name / conversation link before finalizing your candidate list.
3. **Use the search box to open specific threads:** sending a bump moves that thread to the top of the list and shifts everything below it. Once you build your target list, click **"Search messages"**, type a **single first-name or distinctive surname token** (full `"First Last"` strings often return *"We didn't find anything"* in LinkedIn's search), press `Return`, wait ~2–3 seconds, and click the matching thread.

### Scrape the conversation list

```js
(() => {
  const items = document.querySelectorAll('.msg-conversation-listitem__link');
  const out = [];
  items.forEach(a => {
    const name = a.querySelector('.msg-conversation-listitem__participant-names')?.innerText?.trim() || null;
    const snippet = a.querySelector('.msg-conversation-card__message-snippet, [class*="message-snippet"]')?.innerText?.trim() || '';
    const time = a.querySelector('time, [class*="timestamp"]')?.innerText?.trim() || null;
    const lastFromYou = /^You:/.test(snippet);
    out.push({ name, snippet: snippet.replace(/^You:\s*/, ''), time, lastFromYou });
  });
  window.__liInbox = out;
  return { count: out.length };
})()
```

- `lastFromYou === true` → you sent the last message → candidate for follow-up (pending in-thread verification).
- `lastFromYou === false` → **they replied last → SKIP permanently.**

## 2. Open each thread, verify no reply, and count touches

**Important DOM rules:**
- Do **not** rely solely on snippet classification (`M1` vs `M2`) to determine the touch count — always open the thread and count messages.
- Do **not** rely on an `/outgoing/` regex on `.msg-s-event-listitem` alone for reply detection (DOM classes can misclassify). Use the list-level `You:` prefix (`lastFromYou === true`) **plus** an in-thread body inspection for short replies like `"Sounds good"` or emoji reactions.
- Note: `.msg-s-message-group` often returns `0` in LinkedIn's DOM; read `.msg-s-event-listitem__body` instead.

Install session helpers (reinstall if the page reloads):

```js
window.__rc = (e) => {
  e.focus && e.focus();
  const r = e.getBoundingClientRect();
  const o = { bubbles: true, cancelable: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0 };
  ['pointerover', 'pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach((t, i) => {
    const Ev = (i < 2 || i === 3) ? PointerEvent : MouseEvent;
    e.dispatchEvent(new Ev(t, o));
  });
  e.click && e.click();
};

window.__openByName = (name) => {
  const items = [...document.querySelectorAll('.msg-conversation-listitem__link')];
  const el = items.find(a => (a.querySelector('.msg-conversation-listitem__participant-names')?.innerText || '').includes(name));
  if (!el) return { ok: false, n: items.length };
  el.scrollIntoView({ block: 'center' });
  window.__rc(el);
  return { ok: true };
};

window.__inspect = () => {
  const evs = [...document.querySelectorAll('.msg-s-event-listitem')];
  const msgs = evs.map(e => (e.querySelector('.msg-s-event-listitem__body')?.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean);
  const box = document.querySelector('.msg-form__contenteditable, div[contenteditable="true"]');
  const hdr = (document.querySelector('h2.msg-entity-lockup__entity-title, .msg-thread__link-to-profile')?.innerText || '').trim();
  const sub = (document.querySelector('.msg-entity-lockup__entity-subtitle')?.innerText || '').trim();
  const times = [...document.querySelectorAll('.msg-s-message-list__time-heading, time')].map(t => t.innerText.trim()).filter(Boolean);
  return { hdr, sub, nMsgs: msgs.length, msgs: msgs.map(m => m.substring(0, 120)), times, hasCompose: !!box };
};
```

Decision checks after `__openByName(name)` → wait 2s → `__inspect()`:
- `hasCompose === false` → restricted / InMail-only thread with no active reply box → **skip**.
- Any inbound message visible in `msgs` → **skip forever**.
- Last message timestamp is younger than `--min-days` → **skip for now**.
- `nMsgs >= --max-touches` → **at cap, stop messaging permanently**.
- Otherwise, draft the next touch (`nMsgs === 1` → Touch 2; `nMsgs === 2` → Touch 3).

## 3. Draft concise follow-up templates

Keep bumps short, polite, and zero-guilt. Swap the placeholder angles for your own networking, coffee-chat, or project context:

### Touch 2 (T+5 days — brief nudge with fresh context)

```text
{FirstName}, bumping this in case it got buried. Happy to share notes on {fresh_angle_or_project} if that's useful.

Would a quick 15-min coffee chat next week work?
```

### Touch 3 (T+10 days — low-pressure close or resource drop)

```text
Last note {FirstName} - I put together {short_link_or_summary} on {topic} that might be relevant to what you're doing at {OrgName}.

No worries if timing isn't right, happy to stay connected either way.
```

Formatting hygiene:
- Replace `—`/`–` with `-`, smart quotes with straight quotes, and use one blank line (`\n\n`) between paragraphs.
- Never send more than `--max-touches` messages if there is no reply.

## 4. Send, verify, and recover

1. Focus `.msg-form__contenteditable`, click inside it, and type with real keyboard events. Separate paragraphs with two `Shift+Return` presses (**never plain `Return`**, which submits immediately).
2. Wait ~2 seconds after the last keystroke, verify the composer text and recipient header match, then click **Send**.
3. Wait 2 seconds and verify the send landed:
   ```js
   (() => {
     const evs = [...document.querySelectorAll('.msg-s-event-listitem')];
     const box = document.querySelector('.msg-form__contenteditable, div[contenteditable="true"]');
     return {
       n: evs.length,
       last: (evs.at(-1)?.querySelector('.msg-s-event-listitem__body')?.innerText || '').slice(0, 60),
       empty: (box?.innerText || '').trim() === ''
     };
   })()
   ```
   Expect `n` to increment by 1 and `empty === true`.
4. **Unstable-tab recovery:** if LinkedIn navigates or reloads between turns (wiping `window.__*` helpers), reinstall `__rc`, `__openByName`, and `__inspect` at the start of each batch.
5. **Uncertain-send recovery:** if the browser disconnects during a Send click, **do not blind-resend**. On reconnect, reopen the thread with `__inspect()` and check `nMsgs` and the last bubble text first.

## 5. Logging, pacing, and hard stops

- Append every action and skip reason to `work/<campaign-name>/ledger.jsonl` (write-ahead `in_progress` before Send, `sent_verified` / `replied_skip` / `at_cap` / `restricted` immediately after).
- Wait **30–60 seconds** between follow-ups and spread large backlogs across daily runs rather than blasting 60+ messages in one sitting.
- **Hard stops:** halt immediately if a `"weekly message limit"` banner, account restriction, or security/verification challenge appears.
