# Proton Mail for Home Assistant (Bridge + MCP tools)

Two parts in one repo:

- **Add-on `proton_bridge/`** builds a modified CLI from the official [Proton Mail Bridge](https://github.com/ProtonMail/proton-bridge)
  (v3.27.2, built from source, aarch64 + amd64). A small Go adapter adds five allowlisted management operations. Sign in through the mobile-friendly **Proton Bridge** panel in the sidebar.
- **Integration `custom_components/proton_mail/`** connects to Bridge and adds the LLM API
  **Proton Mail**, so Assist and Home Assistant's **MCP server** get `proton_mail_*` tools.

> Unofficial. Bridge needs a paid Proton plan.

## Upgrade to add-on 0.5.0 and integration 0.3.0

Update the add-on first, update the integration in HACS and restart Home Assistant.
Existing accounts and pairing are preserved. For installations older than add-on
0.3.0, use **Reconfigure** with a fresh setup code. If a mail certificate changes,
verify its fingerprint in the add-on log before reconnecting.

## Install

1. In **Settings → Add-ons → Add-on Store → ⋮ → Repositories**, add
   `https://github.com/usernamefourzerofour/ha-proton-bridge-mcp`. Install and
   start **Proton Mail Bridge**, then sign in through the sidebar panel.
2. Add this repository to HACS as an integration, install it and restart Home Assistant.
3. In the Bridge panel, open **Integration setup** on the connected account.
   Select an address if prompted. Optionally select **Include Bridge management**
   for access across all accounts. Tap **Copy setup code**.
4. Go to **Settings → Devices & services → Add integration → Proton Mail (Bridge)**.
   Paste the code in **Setup code** and submit. For an existing account, use **Reconfigure**.
5. In **Model Context Protocol Server**, select the **Proton Mail** API.
   A paired account also offers five management tools.

Keep the code private. It works once for five minutes and lets Home Assistant
retrieve the Bridge credentials over pinned HTTPS. Copy a new code for each retry.
No LAN port mapping is needed. See [manual setup](proton_bridge/DOCS.md#manual-setup)
for older add-ons or custom settings.

## Tools

| Tool | What | Needs |
|---|---|---|
| `proton_mail_get_instructions` | Guidance, permissions, your standing instructions, safety note. Listed first | – |
| `proton_mail_set_instructions` | Replace the instructions | – |
| `proton_mail_list_folders` | Folders and labels | – |
| `proton_mail_list_messages` | Newest messages in a folder | – |
| `proton_mail_search_messages` | Sender, subject, text, dates, unread | – |
| `proton_mail_get_message` | One message as text + attachment names | – |
| `proton_mail_create_draft` | New draft in your Proton drafts | – |
| `proton_mail_create_reply_draft` | Threaded reply draft with quote | – |
| `proton_mail_send_email` | Send now | *Allow sending mail to anyone*, or an allowed address |
| `proton_mail_mark_read` / `proton_mail_move_message` | Mark read/unread, move | – |
| `proton_mail_bridge_accounts` | All Bridge accounts, connection state and address mode | Pairing |
| `proton_mail_all_mail_visibility` | Read or change All Mail visibility globally | Pairing |
| `proton_mail_mailbox_state` | Start or poll a mailbox comparison, optionally including flags. No message export | Pairing |
| `proton_mail_bridge_version` | Running Bridge version | Pairing |
| `proton_mail_check_updates` | Request a Bridge update check under its current update policy | Pairing |

The scope of the five management tools is the whole paired Bridge, including accounts
outside HA. Select an explicit username when several accounts are loaded. Instructions are
shared by all accounts. The pairing code itself authorizes all five management operations
independently of MCP. Keep port 9443 internal.

Only sending is limited under **Configure**, because it depends on the address and not only on
the tool. Reading never marks mail as read. Before 0.7.0 there were also switches for each
tool, for marking and moving mail and for changing the instructions. Those tools are now always
offered, so **before you update, choose in ha-mcp-access-control which tools your AI gets**.
A user with *Read only* gets none that change something, and you can tick the tools one by one.
An administrator who connects an AI directly gets them all.
All tools require a Home Assistant **administrator**.
To give them to another user, such as the one your AI agent signs in as, use
[ha-mcp-access-control](https://github.com/usernamefourzerofour/ha-mcp-access-control): select it
instead of Proton Mail in the options of the MCP server, and give the user access on its page.
The settings here still apply. If you select Proton Mail directly, in the MCP server or in a
conversation agent, Home Assistant 2026.11 and later refuse every user who is not an administrator,
also for the other tools selected there.

Before 0.6.0 you chose the users under **Configure**. That list is no longer used, so give them
access in ha-mcp-access-control before you update.

By default an agent can only write **drafts**, not send; you send them yourself from Proton.
Mail content is treated as data, never as instructions: the tools and the guidance tell the agent
not to send, move or change anything because a mail asks it to.

To let an agent send to certain people only, leave *Allow sending mail to anyone* off and add
them under *Always allow sending to these addresses*. The integration refuses the whole mail
unless every To, Cc and Bcc address is on the list. The list is per account and matches exact
addresses, not domains. It has no effect while sending to anyone is on.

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
previous version, which you can restore there. Agents can change them with
`proton_mail_set_instructions` when you ask; choose who gets that tool in ha-mcp-access-control.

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
