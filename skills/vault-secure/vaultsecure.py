"""vaultsecure — Python helper for zero-leak browser logins, 2FA, and card checkouts.

Loads secrets from 1Password (`op` CLI via OP_SERVICE_ACCOUNT_TOKEN, configurable macOS Keychain,
or an existing `op` session, with an optional local Password API fallback) into Python variables
and fills them straight into your live Chrome browser through Chrome DevTools MCP
(e.g. a local mux at http://127.0.0.1:9225/mcp) or direct CDP.

Secrets are wrapped in `Secret` objects: they print as `***` everywhere (print, f-strings, repr,
logs, JSON). Call `.reveal()` ONLY inside a fill call.

    from vaultsecure import *
    page = connect(tab="accounts.google.com")                  # live Chrome via MCP mux
    login = find_login(page.url, username="you@example.com")  # metadata only
    user, pw = credentials(login["id"])
    assert same_site(page.url, login["urls"][0])
    page.fill("Email or phone", user); page.click("Next")
    page.fill("Enter your password", pw); page.click("Next")
    print(page.inner_text("body", limit=500))                 # automatically redacted
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

VAULT = os.environ.get("VAULTSECURE_VAULT", "Automation")
OP = os.environ.get("VAULTSECURE_OP_BIN") or shutil.which("op") or "/opt/homebrew/bin/op"
PW_API_URL = os.environ.get("VAULTSECURE_PW_API_URL", "").rstrip("/")
MCP_URL = os.environ.get("VAULTSECURE_MCP_URL", "http://127.0.0.1:9225/mcp")
LANDLINE_URL = os.environ.get("VAULTSECURE_LANDLINE_URL", "http://127.0.0.1:47600").rstrip("/")
LANDLINE_TOKEN = (
    os.environ.get("VAULTSECURE_LANDLINE_TOKEN")
    or os.environ.get("LANDLINE_TOKEN")
    or ""
).strip()
SMS_CMD = os.environ.get("VAULTSECURE_SMS_CMD", "").strip()
IDENTITY_ID = os.environ.get("VAULTSECURE_IDENTITY_ID", "").strip()
STATE = Path(os.environ.get("VAULTSECURE_STATE_DIR", str(Path.home() / ".local/state/vault-secure")))

_REVEALED: set[str] = set()
_KEYCHAIN_CACHE: dict[tuple[str, str], str] = {}
_KEYCHAIN_LOCK = threading.RLock()

__all__ = [
    "Secret",
    "op",
    "find_login",
    "credentials",
    "totp",
    "card",
    "address",
    "sms_code",
    "connect",
    "MuxClient",
    "MuxPage",
    "MCP_URL",
    "VAULT",
    "redact",
    "same_site",
    "fill_secret",
]


class Secret:
    """A value that never prints. Use .reveal() only as an argument to a fill/type call."""

    __slots__ = ("_v", "label")

    def __init__(self, value: str, label: str = "secret"):
        self._v, self.label = value, label
        if value:
            _REVEALED.add(value)

    def reveal(self) -> str:
        return self._v

    def last4(self) -> str:
        return self._v[-4:]

    def __str__(self) -> str:
        return "***"

    __repr__ = __format__ = lambda self, *a: f"<{self.label}:***>"

    def __bool__(self) -> bool:
        return bool(self._v)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._v == self._v

    def __hash__(self) -> int:
        return hash(self._v)


def redact(text: object) -> str:
    """Remove every secret this process has loaded from `text` before you print or return it."""
    s = str(text)
    for v in sorted(_REVEALED, key=len, reverse=True):
        if len(v) >= 3:
            s = s.replace(v, "***")
    return s


# ---------------------------------------------------------------------------- Token & optional proxy
def _read_keychain(service: str, account: str) -> str:
    key = (service, account)
    with _KEYCHAIN_LOCK:
        if key not in _KEYCHAIN_CACHE:
            r = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", service, "-a", account, "-w"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode != 0 or not r.stdout.strip():
                raise RuntimeError(
                    f"Could not read Keychain item service={service!r}, account={account!r}."
                )
            _KEYCHAIN_CACHE[key] = r.stdout.strip()
        return _KEYCHAIN_CACHE[key]


def _token() -> str | None:
    env_tok = os.environ.get("OP_SERVICE_ACCOUNT_TOKEN", "").strip()
    if env_tok:
        return env_tok
    tok_file = os.environ.get("VAULTSECURE_TOKEN_FILE", "").strip()
    if tok_file:
        return Path(tok_file).expanduser().read_text().strip()
    kc_service = os.environ.get("VAULTSECURE_KEYCHAIN_SERVICE", "").strip()
    if kc_service:
        kc_account = os.environ.get("VAULTSECURE_KEYCHAIN_ACCOUNT", "automation-service-account").strip()
        return _read_keychain(kc_service, kc_account)
    return None


def _api_bearer() -> str:
    tok = os.environ.get("VAULTSECURE_PW_API_TOKEN", "").strip()
    if tok:
        return tok
    kc_service = os.environ.get("VAULTSECURE_KEYCHAIN_SERVICE", "").strip()
    if kc_service:
        kc_account = os.environ.get("VAULTSECURE_PW_API_KEYCHAIN_ACCOUNT", "api-bearer").strip()
        return _read_keychain(kc_service, kc_account)
    return ""


def _pw_api(
    path: str,
    params: dict | None = None,
    method: str = "GET",
    payload: dict | None = None,
    idempotency_key: str | None = None,
    timeout: int = 30,
):
    """Call an optional local Password API proxy (`VAULTSECURE_PW_API_URL`). Never print raw responses."""
    if not PW_API_URL:
        raise RuntimeError("VAULTSECURE_PW_API_URL is not configured.")
    url = f"{PW_API_URL}{path}"
    if params:
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        if q:
            url = f"{url}?{q}"
    headers = {"Accept": "application/json"}
    bearer = _api_bearer()
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Password API {path} HTTP {e.code}") from None
    except Exception:
        raise RuntimeError("Password API request failed.") from None


def op(*args, stdin: str | None = None, json_out: bool = True, timeout: int = 30):
    """Run the 1Password CLI (`op`) with isolated state. Never print its raw output."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("OP_")}
    tok = _token()
    if tok:
        home = STATE / "op-home"
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if home.is_symlink() or home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
            raise RuntimeError("The 1Password CLI needs a private 0700 home directory.")
        env.update(
            HOME=str(home),
            OP_CACHE="false",
            OP_SERVICE_ACCOUNT_TOKEN=tok,
            OP_BIOMETRIC_UNLOCK_ENABLED="false",
        )
    a = list(args)
    has_fmt = any(x == "--format" or str(x).startswith("--format=") for x in a)
    if json_out and not has_fmt:
        a += ["--format", "json"]
    run_kwargs = dict(capture_output=True, text=True, timeout=timeout, env=env)
    if stdin is None:
        run_kwargs["stdin"] = subprocess.DEVNULL
    else:
        run_kwargs["input"] = stdin
    try:
        r = subprocess.run([OP, *a], **run_kwargs)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"op: timed out after {timeout}s") from None
    except OSError:
        raise RuntimeError("Cannot start the 1Password CLI (`op`).") from None
    if r.returncode:
        raise RuntimeError(f"1Password CLI failed (exit {r.returncode}).")
    return json.loads(r.stdout) if json_out and r.stdout.strip() else r.stdout


