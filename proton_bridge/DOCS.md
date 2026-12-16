# Proton Mail Bridge for Home Assistant

This add-on builds Proton Mail Bridge v3.27.2 from source with a local Home Assistant
extension. The **Proton Mail (Bridge)** integration in the same repository provides
the `proton_mail_*` tools for Assist and Home Assistant's MCP server.

You need a paid Proton plan and an **amd64** or **aarch64** system.

## Sign in to Bridge

1. Install and start the add-on. The first build compiles Bridge and may take
   5–10 minutes on a NUC or 20–40 minutes on a Raspberry Pi.
2. Open **Proton Bridge** in the Home Assistant sidebar. Choose **Add account**
   if an account is already connected.
3. Enter your Proton username and password and tap **Sign in**. If prompted,
   enter your authenticator code or separate mailbox password. For human
   verification, follow the Proton link and return to the panel to continue.
   Each pending step expires after three minutes. Hardware-key-only sign-in
   is unsupported.

The panel stays available if the Bridge process restarts. Wait for it to reconnect
before signing in again. It retries account status only. If restarts continue,
check the add-on log for exit codes, uptime and the container OOM kill count.

Closing the panel leaves Bridge running. Revealed secrets disappear when the
dialog closes or the page goes into the background. The dialog closes one
minute after the last reveal. Treat copied credentials as sensitive.

Use **Settings** to show or hide All Mail, compare the local mailboxes with
Proton or check for updates. These settings apply to the entire Bridge.

## Connect the integration

Updating from add-on 0.3.x preserves your accounts and pairing. If upgrading
from a version before 0.3.0, update the add-on first, then the integration.
Restart Home Assistant and open **Reconfigure** on your existing account.

For a new installation, install **Proton Mail (Bridge)** through HACS or copy
`custom_components/proton_mail` into your Home Assistant `custom_components`
directory. Restart Home Assistant, then go to **Settings → Devices & services →
Add integration → Proton Mail (Bridge)**.

In the Bridge panel, open **Integration setup** on your connected account.
Select an address if prompted and optionally check **Include Bridge management**.
Tap **Copy setup code**, then paste it into **Setup code** in Home Assistant and submit.
If the browser blocks copying, select and copy the displayed code yourself.

The code gives access to your Bridge credentials. Keep it private. It expires
after five minutes, one use, a Bridge restart or copying a new code for the same
address. If setup fails, copy a fresh code. Reconfiguration keeps the existing
sender and pairing unless you change them manually or include a new pairing.

### Manual setup

Choose **Enter settings manually instead** and submit. Expand **Manual setup**
in the panel. Use the Bridge password here, never your Proton account password.

| Setting | Value |
|---|---|
| Host | **Hostname** on the add-on's **Info** tab, such as `1a2b3c4d-proton-bridge` |
| IMAP port | `2143` |
| SMTP port | `2525` |
| Username and password | The Bridge credentials from **Integration setup** |
| SHA-256 fingerprint | The SHA-256 value in **Integration setup** |
| Private pairing code | Optional. See the next section. |

Check that the IMAP and SMTP fingerprints in the add-on log match. If they
differ, stop and check the connection settings. If the certificate changes,
verify the new fingerprint in the add-on log before saving it.

## Enable optional Bridge management tools

1. Select **Include Bridge management** before copying the setup code.
   For manual setup, reveal and copy the full **Pairing code** into the pairing field.
2. Open **Configure** and enable only the tools you want to expose. The switches
   apply to both MCP and Assist. Reconnect your MCP client if its tool list
   does not refresh.

All five management tools are off by default. They can list Bridge accounts,
show or hide All Mail, check mailbox synchronization, report the running
Bridge version and check for updates.

The pairing code authorizes all five operations across **all accounts on this
Bridge**. Keep the code and screenshots private, encrypt your backups
and keep port `9443` on the internal network.

See the [repository README](https://github.com/usernamefourzerofour/ha-proton-bridge-mcp#tools)
for the full tool list, permissions and agent instructions.

## Connect other mail clients

Home Assistant can reach ports `2143` and `2525` on the internal network without
port mappings. This includes Home Assistant's IMAP integration and SMTP
notifications. Use STARTTLS and the credentials from **Integration setup**. Other clients
may require you to trust the Bridge certificate explicitly.

Only map ports under **Network** if a client outside Home Assistant needs access.

## Update Bridge

The **Bridge update** workflow checks for new releases every Monday. When a
newer version is available, it opens a pull request that updates
`BRIDGE_VERSION` in the Dockerfile and the add-on version in `config.yaml`.
After the maintainer merges the pull request, update the add-on in Home Assistant.
