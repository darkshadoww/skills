---
name: linkedin-outbound
description: >
  LinkedIn outbound automation using your real logged-in Chrome profile and Sales Navigator.
  Verify profiles, filter against an ICP, deduplicate by organization, send connection requests
  (no-note or personalized <300-char note), recover low-connection stub profiles, handle UI
  variants and throttling signals, and write resumable run logs.
---

# LinkedIn Outbound Automation

Use this skill to send LinkedIn connection requests, run Sales Navigator outreach, qualify lead lists against target criteria, and manage multi-day outbound runs safely.

## 0. Prerequisites & environment

- **Use your real logged-in Chrome profile** (via Chrome DevTools MCP, Claude-in-Chrome, or Codex Chrome). Never use an anonymous Playwright/headless profile where LinkedIn is logged out or triggers extra verification checks.
- Verify the active LinkedIn account before sending anything.
- For multi-step or multi-day campaigns, pair this skill with `workflow-execution` (`work/<campaign-name>/`) for write-ahead logging and resume checkpoints, and `browser-gate` if a security challenge or CAPTCHA appears.
- Always fetch a fresh tab list/context at the start of each session; never reuse stale tab IDs across sessions.

## 1. Target ICP definition

Define your target profile criteria before starting a run (and override only when explicitly requested). Example template:

- **Domain / Industry:** e.g. AI research labs, frontier AI teams, developer tools, or your target B2B vertical.
- **Org size:** e.g. 5–50 employees (early-stage) or 50–500 (growth).
- **Geography:** e.g. US / Bay Area / Remote.
- **Seniority / Roles:** e.g. Founder, CEO, CTO, VP Engineering, Staff/Principal Engineer, Research Scientist, Director of Operations.
- **Exclusions:** roles or org types outside your target criteria.

## 1.5 Pre-run list hygiene (before visiting any profile)

Lead exports frequently contain **multiple contacts at the same organization** (for example, Founder + COO + Director all at one 20-person company). Sending connection requests to multiple leaders at the same small org looks spammy and hurts acceptance rates.

**Always deduplicate by `Company Name` before starting a run.** Per organization, keep one lead (or your configured org cap) by picking the highest-ranked title for your goal:

```text
founder > owner > ceo > president > coo > cfo > cmo > cto > chief
> managing > principal > partner > director > head of > manager > vp
```

In a typical 1,400-row export, organization deduplication removes ~15–20% duplicate contacts.

After deduplication: sort by your priority field (e.g. `# Employees` descending, or relevance score), then queue `target_count + ~20` extra candidates as headroom for live skips (low-engagement, already pending, follow-only, etc.).

## 2. Live qualification (before clicking Connect or sending)

For every profile, **check these in order** and skip if any fail:

1. **Profile loaded:** not 404, not a login wall.
2. **Identity verified beyond name:** name-only matching is never enough. Verify the profile against multiple independent fields: current/recent employer, title/function, location, headline, and experience entries. If the profile cannot be verified beyond the name, skip as `identity-unverified`.
3. **Connection count / identity floor:** read the `<N> connections` / `<N> followers` line from the profile header.
   - If `0 < connections < 40`, treat it as a probable wrong or stub profile, not merely low engagement: do **not** connect, message, or spend an InMail credit yet. Run the low-connection recovery in §8.7; if no better profile is found, skip as `low-connections-unresolved`.
   - For connection-request campaigns, the default engagement gate skips `40 <= connections < 200` as `low` unless explicitly overridden.
   - If the header shows only followers and no connection count, apply the follower fallback (`followers >= 500`) in §5.3 / §8.2.
4. **Already connected / pending:** if the action row shows `Pending` or confirmed 1st-degree, skip and log.
5. **Title still matches target criteria:** profiles are often stale; if the current role drifted off-target, skip.
6. **Connect path available:** see §4 fallbacks before skipping.

Record every qualification decision per lead in the run log.

## 3. The Connect flow (happy path)