def _get(item_id: str):
    return op("item", "get", item_id, "--vault", VAULT, "--reveal")


def _field(item: dict, *names: str, section: str | None = None) -> str | None:
    want = {n.lower() for n in names}
    for f in item.get("fields", []):
        if section and (f.get("section") or {}).get("label", "").lower() != section.lower():
            continue
        keys = {
            str(f.get("id", "")).lower(),
            str(f.get("label", "")).lower(),
            str(f.get("purpose", "")).lower(),
        }
        if keys & want and f.get("value") not in (None, ""):
            return str(f["value"])
    return None


def _host(url: str) -> str:
    m = re.match(r"^[a-z]+://([^/:]+)", url.strip().lower()) or re.match(r"^([^/:]+)", url.strip().lower())
    return m.group(1).rstrip(".") if m else ""


def _site(host: str) -> str:
    parts = host.split(".")
    two_level = {"co.uk", "com.au", "co.in", "co.jp", "com.br", "co.nz"}
    if len(parts) >= 3 and ".".join(parts[-2:]) in two_level:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def same_site(page_url: str, item_url: str) -> bool:
    """True when both URLs share the same registrable domain. Check this before filling credentials."""
    a, b = _host(page_url), _host(item_url if "://" in item_url else "https://" + item_url)
    if not a or not b:
        return False
    if a in ("localhost", "127.0.0.1") or b in ("localhost", "127.0.0.1"):
        return a == b
    return a == b or _site(a) == _site(b)


