#!/usr/bin/env python3
"""Deliver a wake message to an existing Antigravity conversation via a local thread-bridge sidecar.

Configure via environment variables or CLI flags:
  - AGY_BRIDGE_URL (default: http://127.0.0.1:9229)
  - AGY_BRIDGE_TOKEN_FILE (default: ~/.gemini/antigravity/sidecar_data/thread-bridge/data/token)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

DEFAULT_BRIDGE_URL = os.environ.get("AGY_BRIDGE_URL", "http://127.0.0.1:9229")
DEFAULT_TOKEN_FILE = Path(
    os.environ.get(
        "AGY_BRIDGE_TOKEN_FILE",
        str(Path.home() / ".gemini/antigravity/sidecar_data/thread-bridge/data/token"),
    )
)
UUID_RE = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)


def main() -> int:
    p = argparse.ArgumentParser(description="Send a message to an Antigravity thread via thread-bridge.")
    p.add_argument("conversation_id", help="Exact target Antigravity conversation UUID")
    p.add_argument("--title", default="Thread Watcher update", help="Notification title (ignored with --as-user)")
    p.add_argument("--message", help="Notification message text (or pass - to read stdin)")
    p.add_argument("--message-file", help="Path to file containing message text (or - for stdin)")
    p.add_argument("--as-user", action="store_true", help="Send as user message instead of agent message")
    p.add_argument("--bridge-url", default=DEFAULT_BRIDGE_URL, help="Local thread-bridge base URL")
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE, help="Path to bearer token file")
    args = p.parse_args()

    if not UUID_RE.match(args.conversation_id):
        p.error("conversation_id must be a valid UUID")

    if args.message_file:
        content = sys.stdin.read() if args.message_file == "-" else Path(args.message_file).read_text(encoding="utf-8")
    elif args.message == "-":
        content = sys.stdin.read()
    elif args.message:
        content = args.message
    elif not sys.stdin.isatty():
        content = sys.stdin.read()
    else:
        p.error("Provide --message, --message-file, or stdin")

    content = content.strip()
    if not content:
        p.error("Message content is empty")

    if not args.token_file.exists():
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"thread-bridge token missing at {args.token_file}; set --token-file or AGY_BRIDGE_TOKEN_FILE",
                }
            )
        )
        return 1

    tok = args.token_file.read_text(encoding="utf-8").strip()
    body = {
        "conversationId": args.conversation_id,
        "title": args.title,
        "content": content,
        "asUser": args.as_user,
    }
    req = urllib.request.Request(
        f"{args.bridge_url.rstrip('/')}/send-message",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
        method="POST",
    )
    sent_at = datetime.now(timezone.utc).isoformat()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read().decode("utf-8"))
        out = {
            "ok": bool(resp.get("ok")),
            "accepted": bool(resp.get("ok")),
            "channel": "antigravity-thread-bridge",
            "targetThreadId": args.conversation_id,
            "sentAt": sent_at,
            "exitCode": resp.get("exitCode", 0),
            "stdout": resp.get("stdout", ""),
            "stderr": resp.get("stderr", ""),
        }
        print(json.dumps(out, indent=2))
        return 0 if out["ok"] else 1
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        print(
            json.dumps(
                {
                    "ok": False,
                    "channel": "antigravity-thread-bridge",
                    "targetThreadId": args.conversation_id,
                    "httpStatus": e.code,
                    "error": raw[:500],
                }
            )
        )
        return 1
    except Exception as e:
        print(
            json.dumps(
                {
                    "ok": False,
                    "channel": "antigravity-thread-bridge",
                    "targetThreadId": args.conversation_id,
                    "error": str(e),
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