LinkedIn Sales Navigator accounts often **do not show a primary Connect button** on most profiles; Connect lives under the `...` **More** dropdown. Flow:

1. Navigate to the LinkedIn profile URL.
2. Wait ~3–4 seconds for the action row to render.
3. Click the **profile-card** `More` (`...`) button (there are usually two More buttons: one in the sticky top toolbar and one in the main profile card — click the main card one).
4. Click **Connect** in the dropdown menu.
5. When the invitation modal appears, either click **Send without a note** (default) or **Add a note** (see §5.2b).
6. Verify: the action row flips to `Pending` or a toast `"Invitation sent to <name>."` appears.

### Selectors and timings

- **More button:** `button[aria-label="More"]`, visible (`offsetParent !== null`). When multiple match, prefer the one whose ancestors contain `Save in Sales Navigator`, `View in Sales Navigator`, or `Message`.
- **Connect menuitem:** `a[aria-label*="to connect"]` or `[role="menuitem"]` with text `Connect`. Full aria-label looks like `Invite Firstname Lastname to connect`.
- **Send without a note:** button with text `"Send without a note"`. On some profiles this button is only reachable via a DOM tree walk from `document` (`querySelectorAll` can miss detached/shadow subtrees). Always use the `walk()` helper below.

Default delays:
- `navigate` → 3–4 s wait for load.
- `click More` → 400–1500 ms poll for the Connect menuitem.
- `click Connect` → 250–300 ms × 20 poll for the Send button.
- `Send click` → 500–900 ms for the toast / `Pending` state.
- **Mandatory safety pauses:** After every connection-request click, first verify and durably record `sent` or `uncertain`, then leave LinkedIn idle for at least **30 full seconds** before opening or reviewing the next profile. After any other live profile decision, wait at least **10 full seconds** before opening the next profile. After every 10th confirmed request in a run, take an additional **10-minute idle break** before resuming. Never shorten or overlap pauses with work on another LinkedIn profile.

## 4. When Connect is hidden (common cases)

**Do not skip on first failure.** Check these in order:

1. **Connect is inside the More dropdown** (Sales Navigator layout) — see §3. Clicking the top sticky toolbar's `More` button instead of the profile-card `More` button is the #1 false failure.
2. **Two More buttons** — always choose the `More` button in the profile-card action row (near `Sales Navigator` / `Message`), not the top bar one.
3. **Direct Connect button** (often profiles with fewer connections) — the action row may show a primary `Connect` button directly.
4. **"Message" primary button, no Connect visible** — not proof of 1st-degree connection. Non-1st-degree profiles with Open Profile / InMail often expose `Message` in the action row while `Connect` is still inside `More`. Always inspect `More` before logging `no-connect` or `already-connected`.
5. **"Follow" primary button, no Connect visible** — `Connect` is usually still inside `More` (row with a person-plus icon). Take a screenshot and inspect `More` before giving up.
6. **True follow-only profile** — no Connect anywhere, even under `More` (common for creators who disabled inbound invites). Log as `follow-only` and skip.
7. **Modal opens but ignores `.click()` on Send** — use the `walk()` + `realClick()` helper (§5.1), or real browser-level coordinate clicks (§8.6).
8. **Dropdown closes or isn't populated yet** — poll for the menuitem up to 4 seconds after clicking `More`.

**Diagnostic rule:** whenever a flow fails unexpectedly, take a screenshot before giving up. Most failures are wrong click targets visible in the UI.

## 5. Exact JavaScript helpers

### 5.1 Reusable walker + real-click helpers