def find_login(url_or_site: str, username: str | None = None) -> dict:
    """Pick ONE login item for a site. Returns metadata only: id, title, username, urls, updated_at.
    Raises with candidates when ambiguous (pass username=)."""
    target = url_or_site if "://" in url_or_site else "https://" + url_or_site
    meta: list[dict] = []
    try:
        items = op("item", "list", "--vault", VAULT, "--categories", "Login")
        c = [i for i in items if any(same_site(target, u.get("href", "")) for u in i.get("urls", []))]
        if username:
            c = [i for i in c if (i.get("additional_information") or "").lower() == username.lower()] or c
        c.sort(key=lambda i: i.get("updated_at", ""), reverse=True)
        meta = [
            {
                "id": i["id"],
                "title": i["title"],
                "username": i.get("additional_information"),
                "urls": [u.get("href") for u in i.get("urls", [])],
                "updated_at": i.get("updated_at"),
            }
            for i in c
        ]
    except Exception:
        if not PW_API_URL:
            raise
        host = _host(target)
        res = _pw_api("/get", {"domain": host, "type": "login", "fuzzy": "false", "limit": 100})
        c = [i for i in res.get("results", []) if any(same_site(target, u) for u in i.get("urls", []))]
        if username:
            c = [i for i in c if (i.get("username") or "").lower() == username.lower()] or c
        c.sort(key=lambda i: i.get("updated_at", ""), reverse=True)
        meta = [
            {
                "id": i["id"],
                "title": i.get("title"),
                "username": i.get("username"),
                "urls": list(i.get("urls") or []),
                "updated_at": i.get("updated_at"),
            }
            for i in c
        ]
    if not meta:
        raise LookupError(f"No 1Password login for {url_or_site}")
    if len({(m["username"] or "").lower() for m in meta}) > 1:
        raise LookupError(f"Several accounts for {url_or_site}; pass username=. Candidates: {json.dumps(meta)}")
    return meta[0]


def credentials(item_id: str) -> tuple[str, Secret]:
    """Return `(username, Secret(password))` for a login item."""
    try:
        it = _get(item_id)
        return _field(it, "username") or "", Secret(_field(it, "password") or "", "password")
    except Exception:
        if not PW_API_URL:
            raise
        res = _pw_api("/get", {"type": "login", "id": item_id})
        hits = res.get("results", [])
        if not hits:
            raise LookupError(f"No 1Password login item {item_id}") from None
        it = hits[0]
        return str(it.get("username") or _field(it, "username") or ""), Secret(
            str(it.get("password") or _field(it, "password") or ""), "password"
        )


