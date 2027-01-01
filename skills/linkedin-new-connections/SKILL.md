---
name: linkedin-new-connections
description: >
  Qualify and message newly accepted LinkedIn connections for networking, coffee chats, or
  outbound follow-through. Scrapes recent connections, verifies current role and employer,
  deduplicates against local logs and the live conversation thread, chooses general or
  in-person coffee-chat framing, and sends via an isolated compose URL.
---

# LinkedIn: Message New Connections

Turn genuinely new, qualified connections into at most one short, human first message (for coffee chats, networking, or outreach). Treat `"new connection"` as a source label, not proof that the conversation is new.

## 0. Prerequisites & defaults

- **Real logged-in Chrome profile:** attach via Chrome DevTools MCP, Claude-in-Chrome, or Codex Chrome. Never use a fresh Playwright profile.
- **No private extension required:** this workflow deduplicates directly against your local run log and the live LinkedIn conversation thread.
- Pair with `workflow-execution` (`work/<campaign-name>/`) for write-ahead logging on batches.

Default flags:

| Flag | Default | Meaning |
|---|---|---|
| `--days N` | `7` | Target connections accepted in the last N days |
| `--cap N` | `25` | Max messages to send in one run |
| `--dry-run` | `off` | Draft and log messages without clicking Send |

## 1. Pre-send gates (pass in order)

1. **Verify the sender account:** open LinkedIn and confirm the `Me` menu matches the expected account. Stop on any mismatch.
2. **Verify the recipient:** match the intended person using current company, title, location, and work history. Skip if identity is ambiguous.
3. **Qualify the current role:** verify against your target criteria (for example, Frontier AI researchers, founders, engineering leaders, or target buyers). A 1st-degree connection or an outdated role is not qualification evidence.
4. **Exclude existing contacts from local logs / CRM:** search your local run logs (`ledger.jsonl`, `send-log.json`, markdown reports) and any CRM by canonical `/in/` URL first, then normalized name + company. Also check connection-request logs — if you connected **with a note**, that thread already has a message and is not a cold first-message target.
5. **Inspect the live thread (authoritative check):** open the recipient's LinkedIn thread or compose view. If **any** prior sent or received message appears (including a connection note), skip as `existing_thread`. Logs can lag; the live thread is the source of truth.
6. **Prevent channel collisions:** do not stack a LinkedIn DM on top of a recent cold email or InMail to the same person.
7. **Respect suppressions:** skip anyone marked do-not-contact, opted out, or previously declined.

## 2. Step-by-step discovery & enrichment

### Step 2.1 — Open recent connections

Navigate to:

```text
https://www.linkedin.com/mynetwork/invite-connect/connections/
```

Wait 3–4 seconds for the SPA shell to render.

### Step 2.2 — Scrape and scroll the virtualized connections list

LinkedIn's connections list uses an **inner scroll container** (`window.scrollBy` does nothing). Set `window.__liDaysN = <N>` first, then locate the scrollable element (`scrollHeight > clientHeight`) and scrape until all visible cards exceed `N` days:

