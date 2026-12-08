#!/usr/bin/env python3
"""Example --notify-cmd handler for thread-watcher (--agent custom).

Reads {"label": "...", "messages": [...]} from stdin and forwards it to a webhook
URL set in THREAD_WATCHER_WEBHOOK_URL (or prints a summary if unset).
Copy and adapt this script to wake Codex, Claude Code, Slack, ntfy, or any endpoint.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    event = json.loads(raw)
    label = event.get("label", "Web chat")
    messages = event.get("messages") or []
    if not messages:
        return 0

    webhook_url = os.environ.get("THREAD_WATCHER_WEBHOOK_URL", "").strip()
    if not webhook_url:
        print(f"[thread-watcher] {label}: {len(messages)} new message(s)")
        for m in messages:
            print(f"  - {m.get('author')}: {m.get('body')}")
        return 0

    headers = {"Content-Type": "application/json"}
    bearer = os.environ.get("THREAD_WATCHER_WEBHOOK_TOKEN", "").strip()
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"

    req = urllib.request.Request(
        webhook_url,
        data=json.dumps(event).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
