#!/usr/bin/env python3
"""Generic realtime webpage chat watcher.

Installs a MutationObserver inside an existing Chrome tab via a Chrome DevTools
MCP HTTP endpoint (default: http://127.0.0.1:9225/mcp), drains newly rendered
chat messages on a short interval, deduplicates against a cursor JSON file, and
wakes an agent thread or runs a custom command when unseen messages arrive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_MCP_URL = os.environ.get("THREAD_WATCHER_MCP_URL", "http://127.0.0.1:9225/mcp")
DEFAULT_AGY_SEND_SCRIPT = os.environ.get(
    "THREAD_WATCHER_AGY_SEND_SCRIPT",
    str(Path(__file__).resolve().parent / "send_agy_message.py"),
)

PRESETS: dict[str, dict[str, str]] = {
    "teams": {
        "urlPattern": r"https://teams\.cloud\.microsoft/",
        "titleSelector": '[data-tid="chat-title"], h2, [role="heading"]',
        "rootSelector": '[data-tid="message-pane-list-viewport"], [role="main"]',
        "itemSelector": '[data-tid="chat-pane-item"]',
        "idAttr": "data-mid",
        "authorSelector": '[data-tid="message-author-name"]',
        "timeSelector": 'time, [data-tid="message-timestamp"]',
        "bodySelector": '[data-tid="message-body"], [data-tid="messageBodyContent"], [id^="content-"]',
        "imageSelector": 'img[alt="image"], img[src^="blob:"]',
    },
    "messenger": {
        "urlPattern": r"https://(?:www\.)?(?:messenger\.com/|facebook\.com/messages/)",
        "titleSelector": '[role="main"] h2, [role="main"] h1',
        "rootSelector": '[role="log"][aria-label^="Messages in conversation"], [role="main"]',
        "itemSelector": 'div[aria-label]:not([role])',
        "idAttr": "aria-label",
        "authorSelector": "h4",
        "timeSelector": "time",
        "bodySelector": "",
        "imageSelector": 'img:not([src*="emoji.php"])',
    },
    "instagram": {
        "urlPattern": r"https://(?:www\.)?instagram\.com/direct/",
        "titleSelector": '[aria-label^="Open the profile page"] h2',
        "rootSelector": '[role="main"]',
        "itemSelector": '[role="group"]:has([aria-roledescription="message"])',
        "idAttr": "data-message-id",
        "authorSelector": 'a[aria-label^="Open the profile page of "]',
        "timeSelector": "time",
        "bodySelector": '[aria-roledescription="message"]',
        "imageSelector": "img, video",
    },
    "generic": {
        "urlPattern": r"https?://",
        "titleSelector": "h1, h2, [role='heading']",
        "rootSelector": "[role='log'], [role='main'], main",
        "itemSelector": "[role='listitem'], [data-message-id], article",
        "idAttr": "data-message-id",
        "authorSelector": "[data-author], .author, strong",
        "timeSelector": "time",
        "bodySelector": "[data-message-body], .message-body, p",
        "imageSelector": "img",
    },
}


def build_install_and_drain_js(
    cfg: dict[str, str],
    title_contains: str,
    namespace: str,
    tab_prefix: str = "🟢 ",
    mark_tab: bool = True,
) -> str:
    cfg_json = json.dumps(cfg)
    title_json = json.dumps(title_contains)
    ns_json = json.dumps(namespace)
    prefix_json = json.dumps(tab_prefix)
    mark_json = "true" if mark_tab else "false"
    return f"""() => {{
  const cfg = {cfg_json};
  const titleContains = {title_json};
  const ns = {ns_json};
  const tabPrefix = {prefix_json};
  const shouldMarkTab = {mark_json};
  const titleEl = cfg.titleSelector ? document.querySelector(cfg.titleSelector) : null;
  const title = (titleEl?.innerText || document.title || '').trim();
  if (titleContains && !title.includes(titleContains)) {{
    return {{ wrongChat: true, title, queued: [] }};
  }}
  const applyTabMark = () => {{
    if (!shouldMarkTab) return;
    if (tabPrefix && !document.title.startsWith(tabPrefix)) {{
      document.title = tabPrefix + document.title;
    }}
    const badgeHref = 'data:image/svg+xml,' + encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' +
      '<circle cx="32" cy="32" r="30" fill="#10b981" stroke="#064e3b" stroke-width="4"/>' +
      '<circle cx="32" cy="32" r="12" fill="#ffffff"/>' +
      '</svg>'
    );
    let icon = document.querySelector('link[data-tw-favicon="1"]');
    if (!icon) {{
      document.querySelectorAll('link[rel*="icon"]').forEach((el) => el.remove());
      icon = document.createElement('link');
      icon.rel = 'icon';
      icon.type = 'image/svg+xml';
      icon.setAttribute('data-tw-favicon', '1');
      document.head.appendChild(icon);
    }}
    if (icon.href !== badgeHref) icon.href = badgeHref;
  }};
  window.__tw = window.__tw || {{}};
  if (!window.__tw[ns]) {{
    const state = {{ queue: [], seenDomIds: new Set(), observer: null, titleObserver: null }};
    const scan = () => {{
      const curTitleEl = cfg.titleSelector ? document.querySelector(cfg.titleSelector) : null;
      const curTitle = (curTitleEl?.innerText || document.title || '').trim();
      if (titleContains && !curTitle.includes(titleContains)) return;
      let lastAuthor = null;
      for (const el of document.querySelectorAll(cfg.itemSelector)) {{
        const idAttr = cfg.idAttr || 'data-mid';
        const id = el.getAttribute(idAttr) || el.id || el.querySelector('[' + idAttr + ']')?.getAttribute(idAttr) || null;
        const explicitAuthor = cfg.authorSelector ? ((el.querySelector(cfg.authorSelector)?.innerText?.trim() || el.querySelector(cfg.authorSelector)?.getAttribute('aria-label')?.replace(/^Open the profile page of\\s*/i, '').trim()) || null) : null;
        const timeEl = cfg.timeSelector ? el.querySelector(cfg.timeSelector) : null;
        const time = timeEl?.getAttribute('datetime') || timeEl?.innerText?.trim() || null;
        const bodyEl = cfg.bodySelector ? el.querySelector(cfg.bodySelector) : null;
        const body = ((bodyEl ? bodyEl.innerText : el.innerText) || el.getAttribute('aria-label') || '').trim();
        const isSystem = !explicitAuthor && !timeEl && !bodyEl && !id;
        if (explicitAuthor) lastAuthor = explicitAuthor;
        else if (isSystem) lastAuthor = null;
        const author = explicitAuthor || (!isSystem ? lastAuthor : null);
        const key = id || (body ? ((author || '') + '|' + (time || '') + '|' + body.slice(0, 120)) : null);
        if (key && !state.seenDomIds.has(key)) {{
          state.seenDomIds.add(key);
          const hasImage = cfg.imageSelector ? !!el.querySelector(cfg.imageSelector) : false;
          state.queue.push({{ id: id || key, author, time, body, hasImage }});
        }}
      }}
    }};
    const root = (cfg.rootSelector ? document.querySelector(cfg.rootSelector) : null) || document.body;
    state.observer = new MutationObserver(() => scan());
    state.observer.observe(root, {{ childList: true, subtree: true }});
    if (shouldMarkTab && document.head) {{
      state.titleObserver = new MutationObserver(() => applyTabMark());
      state.titleObserver.observe(document.head, {{ childList: true, subtree: true, characterData: true }});
    }}
    window.__tw[ns] = state;
    scan();
  }}
  applyTabMark();
  const queued = window.__tw[ns].queue.splice(0);
  return {{ wrongChat: false, title, installed: true, marked: shouldMarkTab, queued }};
}}"""


def mcp_call(mcp_url: str, req_id: int, method: str, params: dict) -> dict:
    payload = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(
        mcp_url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    for line in raw.splitlines():
        if line.startswith("data:"):
            raw = line[5:].strip()
            break
    return json.loads(raw)


def find_page_id(mcp_url: str, req_id: int, url_pattern: str, title_contains: str) -> int | None:
    res = mcp_call(mcp_url, req_id, "tools/call", {"name": "list_pages", "arguments": {}})
    text = "".join(
        item.get("text", "")
        for item in res.get("result", {}).get("content", [])
        if item.get("type") == "text"
    )
    regex = re.compile(url_pattern)
    fallback_id: int | None = None
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+):\s+(.*)\((https?://[^)]+)\)", line)
        if not m:
            continue
        pid, page_title, url = int(m.group(1)), m.group(2), m.group(3)
        if not regex.search(url):
            continue
        if title_contains and title_contains.lower() in page_title.lower():
            return pid
        if fallback_id is None:
            fallback_id = pid
    return fallback_id


def load_seen_ids(cursor_path: Path | None) -> set[str]:
    if not cursor_path or not cursor_path.exists():
        return set()
    try:
        data = json.loads(cursor_path.read_text(encoding="utf-8"))
        return set(data.get("seenIds", [])) | set(data.get("seenFallbacks", []))
    except Exception:
        return set()


def format_notification_text(
    msgs: list[dict],
    label: str,
    forward_to: str | None,
    cursor_path: Path | None,
    is_digest: bool = False,
) -> str:
    prefix = f"[DIGEST] {len(msgs)} {label} message(s) batched:" if is_digest else f"[REALTIME] New {label} message(s) detected by live DOM watcher:"
    lines = [prefix]
    for m in msgs:
        img_note = " [has inline image]" if m.get("hasImage") else ""
        lines.append(f"- id={m.get('id')} | sender={m.get('author')} | time={m.get('time')}{img_note}\n  {m.get('body')}")
    tail_parts = ["Inspect the tab for full context/attachments"]
    if forward_to:
        tail_parts.append(f"forward to {forward_to}")
    if cursor_path:
        tail_parts.append(f"update {cursor_path.name}")
    lines.append("\n" + ", ".join(tail_parts) + ".")
    return "\n".join(lines)


def should_flush_digest(
    pending: list[dict],
    now: float,
    last_activity_at: float | None,
    first_buffered_at: float | None,
    debounce_seconds: int,
    max_wait_seconds: int,
) -> bool:
    """Return True when a buffered digest batch should be dispatched."""
    if not pending or last_activity_at is None or first_buffered_at is None:
        return False
    if now - last_activity_at >= debounce_seconds:
        return True
    if max_wait_seconds > 0 and now - first_buffered_at >= max_wait_seconds:
        return True
    return False


def dispatch_notification(args: argparse.Namespace, msgs: list[dict], is_digest: bool = False) -> None:
    if args.dry_run:
        print(json.dumps({"dryRun": True, "digest": is_digest, "count": len(msgs), "messages": msgs}, indent=2), flush=True)
        return
    if args.agent == "agy":
        if not args.thread_id:
            raise ValueError("--thread-id is required when --agent agy")
        if not args.agy_send_script:
            raise ValueError("--agy-send-script (or THREAD_WATCHER_AGY_SEND_SCRIPT) is required when --agent agy")
        text = format_notification_text(msgs, args.label, args.forward_to, args.cursor_file, is_digest=is_digest)
        subprocess.run(
            [
                sys.executable,
                str(args.agy_send_script),
                args.thread_id,
                "--title",
                args.notify_title or f"{args.label} realtime message",
                "--message",
                text,
            ],
            check=False,
        )
    elif args.notify_cmd:
        payload = json.dumps({"label": args.label, "messages": msgs}).encode("utf-8")
        subprocess.run(args.notify_cmd, input=payload, shell=True, check=False)
    else:
        print(json.dumps({"label": args.label, "messages": msgs}), flush=True)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Realtime webpage chat watcher via Chrome DevTools MCP.")
    p.add_argument("--preset", choices=sorted(PRESETS.keys()), default="generic")
    p.add_argument("--selectors-file", type=Path, help="JSON file overriding selector config.")
    p.add_argument("--url-pattern", help="Regex matching target tab URL.")
    p.add_argument("--title-contains", default="", help="Substring required in active chat title.")
    p.add_argument("--label", default="Web chat", help="Human-readable label for notifications.")
    p.add_argument("--namespace", help="Unique JS namespace on window.__tw (defaults to hash of label+title).")
    p.add_argument("--cursor-file", type=Path, help="Path to cursor JSON containing seenIds.")
    p.add_argument("--mcp-url", default=DEFAULT_MCP_URL, help="Chrome DevTools MCP HTTP endpoint.")
    p.add_argument("--poll-seconds", type=int, default=10)
    p.add_argument("--debounce-seconds", type=int, default=0, help="Buffer unseen messages until quiet for N seconds before sending a digest (0 = immediate).")
    p.add_argument("--max-wait-seconds", type=int, default=0, help="Maximum seconds to buffer after the first unseen message before flushing digest (0 = uncapped).")
    p.add_argument("--ignore-id-regex", help="Regex matched against message id/author to skip (e.g. ', You:' for self-sent bubbles).")
    p.add_argument("--agent", choices=["custom", "agy"], default="custom")
    p.add_argument("--thread-id", help="Target agent thread ID (required for --agent agy).")
    p.add_argument("--forward-to", help="Optional owning thread ID to mention in wake message.")
    p.add_argument("--notify-title", help="Notification title for --agent agy.")
    p.add_argument(
        "--agy-send-script",
        type=Path,
        default=Path(DEFAULT_AGY_SEND_SCRIPT) if DEFAULT_AGY_SEND_SCRIPT else None,
        help="Path to script that posts wake messages to an Antigravity thread.",
    )
    p.add_argument("--notify-cmd", help="Shell command to invoke on new messages (receives JSON on stdin).")
    p.add_argument("--tab-prefix", default="🟢 ", help="Prefix prepended to document.title so the tab is visibly marked.")
    p.add_argument("--no-mark-tab", action="store_true", help="Disable favicon and title marking on the watched tab.")
    p.add_argument("--once", action="store_true", help="Run a single poll/install cycle and exit.")
    p.add_argument("--dry-run", action="store_true", help="Print detected messages instead of waking agent.")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    cfg = dict(PRESETS[args.preset])
    if args.selectors_file:
        cfg.update(json.loads(args.selectors_file.read_text(encoding="utf-8")))
    if args.url_pattern:
        cfg["urlPattern"] = args.url_pattern

    ns = args.namespace or hashlib.sha1(f"{args.label}|{args.title_contains}".encode()).hexdigest()[:10]
    js = build_install_and_drain_js(
        cfg,
        args.title_contains,
        ns,
        tab_prefix=args.tab_prefix,
        mark_tab=not args.no_mark_tab,
    )

    notified_ids: set[str] = set()
    pending: list[dict] = []
    first_buffered_at: float | None = None
    last_activity_at: float | None = None
    ignore_re = re.compile(args.ignore_id_regex) if args.ignore_id_regex else None
    req_id = 1
    if not args.once:
        print(
            f"Starting thread-watcher ({args.label}, poll={args.poll_seconds}s, debounce={args.debounce_seconds}s, max_wait={args.max_wait_seconds}s, ns={ns})...",
            flush=True,
        )

    while True:
        now = time.monotonic()
        try:
            page_id = find_page_id(args.mcp_url, req_id, cfg["urlPattern"], args.title_contains)
            req_id += 1
            if page_id is not None:
                res = mcp_call(
                    args.mcp_url,
                    req_id,
                    "tools/call",
                    {
                        "name": "evaluate_script",
                        "arguments": {
                            "pageId": page_id,
                            "function": js,
                            "waitForStableDom": False,
                        },
                    },
                )
                req_id += 1
                text = "".join(
                    item.get("text", "")
                    for item in res.get("result", {}).get("content", [])
                    if item.get("type") == "text"
                )
                m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.S)
                if m:
                    payload = json.loads(m.group(1))
                    if args.once:
                        print(json.dumps({"pageId": page_id, **payload}, indent=2), flush=True)
                    queued = payload.get("queued") or []
                    if queued:
                        seen = load_seen_ids(args.cursor_file)
                        fresh: list[dict] = []
                        for q in queued:
                            qid = q.get("id")
                            if not qid or qid in seen or qid in notified_ids:
                                continue
                            notified_ids.add(qid)
                            if ignore_re and (ignore_re.search(str(qid)) or ignore_re.search(str(q.get("author") or ""))):
                                continue
                            fresh.append(q)
                        if fresh:
                            if args.debounce_seconds <= 0 or args.once:
                                dispatch_notification(args, fresh, is_digest=False)
                            else:
                                pending.extend(fresh)
                                if first_buffered_at is None:
                                    first_buffered_at = now
                                last_activity_at = now
            elif args.once:
                print(json.dumps({"pageId": None, "error": "No matching tab found"}), flush=True)
        except Exception as e:
            print(f"Watcher error: {e}", file=sys.stderr, flush=True)
            if args.once:
                return 1
        if should_flush_digest(
            pending,
            time.monotonic(),
            last_activity_at,
            first_buffered_at,
            args.debounce_seconds,
            args.max_wait_seconds,
        ):
            try:
                dispatch_notification(args, pending, is_digest=True)
                pending = []
                first_buffered_at = None
                last_activity_at = None
            except Exception as e:
                print(f"Digest dispatch error: {e}", file=sys.stderr, flush=True)
        if args.once:
            return 0
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