```js
const sleep = ms => new Promise(r => setTimeout(r, ms));

// Tree walk that descends into shadowRoot subtrees that querySelectorAll misses.
const walk = (root, pred) => {
  const stack = [root.documentElement || root];
  while (stack.length) {
    const n = stack.pop();
    if (!n) continue;
    if (pred(n)) return n;
    if (n.shadowRoot) stack.push(n.shadowRoot);
    const kids = n.children;
    if (kids) for (let i = kids.length - 1; i >= 0; i--) stack.push(kids[i]);
  }
  return null;
};

// Full synthetic pointer/mouse click cascade for Ember/React LinkedIn components.
const realClick = (el) => {
  el.focus?.();
  const rect = el.getBoundingClientRect();
  const opts = {
    bubbles: true, cancelable: true, view: window,
    clientX: rect.left + rect.width / 2,
    clientY: rect.top + rect.height / 2,
    button: 0,
  };
  el.dispatchEvent(new PointerEvent('pointerover', opts));
  el.dispatchEvent(new PointerEvent('pointerdown', opts));
  el.dispatchEvent(new MouseEvent('mousedown', opts));
  el.dispatchEvent(new PointerEvent('pointerup', opts));
  el.dispatchEvent(new MouseEvent('mouseup', opts));
  el.dispatchEvent(new MouseEvent('click', opts));
  el.click();
};
```

### 5.2 Full connect-one-profile flow (no note)

Run after `navigate` completes. Polls each step and returns one of: `sent`, `already-pending`, `no-more`, `no-connect`, `no-send`.

```js
await (async () => {
  // Paste sleep/walk/realClick from §5.1 here.

  let moreBtns = [];
  for (let i = 0; i < 20; i++) {
    moreBtns = [];
    const stack = [document.documentElement];
    while (stack.length) {
      const n = stack.pop();
      if (!n) continue;
      if (n.tagName === 'BUTTON' && n.getAttribute('aria-label') === 'More' && n.offsetParent !== null) {
        moreBtns.push(n);
      }
      if (n.shadowRoot) stack.push(n.shadowRoot);
      const kids = n.children;
      if (kids) for (let j = kids.length - 1; j >= 0; j--) stack.push(kids[j]);
    }
    if (moreBtns.length) break;
    await sleep(400);
  }
  if (!moreBtns.length) return 'no-more';

  const pending = walk(document, n =>
    n.tagName === 'BUTTON' &&
    /^Pending$/i.test((n.textContent || '').trim()) &&
    n.offsetParent !== null
  );
  if (pending) return 'already-pending';

  // Prefer the More button inside the profile-card action row, not the top toolbar.
  let rightMore = null;
  for (const mb of moreBtns) {
    let p = mb.parentElement;
    for (let i = 0; i < 6 && p; i++) {
      const txt = p.innerText || '';
      if (/in Sales Navigator|Message/i.test(txt)) { rightMore = mb; break; }
      p = p.parentElement;
    }
    if (rightMore) break;
  }
  rightMore = rightMore || moreBtns[moreBtns.length - 1];
  realClick(rightMore);

  let connectItem = null;
  for (let i = 0; i < 15; i++) {
    await sleep(400);
    connectItem = walk(document, n => /to connect$/i.test(n.getAttribute?.('aria-label') || ''));
    if (connectItem) break;
  }
  if (!connectItem) return 'no-connect';
  realClick(connectItem);

  let sendBtn = null;
  for (let i = 0; i < 20; i++) {
    await sleep(400);
    sendBtn = walk(document, n =>
      n.tagName === 'BUTTON' && /send without a note/i.test(n.textContent || '')
    );
    if (sendBtn) break;
  }
  if (!sendBtn) return 'no-send';
  realClick(sendBtn);
  await sleep(500);
  return 'sent';
})()
```

### 5.2b Connect WITH a personalized note (one-call variant)

Use this when a campaign sends a **personalized connection note** (<300 chars) instead of "Send without a note". It handles direct Connect or `More → Connect → Add a note → fill textarea → Send` in one call.

