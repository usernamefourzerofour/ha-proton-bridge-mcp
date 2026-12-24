"""Constants for the Proton Mail integration."""

from __future__ import annotations

DOMAIN = "proton_mail"

CONF_IMAP_PORT = "imap_port"
CONF_SMTP_PORT = "smtp_port"
CONF_FROM_ADDRESS = "from_address"

# Options
CONF_ALLOW_SEND = "allow_send"
CONF_SEND_EXCEPTIONS = "send_exceptions"  # may be mailed while allow_send is off
CONF_ALLOW_MODIFY = "allow_modify"
CONF_INSTRUCTIONS = "instructions"
CONF_ALLOW_AGENT_EDIT = "allow_agent_edit"
CONF_USERS = "users"
CONF_RESTORE_PREVIOUS = "restore_previous"

# The add-on relays Bridge on these ports on Home Assistant's internal network.
DEFAULT_IMAP_PORT = 2143
DEFAULT_SMTP_PORT = 2525

CONF_PIN = "certificate_sha256"
CONF_PAIRING = "management_pairing"
BRIDGE_TOOLS = (
    "bridge_accounts",
    "all_mail_visibility",
    "mailbox_state",
    "bridge_version",
    "check_updates",
)
DEFAULT_TOOLS = (
    "get_instructions",
    "set_instructions",
    "list_folders",
    "list_messages",
    "search_messages",
    "get_message",
    "create_draft",
    "create_reply_draft",
    "send_email",
    "mark_read",
    "move_message",
)
ALL_TOOLS = DEFAULT_TOOLS + BRIDGE_TOOLS
