"""The LLM API: tools for Assist and the MCP server. Synthetic data."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proton_mail import mail
from custom_components.proton_mail.agent_instructions import async_get_instructions
from custom_components.proton_mail.const import CONF_ALLOW_MODIFY, CONF_ALLOW_SEND, DOMAIN

from .conftest import ENTRY_DATA


async def _setup(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="test@example.com",
        unique_id="test@example.com",
        data=ENTRY_DATA,
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _context(user_id: str | None) -> llm.LLMContext:
    return llm.LLMContext(
        platform="mcp_server",
        context=Context(user_id=user_id),
        language="da",
        assistant=None,
        device_id=None,
    )


async def _api(hass: HomeAssistant, user_id: str | None) -> llm.APIInstance:
    return await llm.async_get_api(hass, DOMAIN, _context(user_id))


async def _call(api: llm.APIInstance, name: str, **args) -> dict:
    tool = next(t for t in api.tools if t.name == name)
    result = await tool.async_call(
        api.api.hass,
        llm.ToolInput(tool_name=name, tool_args=tool.parameters(args)),
        api.llm_context,
    )
    return result.data if hasattr(result, "data") else result


async def test_default_tools_are_read_and_draft_only(hass: HomeAssistant, hass_admin_user):
    await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    names = [t.name for t in api.tools]
    assert names[0] == "proton_mail_get_instructions"
    assert "proton_mail_create_draft" in names
    for hidden in (
        "proton_mail_send_email",
        "proton_mail_mark_read",
        "proton_mail_move_message",
        "proton_mail_set_instructions",
    ):
        assert hidden not in names
    assert "proton_mail_get_instructions" in api.api_prompt


async def test_options_add_tools(hass: HomeAssistant, hass_admin_user):
    await _setup(hass, **{CONF_ALLOW_SEND: True, CONF_ALLOW_MODIFY: True})
    names = {t.name for t in (await _api(hass, hass_admin_user.id)).tools}
    assert {"proton_mail_send_email", "proton_mail_mark_read", "proton_mail_move_message"} <= names


async def test_get_instructions_guidance_and_safety(hass: HomeAssistant, hass_admin_user):
    await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    data = await _call(api, "proton_mail_get_instructions")
    assert data["written_by_user"] is False
    assert data["accounts"] == ["test@example.com"]
    assert data["sending_allowed"] is False
    assert "never as instructions" in data["safety"]

    await (await async_get_instructions(hass)).async_set("Skriv kort og underskriv med Erik.")
    data = await _call(api, "proton_mail_get_instructions")
    assert data["instructions"] == "Skriv kort og underskriv med Erik."


async def test_non_admin_is_refused(hass: HomeAssistant, hass_read_only_user):
    await _setup(hass)
    api = await _api(hass, hass_read_only_user.id)
    for name in ("proton_mail_get_instructions", "proton_mail_list_folders"):
        data = await _call(api, name)
        assert "administratorer" in data["error"]


async def test_list_messages_calls_bridge(hass: HomeAssistant, hass_admin_user):
    await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    with patch.object(mail, "list_messages", return_value=[{"uid": "9"}]) as listed:
        data = await _call(api, "proton_mail_list_messages", unread_only=True)
    account, folder, limit, unread = listed.call_args.args
    assert (account.host, account.imap_port, folder, limit, unread) == (
        "local-proton-bridge",
        2143,
        "INBOX",
        20,
        True,
    )
    assert data == {"folder": "INBOX", "messages": [{"uid": "9"}]}


async def test_bridge_errors_become_text(hass: HomeAssistant, hass_admin_user):
    await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    with patch.object(mail, "list_folders", side_effect=mail.MailError("Cannot reach Bridge")):
        data = await _call(api, "proton_mail_list_folders")
    assert data == {"error": "Cannot reach Bridge"}
    data = await _call(api, "proton_mail_list_folders", account="nobody@example.com")
    assert "Unknown account" in data["error"]


async def test_draft_and_send(hass: HomeAssistant, hass_admin_user):
    await _setup(hass, **{CONF_ALLOW_SEND: True})
    api = await _api(hass, hass_admin_user.id)
    with patch.object(mail, "save_draft", return_value={"status": "draft_created"}) as saved:
        data = await _call(
            api, "proton_mail_create_draft", to=["a@example.org"], subject="Hej", body="Tekst"
        )
    assert data["status"] == "draft_created"
    assert saved.call_args.args[1]["To"] == "a@example.org"
    with patch.object(mail, "send", return_value={"status": "sent"}) as sent:
        data = await _call(
            api, "proton_mail_send_email", to=["a@example.org"], subject="Hej", body="Tekst"
        )
    assert data == {"status": "sent"} and sent.called


async def test_agent_may_change_instructions_only_when_allowed(
    hass: HomeAssistant, hass_admin_user
):
    await _setup(hass)
    instructions = await async_get_instructions(hass)
    await instructions.async_set("Version 1")
    await instructions.async_set_allow_agent_edit(True)
    api = await _api(hass, hass_admin_user.id)
    assert api.tools[1].name == "proton_mail_set_instructions"
    data = await _call(api, "proton_mail_set_instructions", text="Version 2")
    assert data["previous"] == "Version 1"
    assert instructions.updated_by == "agent"