**Key edge cases handled:**
1. **`await`-prefix the IIFE:** many browser eval tools return `{}` for an unawaited async IIFE. Always `await (async function(MSG){ ... })(...)`.
2. **Action-bar detector matches `/in Sales Navigator/`:** profiles show either `"Save in Sales Navigator"` or `"View in Sales Navigator"`, so matching only `"Save"` misses saved leads.
3. **Email-gate detection:** some 2nd/3rd-degree profiles prompt *"enter their email to connect"* with Send disabled. Detect the email input and return `email-gated`, then skip.
4. **Late rendering:** poll for both `"Add a note"` and the `textarea` (~300–400 ms × 12–16).
5. **Native textarea value setter:** assigning `.value = msg` directly is ignored by React state (leaving Send disabled). Use `Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set` and dispatch `input` + `change`.
6. **Connections floor first:** skips dormant/stub profiles early.

Returns: `sent:<name> (<noteLen>)`, `pending:<name>`, `no-action:<name>`, `no-connect:<name>`, `email-gated:<name>`, `low-connections:<name> (N)`, or `gated`/`404`/`no-addnote`/`no-textarea`/`no-send`/`fill-fail`.

```js
// Assumes §5.1 helpers (sleep, realClick) are defined or prepended.
await (async function (MSG) {
  const vis = el => { try { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && el.offsetParent !== null; } catch (e) { return false; } };
  const da = pred => {
    const out = []; const stack = [document.documentElement];
    while (stack.length) {
      const n = stack.pop(); if (!n) continue;
      try { if (pred(n)) out.push(n); } catch (e) {}
      if (n.shadowRoot) stack.push(n.shadowRoot);
      const k = n.children; if (k) for (let i = k.length - 1; i >= 0; i--) stack.push(k[i]);
    }
    return out;
  };
  const inBar = el => {
    let a = el;
    for (let i = 0; i < 12 && a; i++) {
      a = a.parentElement;
      if (a && /in Sales Navigator/i.test(a.innerText || '')) return true;
    }
    return false;
  };
  const name = (document.title || '').split('|')[0].trim();
  if (/custom-invite/.test(location.href)) return 'gated';

  // Connections floor (default 50; adjust per campaign) — skip dormant/stub accounts.
  const cm = (document.body.innerText || '').match(/([\d,]+)\+?\s+connections/i);
  if (cm) {
    const n = parseInt(cm[1].replace(/,/g, ''), 10);
    if (!isNaN(n) && n < 50) return 'low-connections:' + name + ' (' + n + ')';
  }

  let direct = null, moreBtn = null;
  for (let i = 0; i < 22; i++) {
    if (/custom-invite/.test(location.href)) return 'gated';
    if (/Page not found|isn.t available/i.test(document.body.innerText)) return '404';
    if (da(e => vis(e) && ['BUTTON', 'SPAN'].includes(e.tagName) && /^Pending$/.test((e.innerText || '').trim()) && inBar(e)).length) return 'pending:' + name;
    const inv = da(e => vis(e) && / to connect$/i.test(e.getAttribute('aria-label') || '') && inBar(e));
    if (inv.length) { direct = inv[0]; break; }
    const mores = da(e => vis(e) && e.tagName === 'BUTTON' && /^More$/i.test((e.getAttribute('aria-label') || e.innerText || '').trim()) && inBar(e));
    if (mores.length) { moreBtn = mores[0]; break; }
    await sleep(400);
  }
  if (!direct && !moreBtn) return 'no-action:' + name;

  if (direct) {
    realClick(direct);
  } else {
    realClick(moreBtn); await sleep(1400);
    if (da(e => vis(e) && e.getAttribute('role') === 'menuitem' && /Pending/i.test(e.innerText || '')).length) return 'pending:' + name;
    const mi = da(e => vis(e) && e.getAttribute('role') === 'menuitem' && /^Connect$/.test((e.innerText || '').replace(/\s+/g, ' ').trim()));
    if (!mi.length) return 'no-connect:' + name;
    realClick(mi[0]);
  }

  let addBtn = null;
  for (let i = 0; i < 16; i++) {
    await sleep(400);
    if (/custom-invite/.test(location.href)) return 'gated';
    const a = da(e => vis(e) && e.tagName === 'BUTTON' && /^Add a note$/i.test((e.innerText || '').trim()));
    if (a.length) { addBtn = a[0]; break; }
    if (da(e => vis(e) && e.tagName === 'INPUT' && /email/i.test((e.id || '') + (e.name || '') + (e.getAttribute('aria-label') || ''))).length) return 'email-gated:' + name;
  }
  if (!addBtn) return 'no-addnote:' + name;
  realClick(addBtn); await sleep(1000);

  let ta = null;
  for (let i = 0; i < 12; i++) {
    await sleep(300);
    const t = da(e => vis(e) && e.tagName === 'TEXTAREA');
    if (t.length) { ta = t[0]; break; }
  }
  if (!ta) return 'no-textarea:' + name;

  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
  setter.call(ta, MSG);
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  ta.dispatchEvent(new Event('change', { bubbles: true }));
  await sleep(500);
  if (ta.value.length < 20) return 'fill-fail:' + name;

  let send = null;
  for (let i = 0; i < 12; i++) {
    await sleep(300);
    const s = da(e => vis(e) && e.tagName === 'BUTTON' && /^Send( invitation)?$/i.test((e.innerText || '').trim()) && !e.disabled);
    if (s.length) { send = s[0]; break; }
  }
  if (!send) {
    if (da(e => vis(e) && e.tagName === 'INPUT' && /email/i.test((e.id || '') + (e.name || '') + (e.type || ''))).length) return 'email-gated:' + name;
    return 'no-send:' + name;
  }
  realClick(send); await sleep(1200);
  return 'sent:' + name + ' (' + ta.value.length + ')';
})("PASTE THE <300-CHAR NOTE HERE")
```