```js
window.__liDaysN = 7;

await (async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const scroller = Array.from(document.querySelectorAll('*'))
    .find(el => el.scrollHeight > el.clientHeight + 200 && el.clientHeight > 300)
    || document.scrollingElement;

  const parseAgo = (txt) => {
    if (!txt) return null;
    const m = txt.match(/(\d+)\s*(minute|hour|day|week|month|year)s?\s*ago/i);
    if (!m) return null;
    const n = parseInt(m[1], 10);
    const u = m[2].toLowerCase();
    return u === 'minute' ? n / 1440 : u === 'hour' ? n / 24 : u === 'day' ? n
         : u === 'week' ? n * 7 : u === 'month' ? n * 30 : n * 365;
  };

  const scrape = () => {
    const cards = document.querySelectorAll('.mn-connection-card, [class*="mn-connection-card"], li[class*="connection"]');
    const out = [];
    cards.forEach(card => {
      const link = card.querySelector('a[href*="/in/"]');
      const profileUrl = link?.href || null;
      const name = card.querySelector('[class*="connection-card__name"]')?.innerText?.trim()
                || link?.innerText?.trim() || null;
      const headline = card.querySelector('[class*="connection-card__occupation"], [class*="occupation"]')?.innerText?.trim() || null;
      const agoText = card.innerText.match(/Connected[^\n]+/)?.[0] || '';
      out.push({ profileUrl, name, headline, agoText, ageDays: parseAgo(agoText) });
    });
    return out;
  };

  let lastCount = 0, stableTicks = 0;
  for (let i = 0; i < 50; i++) {
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: 'instant' });
    await sleep(1200);
    const cards = scrape();
    if (cards.length === lastCount) {
      if (++stableTicks >= 3) break;
    } else {
      stableTicks = 0;
      lastCount = cards.length;
    }
    const allOld = cards.length > 0 && cards.every(c => c.ageDays !== null && c.ageDays > (window.__liDaysN || 7));
    if (allOld) break;
  }

  window.__liConnections = scrape().filter(c => c.ageDays !== null && c.ageDays <= (window.__liDaysN || 7));
  return { inWindow: window.__liConnections.length };
})()
```

### Step 2.3 — Resolve current employer & location accurately

Headlines often contain taglines rather than the real organization name. Before naming a company or city in a message:

1. Load `https://www.linkedin.com/in/<slug>/details/experience/` (or inspect the top `Present` experience entry on the profile).
2. Read the current role title, current employer, and visible profile location:

```js
(() => {
  const fullName = document.querySelector('h1')?.innerText?.trim() || document.title.split('|')[0].trim();
  const expSection = document.querySelector('[id*="experience"]')?.parentElement;
  const title = expSection?.querySelector('[class*="t-bold"] span:not(.visually-hidden)')?.innerText?.trim() || null;
  const company = expSection?.querySelector('.t-14:not(.t-bold) span:not(.visually-hidden)')?.innerText?.trim() || null;
  return { fullName, title, company };
})()
```

3. For **in-person coffee-chat framing**, only mention a city/visit window when the person's visible profile location is realistically reachable for your trip. Never guess location from company HQ.

## 3. Message framing & templates

Keep every first message short, specific, and human: **one brief background hook, one genuine reason to connect tied to their work, and one low-friction ask.**

### General coffee-chat / networking intro

```text
Hi {first_name}, quick background: {your_one_line_background}. I've been following {focus_or_company_work} and would love to exchange notes on {topic}. Open to a quick 15-min chat this week?
```

### Active-trip in-person coffee chat (when visiting a city)

```text
Hi {first_name}, quick background: {your_one_line_background}. I'll be in {city} {visit_window} meeting a few {peer_group} folks and would love to grab coffee and hear how you're approaching {focus}{company_clause}. Open to meeting up?
```

### Optional role/topic bucketing

Classify `(headline + " " + title + " " + company).toLowerCase()` top-to-bottom to customize `{focus}` or `{topic}` automatically:

| Bucket | Regex (first match wins) | Example `{topic}` / `{focus}` |
|---|---|---|
| Research / Pretraining / RL | `research scientist\|pretraining\|post-training\|alignment\|rlhf\|interpretability` | `reasoning/post-training evals and what's breaking in practice` |
| Agents / Applied AI | `agent\|ai engineer\|llm\|inference\|applied ai` | `agent reliability and real-world tool use` |
| Infra / Systems | `mlsys\|distributed\|cuda\|kernel\|infra\|platform` | `inference latency and systems tradeoffs` |
| Product / Founder | `founder\|cto\|vp engineering\|product\|head of ai` | `what you're building at {company} and how teams are shipping AI` |
| Default | *(fallback)* | `what you're working on lately` |

### Copy hygiene rules

- Use natural `{first_name}` without credential clutter (for example, strip `, PhD` or `MBA`; keep `Dr.` only if clinically/academically natural).
- Replace `—` / `–` with `-`, smart quotes with straight quotes, and strip trailing whitespace.
- Do not add `"thanks for connecting"`, hollow compliments, product pitches, or multiple CTAs.
- Read the rendered message once to ensure no mail-merge repetition (e.g., naming the company twice).

