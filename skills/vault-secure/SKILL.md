---
name: vault-secure
description: >
  Zero-leak browser authentication, 2FA/TOTP/SMS handling, address autofill, and card checkout
  using 1Password Service Accounts and a live Chrome DevTools MCP session. Secrets stay in
  Python `Secret` objects and are auto-redacted from snapshots, logs, and LLM context.
---

# Vault Secure

Log in, rotate passwords, complete 2FA (TOTP and SMS), fill addresses, and run card checkouts
in your existing logged-in Chrome browser **without exposing passwords, card numbers, CVCs, or
OTPs to the LLM context, tool arguments, logs, or clipboard**.

Works across Antigravity, Codex, Claude Code, and standalone Python scripts.

## Why this works

Most browser agents refuse to type passwords or force you to paste credentials into chat.
`vault-secure` keeps the credential boundary inside local Python:

1. **Scoped 1Password access:** Reads only from a dedicated vault (default `"Automation"`) via
   a 1Password Service Account (`OP_SERVICE_ACCOUNT_TOKEN`) or an active `op` CLI session.
2. **`Secret` wrapper + auto-redaction:** `credentials()`, `totp()`, `card()`, and `sms_code()`
   return `Secret` objects that print as `***` everywhere (`str`, `repr`, `f-strings`).
   `MuxPage.snapshot()` and `MuxPage.inner_text()` automatically scrub every loaded secret.
3. **Live Chrome session reuse:** Connects over Chrome DevTools MCP (`VAULTSECURE_MCP_URL`,
   default `http://127.0.0.1:9225/mcp`) or direct CDP to your real Chrome profile so existing
   sessions and cookies stay intact (no fresh `--user-data-dir` profiles or extra bot checks).
4. **Autonomous SMS 2FA + CAPTCHA handoff:** Pair with [Landline](https://github.com/darkshadoww/landline)
   (`LANDLINE_TOKEN`) to fetch live SMS 2FA codes via `sms_code(after=t0)`, and pair with
   `browser-gate` if a site shows a human-only CAPTCHA or Passkey sheet.

## Hard rules

1. **Never print, echo, log, return, or copy a secret.** Pass `Secret` objects straight to
   `page.fill(...)` or `fill_secret(...)`. Call `.reveal()` only inside a fill/type call. Pass
   custom page text through `redact()` before printing.
2. **Never use the clipboard for secrets.** No `pbcopy`, no paste shortcuts.
3. **Verify the site before filling.** `assert same_site(page.url, login["urls"][0])` before
   typing credentials.
4. **Run tabs in the background (`background=True`, default).** Avoid stealing window focus.
5. **Match the requested card by last 4 digits.** `card("1234")` errors if zero or multiple cards
   match.

## Setup

1. Create a dedicated 1Password vault (for example `Automation`) containing only the logins,
   cards, and Identity item you want agents to use.
2. Create a 1Password Service Account with access **only** to that vault and export
   `OP_SERVICE_ACCOUNT_TOKEN` (or configure `VAULTSECURE_KEYCHAIN_SERVICE` / `VAULTSECURE_TOKEN_FILE`).
3. Ensure `op` (1Password CLI) is installed and Chrome is reachable via Chrome DevTools MCP
   (`VAULTSECURE_MCP_URL`, default `http://127.0.0.1:9225/mcp`) or a CDP URL.
4. *(Optional)* Configure SMS 2FA retrieval via one of:
   - `LANDLINE_TOKEN` (or `VAULTSECURE_LANDLINE_TOKEN`) for [Landline](https://github.com/darkshadoww/landline)
   - `VAULTSECURE_SMS_CMD` returning JSON `{"messages": [{"id", "createdAt", "text", "participant"}]}`
   - `VAULTSECURE_PW_API_URL` for a local password/messages HTTP proxy

## Usage

```python
import sys
import time

sys.path.insert(0, "skills/vault-secure")
from vaultsecure import *

# Attach to an existing tab or open a background tab in live Chrome
page = connect(tab="accounts.google.com", url="https://accounts.google.com")

# Login (secrets stay inside Python variables -> local Chrome DevTools MCP -> browser)
login = find_login(page.url, username="you@example.com")  # metadata only
user, pw = credentials(login["id"])
assert same_site(page.url, login["urls"][0])

page.fill("Email or phone", user)
page.click("Next")
page.wait_for("Enter your password")
page.fill("Enter your password", pw)
page.click("Next")

# SMS 2FA: capture timestamp BEFORE clicking "Send code" / "Resend code"
t0 = time.time()
page.click("Get a verification code")
code = sms_code(after=t0)
page.fill("Enter code", code)

# TOTP saved on the 1Password login item
page.fill("Code", totp(login["id"]))

# Card + billing address (use page.snapshot() for exact uids inside payment iframes)
c = card("1234")
print(page.snapshot())  # auto-redacted accessibility tree
page.fill("Card number", c["number"], slow=True)
page.fill("Expiration", f'{c["exp_month"]}/{c["exp_year"][2:]}')
page.fill("CVC", c["cvc"])
billing = c["billing"] or address("home")

print(page.inner_text("body", limit=800))  # auto-redacted page text
```

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `OP_SERVICE_ACCOUNT_TOKEN` | Scoped 1Password service account token | *(unset; uses active `op` session or Keychain)* |
| `VAULTSECURE_VAULT` | 1Password vault name or ID | `Automation` |
| `VAULTSECURE_MCP_URL` | Chrome DevTools MCP HTTP endpoint | `http://127.0.0.1:9225/mcp` |
| `VAULTSECURE_IDENTITY_ID` | Optional 1Password Identity item ID for `address()` | *(first Identity item in vault)* |
| `VAULTSECURE_LANDLINE_TOKEN` / `LANDLINE_TOKEN` | Bearer token for Landline `messages_list` SMS 2FA | *(unset)* |
| `VAULTSECURE_LANDLINE_URL` | Landline base URL | `http://127.0.0.1:47600` |
| `VAULTSECURE_SMS_CMD` | Custom command printing recent SMS JSON | *(unset)* |
| `VAULTSECURE_KEYCHAIN_SERVICE` | Optional macOS Keychain service name for token lookup | *(unset)* |
| `VAULTSECURE_PW_API_URL` | Optional local HTTP fallback proxy URL | *(unset)* |

## Common site patterns

- **Passkey / mobile push prompts:** Click **Try another way** / **Try other options** to fall back
  to password, SMS, or TOTP whenever available. If a true Passkey sheet or CAPTCHA remains, hand
  it off via `browser-gate`.
- **Delayed SMS 2FA:** If no SMS arrives within ~30s, record a fresh `t0 = time.time()`, click
  **Resend code**, and call `sms_code(after=t0)`.
- **Creating a new account:** Generate and save the password in 1Password *before* submitting:
  `op("item", "create", "--vault", VAULT, "--category", "login", "--title", "<site> (<user>)", "--url", "<url>", "--generate-password=letters,digits,symbols,24", f"username={user}")`,
  then load it with `credentials(new_id)`.
- **Rotating a password:** Read the current password first, run
  `op("item", "edit", item_id, "--vault", VAULT, "--generate-password=letters,digits,symbols,24")`,
  read the new one, and fill both fields.
- **Masked card inputs:** Pass `slow=True` to `page.fill(..., slow=True)` or `fill_secret(...)`.