**Fast loop with Sales Navigator lists:** Sales Navigator often hides the public `/in/` URL. Resolve it via regular LinkedIn people search first:
1. Navigate to `https://www.linkedin.com/search/results/people/?keywords=<Name> <Company>`, read the top verified `a[href*="/in/"]` and degree (`1st/2nd/3rd` — skip `1st`).
2. Navigate to `https://www.linkedin.com/in/<slug>/`, wait ~3s, then run the IIFE above.
3. Optional: stash the function source once in `localStorage.__sf` (survives same-origin navigations) and invoke `await (eval('(' + localStorage.getItem('__sf') + ')'))("<note>")`.
4. Always verify the active sending LinkedIn account first.

### 5.3 Qualification probe — read connection count + primary action

```js
(() => {
  const connText = document.body.innerText.match(/([\d,]+|500\+)\s+connections/i);
  const followerText = document.body.innerText.match(/([\d,]+)\s+followers/i);
  const parseCount = (s) => s?.includes('+') ? 9999 : parseInt((s || '').replace(/,/g, ''), 10) || 0;
  const connections = parseCount(connText?.[1]);
  const followers = parseCount(followerText?.[1]);

  const actionTexts = Array.from(document.querySelectorAll('button, a'))
    .filter(b => b.offsetParent !== null)
    .map(b => (b.innerText || b.getAttribute('aria-label') || '').trim())
    .filter(Boolean);
  const hasConnect = actionTexts.some(t => /^Connect$/i.test(t) || /to connect$/i.test(t));
  const hasPending = actionTexts.some(t => /^Pending$/i.test(t));
  const hasMessage = actionTexts.some(t => /^Message$/i.test(t));
  const hasFollow = actionTexts.some(t => /^Follow$/i.test(t));

  return JSON.stringify({ connections, followers, hasConnect, hasPending, hasMessage, hasFollow });
})()
```

Default decision rules (override per campaign):
- `hasPending` → skip as `already-pending`.
- `0 < connections < 40` → run §8.7 low-connection identity recovery; if unresolved, skip as `low-connections-unresolved`.
- Connection-request campaigns: `40 <= connections < 200` → skip as `low` (acceptance rate on sub-200 accounts is very low).
- Sales Navigator InMail/message campaigns: `connections >= 40` can proceed if identity is verified.
- `connections === 0 && 0 < followers < 500` → skip as `low-fol` (hidden connection count).
- `connections === 0 && followers >= 500` → proceed (high follower count acts as the activity signal).
- `hasFollow && !hasConnect && !hasMessage` → inspect `More` dropdown before classifying as `follow-only`.