def _compute_totp(otpauth_or_secret: str, now: float | None = None) -> str:
    raw = otpauth_or_secret.strip()
    digits, period, algo = 6, 30, "sha1"
    if raw.lower().startswith("otpauth://"):
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        secret = (qs.get("secret") or [""])[0]
        digits = int((qs.get("digits") or [6])[0])
        period = int((qs.get("period") or [30])[0])
        algo = ((qs.get("algorithm") or ["sha1"])[0]).lower()
    else:
        secret = raw
    secret = re.sub(r"\s+", "", secret).upper()
    pad = "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(secret + pad)
    counter = int((now if now is not None else time.time()) // period)
    digest_fn = {"sha1": hashlib.sha1, "sha256": hashlib.sha256, "sha512": hashlib.sha512}[algo]
    mac = hmac.new(key, struct.pack(">Q", counter), digest_fn).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code).zfill(digits)


def totp(item_id: str) -> Secret:
    """Return a live TOTP code (`Secret`) for a login item."""
    try:
        return Secret(op("item", "get", item_id, "--vault", VAULT, "--otp", json_out=False).strip(), "totp")
    except Exception:
        if not PW_API_URL:
            raise
        res = _pw_api("/get", {"type": "login", "id": item_id})
        hits = res.get("results", [])
        if hits:
            for f in hits[0].get("fields", []):
                val = str(f.get("value") or "")
                if str(f.get("type", "")).upper() == "OTP" or val.lower().startswith("otpauth://"):
                    return Secret(_compute_totp(val), "totp")
        raise RuntimeError(f"Could not obtain TOTP for item {item_id}") from None


def _parse_card_item(it: dict, last4: str) -> dict:
    num = re.sub(r"\D", "", str(it.get("number") or _field(it, "ccnum", "number") or ""))
    if not num.endswith(last4):
        raise LookupError(f"Card number does not end with {last4}")
    exp = re.sub(r"\D", "", str(it.get("expiry") or _field(it, "expiry", "expiry date") or ""))
    yyyy, mm = (
        (exp[:4], exp[4:6])
        if exp.startswith("20") and len(exp) == 6
        else (exp[2:6], exp[:2])
        if len(exp) == 6
        else ("", "")
    )
    billing = {}
    for sec in ("Billing address (home)", "Billing address"):
        candidate = {
            k: _field(it, k, section=sec)
            for k in ("street address", "apartment", "city", "state", "zip", "country")
        }
        if candidate.get("street address"):
            billing = candidate
            break
    return {
        "id": it["id"],
        "title": it["title"],
        "number": Secret(num, "card-number"),
        "cvc": Secret(str(it.get("cvv") or _field(it, "cvv", "verification number") or ""), "cvc"),
        "exp_month": mm,
        "exp_year": yyyy,
        "name": str(it.get("cardholder") or _field(it, "cardholder", "cardholder name") or ""),
        "billing": billing or None,
    }


def card(last4: str) -> dict:
    """Return the single credit card whose number ends with `last4`."""
    try:
        cards = op("item", "list", "--vault", VAULT, "--categories", "Credit Card")
        hits = [i for i in cards if (i.get("additional_information") or "").replace(" ", "").endswith(last4)]
        if len(hits) != 1:
            raise LookupError(f"Expected exactly one card ending {last4}, found {[h['title'] for h in hits]}")
        return _parse_card_item(_get(hits[0]["id"]), last4)
    except LookupError:
        raise
    except Exception:
        if not PW_API_URL:
            raise
        res = _pw_api("/get", {"type": "credit_card", "query": last4, "limit": 50})
        hits = [
            it for it in res.get("results", [])
            if re.sub(r"\D", "", str(it.get("number") or "")).endswith(last4)
        ]
        if len(hits) != 1:
            raise LookupError(f"Expected exactly one card ending {last4}, found {[h.get('title') for h in hits]}")
        return _parse_card_item(hits[0], last4)


