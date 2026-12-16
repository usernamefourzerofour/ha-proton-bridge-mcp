# Proton Mail for Home Assistant (Bridge + MCP tools)

Two parts in one repo:

- **Add-on `proton_bridge/`** runs the official [Proton Mail Bridge](https://github.com/ProtonMail/proton-bridge)
  (v3.27.2, built from source, aarch64 + amd64). You log in through a terminal panel in the sidebar.
- **Integration `custom_components/proton_mail/`** connects to Bridge and adds the LLM API
  **Proton Mail**, so Assist and Home Assistant's **MCP server** get `proton_mail_*` tools.

> Unofficial. Bridge needs a paid Proton plan.

## Install

1. **Add-on:** Settings → Add-ons → Add-on Store → ⋮ → Repositories → add
   `https://github.com/usernamefourzerofour/ha-proton-bridge-mcp`. Install **Proton Mail Bridge**,
   start it, open the **Proton Bridge** panel, run `login`, then `info`.
2. **Integration:** add this repo to HACS as an *Integration* (or copy
   `custom_components/proton_mail`), restart, then add **Proton Mail (Bridge)**. Host = the add-on's
   hostname (Info page), ports 2143/2525, username + Bridge password from `info`.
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

Tools that need a permission are only offered while it's on (integration → **Configure**).
Reading never marks mail as read. All tools require a Home Assistant **administrator**.

By default an agent can read and write **drafts only**; you send them yourself from Proton.
Mail content is treated as data, never as instructions: the tools and the guidance tell the agent
not to send, move or change anything because a mail asks it to.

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

MIT, see `LICENSE`. Proton Mail Bridge itself is GPL-3.0; it is downloaded and built during the
add-on's Docker build and its source is not in this repo.