### 5.4 Extracting a lead list from a web table (optional)

When pulling leads from a paginated web app table instead of a CSV:

```js
await (async () => {
  for (let i = 0; i < 15; i++) {
    const btn = Array.from(document.querySelectorAll('button'))
      .find(b => /load more/i.test(b.innerText));
    if (!btn) break;
    btn.scrollIntoView();
    btn.click();
    await new Promise(r => setTimeout(r, 1500));
  }
  const headers = Array.from(document.querySelectorAll('th')).map(t => t.innerText.trim());
  const rows = Array.from(document.querySelectorAll('tbody tr'));
  const data = rows.map(r => {
    const cells = Array.from(r.querySelectorAll('td'));
    const obj = {};
    cells.forEach((c, idx) => { obj[headers[idx] || idx] = c.innerText.trim(); });
    return obj;
  });
  window.__leads = data;
  return data.length;
})()
```

## 6. Pacing, messaging rules, and daily caps

- **Default daily cap:** **40 connection requests per account.** Do not exceed without explicit user confirmation; LinkedIn restricts high-blast accounts.
- **Request pacing:** enforce a **minimum 30-second idle cooldown after every connection-request click**, a **minimum 10-second pause after every other live profile decision**, and an **additional 10-minute idle break after every 10th confirmed request**. Record `sent`, `uncertain`, or the exact non-send result before starting the pause. Never parallelize or hide pauses inside another profile's review. Organization-cap deferrals decided offline do not require the 10-second pause.
- **Message pacing:** after every visibly verified direct-message send, record the result and enforce a **minimum 5-second idle cooldown** before opening the next thread. Keep multi-idea messages in short paragraphs separated by exactly one empty line (`\n\n` in text). Avoid multiline `fill()` in LinkedIn's rich-text composer because it can expand one newline into multiple blank lines; type paragraph-by-paragraph with `Shift+Enter` breaks or use a verified paste, and confirm the composer DOM shows exact copy before clicking Send.
- **Full `/messaging/` page for direct messages:** prefer `https://www.linkedin.com/messaging/` (or a dedicated `/messaging/thread/new/?recipient=...` tab) over docked profile popups or drawers, which share state and can drift. Confirm the selected conversation header and recipient profile URL before typing, verify the message is not already in the thread, and confirm the sent text inside that same selected conversation after Send.
- **Hard stops vs. skips:** consecutive `no-more` / `no-connect` failures are skips, not a campaign stop. Stop immediately on any visible account restriction, unexpected logout, temporary-unavailable screen, unusual-activity warning, or verification/CAPTCHA gate.

## 7. Structured report & resumable run log

Save both a human-readable report (`run-YYYY-MM-DD.md`) and a machine-readable checkpoint (`run-log.json` or `ledger.jsonl`) inside your campaign folder (`work/<campaign-name>/`):

```markdown
# LinkedIn Run — YYYY-MM-DD

## Summary
- Source list: <filename>
- Sort / filter: <e.g. # Employees desc, title filter>
- Target cap: 40
- Sent: N
- Skipped: M (already-pending X, low-engagement Y, follow-only Z, other W)
- Errors: E

## Sent
| # | Name | Title | Company | # Employees | Connections | LinkedIn |
|---|------|-------|---------|-------------|-------------|----------|

## Skipped
| Name | Reason | LinkedIn |
|------|--------|----------|

## Errors
| Name | Error stage | LinkedIn |
|------|-------------|----------|
```

Update the machine-readable log **as you go** (write-ahead):
- `sent[]`: `{i, name, company, title, employees, connections, linkedin, note?}`
- `skipped[]`: `{name, company, reason, connections?, linkedin}`
- `errors[]`: failures other than expected skips
- `skip_permanently[]`: structural skips (true follow-only creators, hard opt-outs)
- `next_candidate_index_to_resume_from`: integer index into the sorted, deduplicated candidate list

