# Proton Mail Bridge for Home Assistant

This add-on builds Proton Mail Bridge v3.27.2 from source with a local Home Assistant
extension. The **Proton Mail (Bridge)** integration in the same repository provides
the `proton_mail_*` tools for Assist and Home Assistant's MCP server.

You need a paid Proton plan and an **amd64** or **aarch64** system.

## Sign in to Bridge

1. Install and start the add-on. The first build compiles Bridge and may take
   5–10 minutes on a NUC or 20–40 minutes on a Raspberry Pi.
2. Open **Proton Bridge** in the Home Assistant sidebar. Wait for the `>>>` prompt.
3. Enter `login` and follow the prompts for your Proton email address, password
   and two-factor authentication code, if enabled.
4. Enter `info`. Save the **Username** and **Password** for the integration.
   The password shown here is specific to Bridge. Keep your Proton account
   password out of the integration settings.

Closing the panel leaves Bridge running. If you enter `exit`, the add-on
automatically restarts Bridge.

If Proton asks for a CAPTCHA that the terminal cannot display, try again later
or sign in to desktop Bridge or Proton webmail on the same network first.

## Connect the integration

**Upgrading an existing account?** Update the add-on to 0.3.0 first, then update
the integration to 0.2.0 and restart Home Assistant. Open **Reconfigure** on the
existing account and enter the connection details below.

For a new installation, install **Proton Mail (Bridge)** through HACS or copy
`custom_components/proton_mail` into your Home Assistant `custom_components`
directory. Restart Home Assistant, then go to **Settings → Devices & services →
Add integration → Proton Mail (Bridge)**.

| Setting | Value |
|---|---|
| Host | **Hostname** on the add-on's **Info** tab, such as `1a2b3c4d-proton-bridge` |
| IMAP port | `2143` |
| SMTP port | `2525` |
| Username and password | The Bridge credentials from `info` |
| SHA-256 fingerprint | The value after `=` in the add-on log |
| Private pairing code | Optional. See the next section. |

Check that the IMAP and SMTP fingerprints in the add-on log match. If they
differ, stop and check the connection settings. If the certificate changes,
verify the new fingerprint in the add-on log before saving it.

## Enable optional Bridge management tools

1. Enter `ha-pair` in the **Proton Bridge** terminal.
2. Copy the full code, including the period, into the pairing field during
   setup or reconfiguration.
3. Open **Configure** and enable only the tools you want to expose. The switches
   apply to both MCP and Assist. Reconnect your MCP client if its tool list
   does not refresh.

All five management tools are off by default. They can list Bridge accounts,
show or hide All Mail, check mailbox synchronization, report the running
Bridge version and check for updates.

The pairing code authorizes all five operations across **all accounts on this
Bridge**. Keep the code and terminal screenshots private, encrypt your backups
and keep port `9443` on the internal network.

See the [repository README](https://github.com/usernamefourzerofour/ha-proton-bridge-mcp#tools)
for the full tool list, permissions and agent instructions.

## Connect other mail clients

Home Assistant can reach ports `2143` and `2525` on the internal network without
port mappings. This includes Home Assistant's IMAP integration and SMTP
notifications. Use STARTTLS and the credentials from `info`. Other clients
may require you to trust the Bridge certificate explicitly.

Only map ports under **Network** if a client outside Home Assistant needs access.

## Update Bridge

The **Bridge update** workflow checks for new releases every Monday. When a
newer version is available, it opens a pull request that updates
`BRIDGE_VERSION` in the Dockerfile and the add-on version in `config.yaml`.
After the maintainer merges the pull request, update the add-on in Home Assistant.
