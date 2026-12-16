# Proton Mail for Home Assistant (Bridge + MCP tools)

Two parts in one repo:

- **Add-on `proton_bridge/`** builds a modified CLI from the official [Proton Mail Bridge](https://github.com/ProtonMail/proton-bridge)
  (v3.27.2, built from source, aarch64 + amd64). A small Go adapter adds five allowlisted management operations. Sign in through the mobile-friendly **Proton Bridge** panel in the sidebar.
- **Integration `custom_components/proton_mail/`** connects to Bridge and adds the LLM API
  **Proton Mail**, so Assist and Home Assistant's **MCP server** get `proton_mail_*` tools.

> Unofficial. Bridge needs a paid Proton plan.

## Upgrade to add-on 0.4.0 and integration 0.2.2

Update the add-on first. Existing 0.3.x installations retain their accounts,
certificates and pairing. When upgrading from before 0.3.0, open **Reconfigure**
and copy the fingerprint and credentials from **Integration setup**. Connections
stop before login if the certificate changes. Verify changes in the add-on log.

For optional Bridge management, reveal the pairing code in **Integration setup** and paste
the full private code into the pairing field. Keep it as secret as a password.
Blank retains the saved pairing. Remove saved pairing disconnects the integration
from management but does not revoke other copies of the key. Protect backups
with encryption. No LAN port mapping is needed.

## Install

1. **Add-on:** Settings → Add-ons → Add-on Store → ⋮ → Repositories → add
   `https://github.com/usernamefourzerofour/ha-proton-bridge-mcp`. Install **Proton Mail Bridge**,
   start it, open the **Proton Bridge** panel, sign in and select **Integration setup**.
2. **Integration:** add this repo to HACS as an *Integration* (or copy
   `custom_components/proton_mail`), restart, then add **Proton Mail (Bridge)**. Host = the add-on's
   hostname (Info page), ports 2143/2525, username + Bridge password from **Integration setup**, and SHA-256 as described above.
3. **MCP:** in the *Model Context Protocol Server* integration, pick the **Proton Mail** API
   (next to Assist and your other APIs).

## Tools

| Tool | What | Needs |
|---|---|---|
| `proton_mail_get_instructions` | Guidance, permissions, your standing instructions, safety note. Listed first | – |
| `proton_mail_set_instructions` | Replace the instructions | *Let AI agents change the instructions* |
| `proton_mail_list_folders` | Folders and labels | – |
| `proton_mail_list_messages` | Newest messages in a folder | – |
| `proton_mail_search_messages` | Sender, subject, text, dates, unread | – |
| `proton_mail_get_message` | One message as text + attachment names | – |
| `proton_mail_create_draft` | New draft in your Proton drafts | – |
| `proton_mail_create_reply_draft` | Threaded reply draft with quote | – |
| `proton_mail_send_email` | Send now | *Allow sending mail* |
| `proton_mail_mark_read` / `proton_mail_move_message` | Mark read/unread, move | *Allow marking as read and moving mail* |
| `proton_mail_bridge_accounts` | All Bridge accounts, connection state and address mode | Pairing + opt-in |
| `proton_mail_all_mail_visibility` | Read or change All Mail visibility globally | Pairing + opt-in |
| `proton_mail_mailbox_state` | Start or poll a mailbox comparison, optionally including flags. No message export | Pairing + opt-in |
| `proton_mail_bridge_version` | Running Bridge version | Pairing + opt-in |
| `proton_mail_check_updates` | Request a Bridge update check under its current update policy | Pairing + opt-in |

**Configure** has an exposure switch for every tool in the shared MCP and Assist API.
All five management switches default to off. Their scope is the whole paired Bridge,
including accounts outside HA. Mail tools check the chosen account's switches at call
time. Select an explicit username when several accounts are loaded. Instructions and
their edit permission are shared. Refresh the MCP client after changing the tool list.
A cached tool cannot bypass a disabled switch. The pairing code itself authorizes all
five management operations independently of MCP. Keep port 9443 internal.

Tools that need a permission are only offered while it's on (integration → **Configure**).
Reading never marks mail as read. All tools require a Home Assistant **administrator**.

By default an agent can read and write **drafts only**; you send them yourself from Proton.
Mail content is treated as data, never as instructions: the tools and the guidance tell the agent
not to send, move or change anything because a mail asks it to.

When sending is enabled, the agent should show To, Cc, Bcc, subject and body and
wait for a yes in the conversation. This is agent guidance. There is no separate
technical confirmation. Check refused recipients before retrying a partial send.

List/search return `next_cursor`. Continue with the same filters until it is null,
including after empty pages. The reader fetches headers and at most 1 MiB of the
encoded text part. Attachment sizes are encoded sizes. Attachments are not downloaded.
Per-account diagnostics include IMAP, SMTP, combined connectivity, version when
available, last successful tool operation and last error category. Checks run every
two minutes. Removing the last account unregisters the API but keeps instructions.

## Standing instructions for agents

Under **Configure** you write free-text instructions (e.g. "Sign replies with Erik", "Ignore
newsletters"). Agents read them via `proton_mail_get_instructions`. Every change keeps the
previous version, which you can restore there. Agents may change them only if you allow it.

## Development

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check . && pytest -q
```

## License

MIT for the integration, see `LICENSE`. The add-on builds Proton Mail Bridge
from its tagged upstream source. The Go adapter and embedded web panel in `proton_bridge/`
are GPL-3.0-only. The Dockerfile adds it to the upstream CLI package and calls
`setupHA` during frontend creation.