## 8. Field learnings & edge cases

### 8.1 Fast-path timing
Target ~8–10 seconds per profile (excluding the mandatory cooldowns in §6):
- Page-ready poll: `250 ms × 15` (~3.75 s)
- Post-More wait: `400 ms`, then `250 ms × 10` for Connect
- Post-Connect wait: `250 ms × 20` for Send

Polling faster than ~250 ms risks dropped clicks while dropdown animations are still running.

### 8.2 Connection-count probe caveats
1. **Hidden connection counts (~8–10% of profiles):** `connections` reads as `0`. Never let `if (connections < THRESHOLD)` pass `0` through silently; check `followers >= 500` as the fallback and skip as `low-fol` otherwise.
2. **Side-panel false positives:** always use the *first* match in `document.body.innerText` (the profile header appears before "People also viewed" cards).
3. **Silent `.click()` drops:** always use `realClick(sendBtn)` instead of bare `sendBtn.click()`.

### 8.3 Custom-invite note caveats
1. **Scope note fields to `[role="dialog"]`:** LinkedIn's persistent messaging drawer can leave a second hidden `textarea` in the DOM. Global `textarea` queries can fill the wrong element and leave `Send invitation` disabled.
2. **Guard against ad-route URL overwrites:** after sending from a custom invite modal, LinkedIn occasionally lands on `/tscp-serving/dtag` during verification checks. Preserve the pre-send `/in/<vanity>/` URL as the canonical profile URL unless replaced by another verified `/in/` URL.

### 8.4 Visible-UI / Accessibility-tree fast path
When driving Chrome through accessibility snapshots / locator APIs rather than arbitrary JS:
1. Keep one verified LinkedIn tab and apply all §6 pauses strictly in series.
2. Check for direct `Invite <full name> to connect` inside `main` first; otherwise open `More` inside `main` and select `role="menuitem"` `Connect`.
3. Identify the invite modal specifically by heading `"Add a note to your invitation?"` (do not match arbitrary `role="dialog"` messaging overlays).
4. Wait ~900 ms after Connect and ~500 ms after `Add a note` before querying the textarea.
5. If `fill()` / `type()` silently no-op on React textareas, clear with `Meta+A`, `Backspace` and send per-character key presses (`press()`) in ~60-char chunks, refreshing the locator between chunks and verifying the `<length>/300` counter.
6. Refresh the DOM node right before clicking `aria-label="Send invitation"`.
7. Wait ~900 ms after Send and accept either `"Invitation sent to <name>"` (toasts may abbreviate suffixes/last names, e.g. `Alex R.`) or a live `Pending` button. If inconclusive, do one read-only re-check before logging `uncertain` — never click Send twice.
8. Classify deterministic gates cleanly: `enter their email to connect` → `email-required-gate`; `3 weeks after withdrawing` → `withdrawn-cooldown`.

### 8.5 Title-filter tips for noisy exports
Double-titles (such as `"Owner + Consultant"` or `"Founder + Practitioner"`) on 20–50 employee exports often belong to solo operators whose listed "employees" are part-time contractors. Prioritize operational or technical leadership titles (`CEO`, `CTO`, `COO`, `VP`, `Director of ...`, `Head of ...`) when targeting multi-person teams.

### 8.6 JS synthetic click degradation (~100+ invites)
After ~100+ connection invites in a single session, LinkedIn may silently ignore synthetic JS clicks on the Connect menuitem (dropdown closes, modal never opens, no error shown).
- **Detection:** 3+ consecutive `no-send` outcomes on valid 200+ connection profiles.
- **Fix:** switch to **real browser-level coordinate clicks** (CDP mouse events / `computer` `left_click`) for the remainder of the session. Note that fixed coordinates vary with viewport size and profile header height; derive fresh bounding-box coordinates via JS right before clicking (accounting for `SCALE` in §10), and skip cleanly if a click hits an overlay.