## 4. Reliable compose & send mechanics

### Preferred method: dedicated tab + isolated compose URL

Opening the docked messaging widget or `/messaging/` list in a shared browser session risks UI drift if another tab navigates. Instead, use one dedicated tab and route through each recipient's profile **Message** button:

1. Open a dedicated tab and navigate to `https://www.linkedin.com/in/<slug>/`. Wait ~3s.
2. Click the profile-card **Message** button:
   ```js
   await (async () => {
     const sleep = ms => new Promise(r => setTimeout(r, ms));
     const findBtn = () => Array.from(document.querySelectorAll('button, a'))
       .filter(e => e.offsetParent !== null)
       .find(e => /^message$/i.test((e.innerText || e.getAttribute('aria-label') || '').trim()));
     let btn = findBtn();
     for (let i = 0; i < 10 && !btn; i++) { await sleep(400); btn = findBtn(); }
     if (!btn) return { error: 'no-message-button' };
     btn.click();
     await sleep(2500);
     return { url: location.href };
   })()
   ```
   This routes to `/messaging/thread/new/?recipient=<urn>` (or opens the dedicated thread view) pinned to that recipient.
3. **Thread check (mandatory gate):** inspect or screenshot the open compose view. Confirm the recipient chip matches the target person **and** the history area above `"Write a message..."` is completely empty. If any prior message exists, **skip**.
4. **Type the message cleanly:** LinkedIn's rich-text editor (`[contenteditable="true"][role="textbox"]`) can turn direct multiline `fill()` / paste newlines into extra blank paragraphs. Either type paragraph-by-paragraph with two `Shift+Return` presses between paragraphs (never plain `Return`, which sends immediately), or use `execCommand('insertText')` + `insertParagraph`:
   ```js
   await (async (text) => {
     const sleep = ms => new Promise(r => setTimeout(r, ms));
     const editor = document.querySelector('[contenteditable="true"][role="textbox"]')
                 || document.querySelector('.msg-form__contenteditable[contenteditable="true"]');
     if (!editor) return { error: 'no-editor' };
     editor.focus();
     const paras = text.split(/\n\n+/);
     for (let i = 0; i < paras.length; i++) {
       document.execCommand('insertText', false, paras[i]);
       if (i < paras.length - 1) {
         document.execCommand('insertParagraph', false);
         document.execCommand('insertParagraph', false);
       }
       await sleep(80);
     }
     await sleep(1500); // Send button enablement lags input
     return { ready: true, preview: editor.innerText };
   })(`MESSAGE_TEXT_HERE`)
   ```
5. **Pre-send visual/DOM gate:** confirm the recipient chip AND exact message text before clicking **Send**. Send is the only irreversible step.
6. Click **Send** (Wait 2s for button enablement if typing via keyboard), wait 2s, and verify the sent bubble appears in `.msg-s-event-listitem`:
   ```js
   (() => {
     const all = Array.from(document.querySelectorAll('.msg-s-event-listitem'));
     const lastOut = all.reverse().find(el =>
       el.querySelector('[class*="msg-s-event-listitem__outgoing"]') || el.outerHTML.includes('--outgoing')
     );
     return { text: lastOut?.innerText?.substring(0, 150) || null };
   })()
   ```

## 5. Logging, pacing, and hard stops

- **Write-ahead log:** append intent (`in_progress`) and terminal status (`sent_verified`, `existing_thread`, `crm_existing_contact`, `non_fit`, `identity_unverified`, `suppressed`, `failed`) to `work/<campaign-name>/ledger.jsonl` with `{ts, name, company, profileUrl, focus, message, status, reason}`.
- **Pacing:** wait **30–90 seconds** (randomized) between sends.
- **Hard stops:** halt the run immediately if a modal matches `/weekly invitation limit|message limit|verify|security challenge/i`, or if 3 consecutive sends fail DOM verification.
