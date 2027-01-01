# skills

Reusable AI agent skills I use to run work and life on autopilot.

I'm **Lalit Kundu** — co-founder of [Pelica Health](https://www.pelica.com) (YC-backed) and formerly a Staff Software Engineer at Google / YouTube for 8 years. I build personal agent workflows and tools like [Landline](https://github.com/darkshadoww/landline) to automate recurring work, outreach, research, and day-to-day operations. Over time, this repository will collect the skills that hold up in daily use across Antigravity, Codex, and Claude Code.

[LinkedIn](https://www.linkedin.com/in/lalitkundu/) · [X (@lalitkundu_lk)](https://x.com/lalitkundu_lk) · [GitHub](https://github.com/darkshadoww) · [Landline](https://github.com/darkshadoww/landline)

---

## Skills Directory

| Skill | What it does | Path |
| --- | --- | --- |
| [`vault-secure`](./skills/vault-secure/SKILL.md) | Zero-leak browser logins, 2FA/TOTP/SMS codes, and card checkouts via 1Password Service Accounts + live Chrome DevTools MCP (secrets stay in Python `Secret` objects and auto-redact from snapshots and logs). | [`skills/vault-secure`](./skills/vault-secure/) |
| [`browser-gate`](./skills/browser-gate/SKILL.md) | Hand off human-only CAPTCHAs, Cloudflare challenges, PIN/2FA prompts, or Passkey sheets from a local Chrome tab to your paired [Landline](https://github.com/darkshadoww/landline) iOS app, then auto-wake your agent thread once solved. | [`skills/browser-gate`](./skills/browser-gate/) |
| [`landline-inbox`](./skills/landline-inbox/SKILL.md) | Connect any AI agent to [Landline](https://github.com/darkshadoww/landline) for real-time iMessage, SMS, WhatsApp, email, call, and iPhone Voice wakes, cross-thread routing, and mobile alerts. | [`skills/landline-inbox`](./skills/landline-inbox/) |
| [`thread-watcher`](./skills/thread-watcher/SKILL.md) | Watch any live webpage chat thread (Teams, Slack, Discord, Intercom, LinkedIn, etc.) in near-realtime via a background Chrome tab, in-page `MutationObserver`, and local Python daemon with zero tab disruption. | [`skills/thread-watcher`](./skills/thread-watcher/) |
| [`workflow-execution`](./skills/workflow-execution/SKILL.md) | Run long, multi-step, recurring, or browser-driven tasks without losing progress across compactions, crashes, or handoffs (`AGENTS.md` + bounded `STATE.md` + write-ahead `ledger.jsonl`). | [`skills/workflow-execution`](./skills/workflow-execution/) |
| [`linkedin-outbound`](./skills/linkedin-outbound/SKILL.md) | Qualify profiles, deduplicate by organization, send LinkedIn connection requests (with or without notes) on your real Chrome profile and Sales Navigator, handle UI edge cases/throttles, and write resumable run logs. | [`skills/linkedin-outbound`](./skills/linkedin-outbound/) |
| [`linkedin-new-connections`](./skills/linkedin-new-connections/SKILL.md) | Scrape newly accepted LinkedIn connections, verify current role/employer, deduplicate against local logs and the live thread, and send personalized networking or coffee-chat messages via isolated compose URLs. | [`skills/linkedin-new-connections`](./skills/linkedin-new-connections/) |
| [`linkedin-follow-up`](./skills/linkedin-follow-up/SKILL.md) | Reply-aware LinkedIn `/messaging/` follow-ups without extensions: scrapes the virtualized inbox, stops if they replied, verifies touch counts in-thread, and sends spaced bumps on a T+N cadence. | [`skills/linkedin-follow-up`](./skills/linkedin-follow-up/) |

---

## Install

### With the Skills CLI

Install all skills from this repository:

```bash
npx skills add darkshadoww/skills
```

Or install a single skill:

```bash
npx skills add darkshadoww/skills@vault-secure
```

### Manual install (symlink)

Clone the repository and link any skill into your agent's skills directory:

```bash
git clone https://github.com/darkshadoww/skills.git ~/skills

# Agent Skills standard (Antigravity, etc.)
ln -s ~/skills/skills/vault-secure ~/.agents/skills/vault-secure

# Claude Code
ln -s ~/skills/skills/vault-secure ~/.claude/skills/vault-secure

# Codex
ln -s ~/skills/skills/vault-secure ~/.codex/skills/vault-secure
```

---

## License

MIT