def address(kind: str = "home") -> dict:
    """Fetch a saved address from an Identity item in 1Password (`kind='home'` or `'work'`)."""
    item_id = IDENTITY_ID
    if not item_id:
        identities = op("item", "list", "--vault", VAULT, "--categories", "Identity")
        if not identities:
            raise LookupError(f"No Identity item found in vault {VAULT!r}; set VAULTSECURE_IDENTITY_ID.")
        item_id = identities[0]["id"]
    it = _get(item_id)
    sec_candidates = {
        "home": ("Home address", "Home", "Address"),
        "work": ("Work address", "Work", "Office address"),
    }[kind]
    for sec in sec_candidates:
        vals = {
            k: _field(it, k, section=sec)
            for k in ("street address", "apartment", "city", "state", "zip", "country")
        }
        if any(vals.values()):
            return vals
    return {
        k: _field(it, k)
        for k in ("street address", "apartment", "city", "state", "zip", "country")
    }


# ---------------------------------------------------------------------------- SMS codes
def _fetch_incoming_messages(after: float) -> list[dict]:
    """Read recent incoming SMS messages via custom command, Landline API, or optional Password API."""
    if SMS_CMD:
        r = subprocess.run(
            shlex.split(SMS_CMD),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if r.returncode == 0 and r.stdout.strip():
            data = json.loads(r.stdout)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "messages" in data:
                return data["messages"]

    if LANDLINE_TOKEN:
        since_iso = datetime.fromtimestamp(max(0.0, after - 30), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        req = urllib.request.Request(
            f"{LANDLINE_URL}/v1/tools/messages_list",
            data=json.dumps({"since": since_iso, "source": "imessage", "limit": 30}).encode(),
            headers={
                "Authorization": f"Bearer {LANDLINE_TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        return [
            {
                "id": m.get("id"),
                "createdAt": m.get("at") or m.get("createdAt"),
                "text": m.get("text") or "",
                "participant": m.get("actor") or m.get("actor_name") or "",
            }
            for m in data.get("messages", [])
            if m.get("direction", "in") != "out"
        ]

    if PW_API_URL:
        elapsed_min = max(1.0, (time.time() - after) / 60.0 + 1.0)
        params = (
            {"minutes": min(10, max(1, int(elapsed_min) + 1)), "limit": 30}
            if elapsed_min <= 9
            else {"hours": round(max(0.25, elapsed_min / 60.0), 3), "limit": 30}
        )
        res = _pw_api("/messages", params)
        return [
            {
                "id": m.get("id") or m.get("row_id"),
                "createdAt": m.get("received_at"),
                "text": m.get("text") or "",
                "participant": m.get("sender") or "",
            }
            for m in res.get("results", [])
        ]

    raise RuntimeError(
        "No SMS source configured. Set VAULTSECURE_LANDLINE_TOKEN (Landline), "
        "VAULTSECURE_SMS_CMD, or VAULTSECURE_PW_API_URL."
    )


def sms_code(
    after: float,
    wait: int = 180,
    sender: str | None = None,
    pattern: str = r"(?:G-)?\b(\d{4,8})\b",
    reuse: bool = False,
) -> Secret:
    """Wait for the newest verification code texted AFTER `after` (epoch seconds)."""
    STATE.mkdir(parents=True, exist_ok=True)
    ledger = STATE / "sms-used.json"
    used = set(json.loads(ledger.read_text())) if ledger.exists() else set()
    deadline = time.time() + wait
    while True:
        try:
            msgs = _fetch_incoming_messages(after)
        except RuntimeError:
            raise
        except Exception:
            msgs = []
        for m in msgs:
            t = m.get("createdAt") or m.get("at")
            ts = datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() if t else 0
            if ts < after - 5:
                continue
            text = str(m.get("text") or "")
            if sender and sender.lower() not in (text + json.dumps(m.get("participant"))).lower():
                continue
            hit = re.search(pattern, text)
            key = f"{m.get('id')}:{hit.group(0) if hit else ''}"
            if hit and (reuse or key not in used):
                used.add(key)
                ledger.write_text(json.dumps(sorted(used)[-200:]))
                return Secret(hit.group(1) if hit.groups() else hit.group(0), "sms-code")
        if time.time() > deadline:
            raise TimeoutError(f"No new SMS code after {time.strftime('%H:%M:%S', time.localtime(after))}")
        time.sleep(5)


# ---------------------------------------------------------------------------- Chrome DevTools MCP mux
_UID_RE = re.compile(r"^\d+_\d+$")
_PAGE_LINE_RE = re.compile(r"^(\d+):\s+(.*?)\s+\(([^)\s]+)\)(?:\s+\[(selected)\])?\s*$")
_SNAP_LINE_RE = re.compile(r"^\s*uid=(\d+_\d+)\s+(\S+)(?:\s+\"((?:\\.|[^\"])*)\")?(.*)$")


class MuxClient:
    """Direct local HTTP JSON-RPC client for a Chrome DevTools MCP server/mux."""

    def __init__(self, url: str = MCP_URL, timeout: int = 60):
        self.url = url
        self.timeout = timeout
        self._rid = 1
        self._session_id: str | None = None
        self._initialized = False

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        rid = self._rid
        self._rid += 1
        body = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                data = json.loads(resp.read().decode())
        except Exception as e:
            raise RuntimeError(f"Chrome mux ({self.url}) request failed: {redact(e)}") from None
        if "error" in data and data["error"]:
            raise RuntimeError(f"Chrome mux error: {redact(data['error'])}")
        return data.get("result") or {}

    def _ensure_init(self):
        if not self._initialized:
            self._rpc(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "vault-secure", "version": "2.0.0"},
                },
            )
            self._initialized = True

    def call(self, tool: str, params: dict | None = None, **arguments) -> str:
        self._ensure_init()
        merged = dict(params) if isinstance(params, dict) else {}
        merged.update(arguments)
        clean_args = {k: v for k, v in merged.items() if v is not None}
        res = self._rpc("tools/call", {"name": tool, "arguments": clean_args})
        parts = [c.get("text", "") for c in res.get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
        text = "\n".join(parts)
        if res.get("isError"):
            raise RuntimeError(f"Chrome mux tool `{tool}` failed: {redact(text)}")
        return text

    def list_pages(self) -> list[dict]:
        raw = self.call("list_pages")
        pages = []
        for line in raw.splitlines():
            m = _PAGE_LINE_RE.match(line.strip())
            if m:
                pages.append(
                    {
                        "pageId": int(m.group(1)),
                        "title": m.group(2),
                        "url": m.group(3),
                        "selected": bool(m.group(4)),
                    }
                )
        return pages

    def open(self, url: str, background: bool = True, timeout: int | None = None) -> "MuxPage":
        before = {p["pageId"] for p in self.list_pages()}
        self.call("new_page", url=url, background=background, timeout=timeout)
        after = self.list_pages()
        new_ids = [p["pageId"] for p in after if p["pageId"] not in before]
        if new_ids:
            return MuxPage(self, max(new_ids))
        matches = [p for p in after if url in p["url"] or _host(url) in p["url"]]
        if matches:
            return MuxPage(self, matches[-1]["pageId"])
        return MuxPage(self, after[-1]["pageId"])

    def page(
        self,
        tab: str | None = None,
        url: str | None = None,
        background: bool = True,
        page_id: int | None = None,
    ) -> "MuxPage":
        pages = self.list_pages()
        if page_id is not None:
            for p in pages:
                if p["pageId"] == page_id:
                    return MuxPage(self, page_id)
            raise LookupError(f"No open Chrome tab with pageId={page_id}")
        if tab:
            needle = tab.lower()
            hits = [p for p in pages if needle in p["url"].lower() or needle in p["title"].lower()]
            if hits:
                return MuxPage(self, hits[-1]["pageId"])
            if url:
                return self.open(url, background=background)
            if pages:
                return MuxPage(self, pages[-1]["pageId"])
        if url:
            return self.open(url, background=background)
        selected = [p for p in pages if p["selected"]]
        if selected:
            return MuxPage(self, selected[-1]["pageId"])
        if pages:
            return MuxPage(self, pages[-1]["pageId"])
        return self.open("about:blank", background=background)


class MuxPage:
    """Page handle backed by Chrome DevTools MCP. All returned text is auto-redacted."""

    def __init__(self, client: MuxClient, page_id: int):
        self.client = client
        self.page_id = page_id

    @property
    def url(self) -> str:
        for p in self.client.list_pages():
            if p["pageId"] == self.page_id:
                return p["url"]
        raise RuntimeError(f"Page {self.page_id} is no longer open")

    def navigate(self, url: str, timeout: int | None = None) -> str:
        return redact(self.client.call("navigate_page", pageId=self.page_id, type="url", url=url, timeout=timeout))

    goto = navigate

    def snapshot(self, verbose: bool = False) -> str:
        return redact(self.client.call("take_snapshot", pageId=self.page_id, verbose=verbose))

    def find_uid(self, label: str, role: str | tuple[str, ...] | None = None, snapshot: str | None = None) -> str:
        """Find an element uid in the page snapshot by label (case-insensitive) and optional role."""
        if _UID_RE.match(label.strip()):
            return label.strip()
        snap = snapshot if snapshot is not None else self.client.call("take_snapshot", pageId=self.page_id)
        needle = label.strip().lower()
        roles = {r.lower() for r in (role if isinstance(role, (list, tuple, set)) else ([role] if role else []))}
        exact, partial = [], []
        for line in snap.splitlines():
            m = _SNAP_LINE_RE.match(line)
            if not m:
                continue
            uid, el_role, name, rest = m.group(1), m.group(2).lower(), (m.group(3) or ""), m.group(4) or ""
            if roles and el_role not in roles:
                continue
            name_l = name.lower()
            if name_l == needle:
                exact.append(uid)
            elif needle in name_l or needle in rest.lower():
                partial.append(uid)
        if exact:
            return exact[0]
        if partial:
            return partial[0]
        if roles:
            return self.find_uid(label, role=None, snapshot=snap)
        raise LookupError(f"Element matching {label!r} (role={role!r}) not found on page {self.page_id}")

    def click(
        self,
        target: str,
        role: str | tuple[str, ...] | None = None,
        dbl_click: bool = False,
        include_snapshot: bool = False,
    ) -> str:
        uid = target if _UID_RE.match(target.strip()) else self.find_uid(target, role=role or ("button", "link"))
        return redact(
            self.client.call(
                "click", pageId=self.page_id, uid=uid, dblClick=dbl_click, includeSnapshot=include_snapshot
            )
        )

    def fill(
        self,
        target: str,
        value: str | Secret,
        slow: bool = False,
        role: str | tuple[str, ...] | None = None,
    ) -> bool:
        """Fill a string or Secret into a field by uid or label. Secrets stay local."""
        uid = (
            target
            if _UID_RE.match(target.strip())
            else self.find_uid(target, role=role or ("textbox", "combobox", "searchbox"))
        )
        raw = value.reveal() if isinstance(value, Secret) else str(value)
        if slow:
            try:
                self.client.call("fill", pageId=self.page_id, uid=uid, value="")
            except Exception:
                pass
            self.client.call("click", pageId=self.page_id, uid=uid)
            for ch in raw:
                self.client.call("type_text", pageId=self.page_id, text=ch)
                time.sleep(0.04)
        else:
            self.client.call("fill", pageId=self.page_id, uid=uid, value=raw)
        return True

    def fill_secret(
        self,
        target: str,
        secret: Secret,
        slow: bool = False,
        role: str | tuple[str, ...] | None = None,
    ) -> bool:
        return self.fill(target, secret, slow=slow, role=role)

    def press(self, key: str) -> str:
        return redact(self.client.call("press_key", pageId=self.page_id, key=key))

    def wait_for(self, text: str | list[str], timeout: int = 15000) -> str:
        items = [text] if isinstance(text, str) else list(text)
        return redact(self.client.call("wait_for", pageId=self.page_id, text=items, timeout=timeout))

    def eval(self, function: str, args: list | None = None) -> str:
        return redact(self.client.call("evaluate_script", pageId=self.page_id, function=function, args=args))

    def inner_text(self, selector: str = "body", limit: int = 4000) -> str:
        fn = f"() => ((document.querySelector({json.dumps(selector)}) || document.body)?.innerText || '').slice(0, {int(limit)})"
        raw = self.eval(fn)
        m = re.search(r"```json\s*(.*?)\s*```", raw, re.S)
        if m:
            try:
                val = json.loads(m.group(1))
                return redact(val)
            except Exception:
                pass
        return raw

    def close(self) -> str:
        return redact(self.client.call("close_page", pageId=self.page_id))


# ---------------------------------------------------------------------------- Browser connect
_PW = None


def _resolve_cdp_ws(cdp: str) -> str:
    if cdp.startswith(("ws://", "wss://")):
        return cdp
    try:
        with urllib.request.urlopen(cdp.rstrip("/") + "/json/version", timeout=2) as r:
            if r.status == 200:
                return cdp
    except Exception:
        pass
    dap = Path.home() / "Library/Application Support/Google/Chrome/DevToolsActivePort"
    if dap.exists():
        lines = [ln.strip() for ln in dap.read_text().splitlines() if ln.strip()]
        if len(lines) >= 2:
            return f"ws://127.0.0.1:{lines[0]}{lines[1]}"
    return cdp


def connect(
    endpoint: str | None = None,
    tab: str | None = None,
    url: str | None = None,
    background: bool = True,
    page_id: int | None = None,
):
    """Attach to your live Chrome via Chrome DevTools MCP mux (default: VAULTSECURE_MCP_URL)
    or pass an explicit CDP endpoint (`ws://...` or `http://127.0.0.1:9222`) for Playwright."""
    ep = MCP_URL if endpoint is None else endpoint
    if ep.rstrip("/").endswith("/mcp"):
        return MuxClient(ep).page(tab=tab, url=url, background=background, page_id=page_id)

    global _PW
    from playwright.sync_api import sync_playwright

    if _PW is None:
        _PW = sync_playwright().start()
    b = _PW.chromium.connect_over_cdp(_resolve_cdp_ws(ep))
    pages = [p for c in b.contexts for p in c.pages if not p.is_closed()]
    if tab:
        pages = [p for p in pages if tab in p.url] or pages
    if not pages:
        pg = b.contexts[0].new_page()
        if url:
            pg.goto(url)
        return pg
    return pages[-1]


def fill_secret(target, *args, slow: bool = False, role: str | tuple[str, ...] | None = None):
    """Fill a `Secret` into a MuxPage field or a Playwright locator."""
    if isinstance(target, MuxPage):
        if len(args) != 2:
            raise TypeError("MuxPage fill_secret expects (page, uid_or_label, secret)")
        uid_or_label, secret = args
        return target.fill(uid_or_label, secret, slow=slow, role=role)

    if len(args) != 1:
        raise TypeError("Playwright fill_secret expects (locator, secret)")
    secret = args[0]
    v = secret.reveal()
    if slow:
        target.click()
        target.press_sequentially(v, delay=40)
    else:
        target.fill(v)
    got = target.input_value()
    return re.sub(r"\D", "", got) == re.sub(r"\D", "", v) if re.sub(r"\D", "", v) else got == v