### 8.7 Low-connection stub profile recovery
Profiles with `1–39` connections are frequently wrong accounts, enrichment mis-resolutions, or stub profiles. Before spending an InMail credit or connecting:
1. Search Google: `site:linkedin.com/in "<Full Name>" "<Company>"` and `site:linkedin.com/in "<Full Name>" "<Title>" "<Company>"`.
2. Search LinkedIn people search and Sales Navigator by name + current/past company + location.
3. Compare multiple independent fields (employer, title, work history, location, photo).
4. Switch if a verified match has `connections >= 40` (or hidden connections with `followers >= 500`); otherwise skip as `low-connections-unresolved`.

### 8.8 Uncertain mid-command disconnects
If a JS execution returns `"Detached while handling command"` after clicking `More → Connect`, the invite may have succeeded server-side. **Do not retry that profile the same day.** Log as `uncertain` and verify in LinkedIn's Sent Invitations page later.

### 8.9 CDP renderer-timeout soft-throttle signal
If LinkedIn starts triggering consecutive `Runtime.evaluate timed out` / frozen-renderer errors (especially near weekly caps), treat **3 consecutive timeouts as a hard stop** for the run. LinkedIn is likely rate-limiting SPA payloads; stop and resume on a later day.

### 8.10 Permanent-skip list
Maintain `skip_permanently[]` in your run log for structural skips (e.g., creator accounts with follow-only settings) so future runs drop them before navigating.

## 9. Things to never do

- Never exceed **40 requests/day** without explicit user confirmation.
- Never send an unapproved templated note when your campaign policy is no-note.
- Never retry a profile the same day after a confirmed or uncertain send.
- Never skip identity verification or the low-connection gate.
- Never dismiss or attempt to bypass a security check / phone verification / CAPTCHA — stop and hand off to the user (or use `browser-gate`).
- Never store run logs or lead data outside the designated campaign folder.

## 10. Sales Navigator lead-search connect

For finding Director+ or senior leaders directly by company on `/sales/search/people`:

**Reusable search URL (swap `<ORGID>` and `<NAME>`):**
```text
/sales/search/people?query=(filters:List((type:SENIORITY_LEVEL,values:List((id:220,text:Director),(id:320,text:Owner%2520%252F%2520Partner),(id:310,text:CXO),(id:300,text:Vice%2520President))),(type:CURRENT_COMPANY,values:List((id:urn%3Ali%3Aorganization%3A<ORGID>,text:<NAME>,selectionType:INCLUDED)))))
```
- Seniority IDs: `220` = Director, `320` = Owner/Partner, `310` = CXO, `300` = Vice President.
- Find `<ORGID>` by typing the company into the **Current company** filter and clicking Include — the URN appears in the URL.
- Check `"<N> employees on LinkedIn"` on the company header against your size gate.

**Hybrid JS-locate + real mouse-click flow:**
1. Synthetic JS clicks often fail to open Sales Navigator lead-card `...` menus. Use JS to locate the element and return center coordinates, then issue a real CDP/mouse click.
2. Scope to `ol.artdeco-list > li.artdeco-list__item`, find `button[aria-label^="See more actions for <name>"]`, `scrollIntoView({ block: 'center' })`, and click its center.
3. Walk the open menu for `/^Connect(\s*[—-]\s*Pending)?$/`. Skip if `"Connect — Pending"`.
4. In the `"Send invitation"` modal, verify the target name and click `"Send Invitation"`. Confirm the modal closes afterward.
5. **Coordinate scaling gotcha:** browser-input clicks often use screenshot-pixel coordinates while `getBoundingClientRect()` returns CSS pixels. Compute `SCALE = screenshotWidth / window.innerWidth` and multiply JS coordinates by `SCALE` before clicking.
6. Scroll the **results pane** (not the left filter sidebar) as cards virtualize out of the DOM, and re-derive coordinates immediately before each click.
