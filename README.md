# skills

Reusable AI agent skills I use to run work and life on autopilot.

I'm **Lalit Kundu** — co-founder of [Pelica Health](https://www.pelica.com) (YC-backed) and formerly a Staff Software Engineer at Google / YouTube for 8 years. I build personal agent workflows and tools like [Landline](https://github.com/darkshadoww/landline) to automate recurring work, outreach, research, and day-to-day operations. Over time, this repository will collect the skills that hold up in daily use across Claude Code, Codex, and Antigravity.

[LinkedIn](https://www.linkedin.com/in/lalitkundu/) · [X (@lalitkundu_lk)](https://x.com/lalitkundu_lk) · [GitHub](https://github.com/darkshadoww)

---

## Skills Directory

| Skill | What it does | Path |
| --- | --- | --- |
| [`workflow-execution`](./skills/workflow-execution/SKILL.md) | Run long, multi-step, recurring, or browser-driven tasks without losing progress across compactions, crashes, or handoffs (`AGENTS.md` + bounded `STATE.md` + write-ahead `ledger.jsonl`). | [`skills/workflow-execution`](./skills/workflow-execution/) |
| [`thread-watcher`](./skills/thread-watcher/SKILL.md) | Watch any live webpage chat thread (Teams, Slack, Discord, Intercom, LinkedIn, etc.) in near-realtime via a background Chrome tab, in-page `MutationObserver`, and local Python daemon with zero tab disruption. | [`skills/thread-watcher`](./skills/thread-watcher/) |

---

## Install

### With the Skills CLI

Install all skills from this repository:

```bash
npx skills add darkshadoww/skills
```

Or install a single skill:

```bash
npx skills add darkshadoww/skills@workflow-execution
```

### Manual install (symlink)

Clone the repository and link any skill into your agent's skills directory:

```bash
git clone https://github.com/darkshadoww/skills.git ~/skills

# Agent Skills standard (Antigravity, etc.)
ln -s ~/skills/skills/workflow-execution ~/.agents/skills/workflow-execution

# Claude Code
ln -s ~/skills/skills/workflow-execution ~/.claude/skills/workflow-execution

# Codex
ln -s ~/skills/skills/workflow-execution ~/.codex/skills/workflow-execution
```

---

## License

MIT
