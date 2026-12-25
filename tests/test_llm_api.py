"""The LLM API: tools for Assist and the MCP server. Synthetic data."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proton_mail import llm_api, mail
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
        language="en",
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

    await (await async_get_instructions(hass)).async_set("Keep it short and sign as Erik.")
    data = await _call(api, "proton_mail_get_instructions")
    assert data["instructions"] == "Keep it short and sign as Erik."


async def test_non_admin_is_refused(hass: HomeAssistant, hass_read_only_user, monkeypatch):
    """The tools do it where the API cannot require an administrator."""
    monkeypatch.setattr(llm_api, "_API_REQUIRES_ADMIN", False)
    await _setup(hass)
    api = await _api(hass, hass_read_only_user.id)
    for name in ("proton_mail_get_instructions", "proton_mail_list_folders"):
        data = await _call(api, name)
        assert "administrators" in data["error"]


async def test_list_messages_calls_bridge(hass: HomeAssistant, hass_admin_user):
    await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    with patch.object(
        mail,
        "list_messages",
        return_value={"folder": "INBOX", "messages": [{"uid": "9"}], "next_cursor": None},
    ) as listed:
        data = await _call(api, "proton_mail_list_messages", unread_only=True)
    account, folder, limit, unread, cursor = listed.call_args.args
    assert (account.host, account.imap_port, folder, limit, unread) == (
        "local-proton-bridge",
        2143,
        "INBOX",
        20,
        True,
    )
    assert data == {"folder": "INBOX", "messages": [{"uid": "9"}], "next_cursor": None}
    assert cursor is None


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
            api, "proton_mail_create_draft", to=["a@example.org"], subject="Hello", body="Text"
        )
    assert data["status"] == "draft_created"
    assert saved.call_args.args[1]["To"] == "a@example.org"
    with patch.object(mail, "send", return_value={"status": "sent"}) as sent:
        data = await _call(
            api, "proton_mail_send_email", to=["a@example.org"], subject="Hello", body="Text"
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


async def test_context_required(hass):
    await _setup(hass)
    api = await llm_api.ProtonMailAPI(hass).async_get_api_instance(_context(None))
    with patch.object(mail, "list_folders") as fetch:
        for name in ("proton_mail_get_instructions", "proton_mail_list_folders"):
            assert "error" in await _call(api, name)
        fetch.assert_not_called()


async def test_disabled_on_cached_api(hass, hass_admin_user):
    entry = await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    hass.config_entries.async_update_entry(
        entry, options={"expose_list_folders": False, "expose_get_instructions": False}
    )
    current = await _api(hass, hass_admin_user.id)
    for name in ("proton_mail_list_folders", "proton_mail_get_instructions"):
        assert name not in {t.name for t in current.tools}
        assert "error" in await _call(api, name)


async def test_unloaded(hass, hass_admin_user):
    entry = await _setup(hass)
    api = await _api(hass, hass_admin_user.id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "error" in await _call(api, "proton_mail_get_instructions")
    assert DOMAIN not in {a.id for a in llm.async_get_apis(hass)}


async def test_attribution(hass, hass_admin_user):
    await _setup(hass)
    inst = await async_get_instructions(hass)
    await inst.async_set_allow_agent_edit(True)
    api = await _api(hass, hass_admin_user.id)
    await _call(api, "proton_mail_set_instructions", text="demo")
    data = await _call(api, "proton_mail_get_instructions")
    assert data["written_by_user"] is False
    assert data["agent_source"] == "mcp_server"


async def test_account_permissions(hass, hass_admin_user):
    await _setup(hass, allow_send=True)
    other = MockConfigEntry(
        domain=DOMAIN, title="other", unique_id="other", data={**ENTRY_DATA, "username": "other"}
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    api = await _api(hass, hass_admin_user.id)
    info = await _call(api, "proton_mail_get_instructions")
    assert [a["allow_send"] for a in info["account_permissions"]] == [True, False]
    with patch.object(mail, "send") as send:
        for args in ({}, {"account": "other"}):
            result = await _call(
                api, "proton_mail_send_email", to=["x@example.org"], body="x", subject="y", **args
            )
            assert "error" in result
        send.assert_not_called()


async def test_control_exposure(hass, hass_admin_user):
    from custom_components.proton_mail import control
    from custom_components.proton_mail.const import BRIDGE_TOOLS

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="test",
        unique_id="test",
        data={**ENTRY_DATA, "management_pairing": "a" * 64 + "." + "b" * 64},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    api = await _api(hass, hass_admin_user.id)
    names = {"proton_mail_" + name for name in BRIDGE_TOOLS}
    assert not names.intersection(t.name for t in api.tools)
    hass.config_entries.async_update_entry(
        entry, options={"expose_" + name: True for name in BRIDGE_TOOLS}
    )
    api = await _api(hass, hass_admin_user.id)
    assert names.issubset({t.name for t in api.tools})
    with patch.object(control, "request", return_value={"ok": True}) as call:
        for name, path in zip(
            BRIDGE_TOOLS,
            ["accounts", "all-mail", "check/status", "version", "updates"],
            strict=True,
        ):
            await _call(api, "proton_mail_" + name)
            assert call.call_args.args[1] == path
        await _call(api, "proton_mail_all_mail_visibility", visible=False)
        assert call.call_args.args[1] == "all-mail/hide"
        await _call(api, "proton_mail_mailbox_state", start=True, check_flags=True)
        assert call.call_args.args[1] == "check/flags"


async def test_diagnostics(hass):
    from custom_components.proton_mail.monitor import monitor_for

    entry = await _setup(hass)
    mon = monitor_for(hass, entry)
    with patch.object(
        mail,
        "health",
        return_value={
            "connected": True,
            "version": "3.27.2",
            "imap_available": True,
            "smtp_available": True,
        },
    ):
        await mon.refresh(None)
    mon.record("AuthError")
    mon.record(None)
    assert len(mon.listeners) == 6
    assert mon.values["connected"] and mon.values["last_error"] == "AuthError"
    assert mon.values["last_success"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert mon.closed and not mon.listeners


async def test_api_requires_an_administrator(hass: HomeAssistant, hass_read_only_user):
    """Home Assistant refuses others; an integration that checks the user can pass tools on."""
    await _setup(hass)
    if not llm_api._API_REQUIRES_ADMIN:
        pytest.skip("this Home Assistant cannot require it")
    for user_id in (hass_read_only_user.id, None):
        with pytest.raises(Unauthorized):
            await _api(hass, user_id)
    api = llm_api.ProtonMailAPI(hass)
    for user_id, refused in ((hass_read_only_user.id, False), (None, True)):
        context = llm.LLMContext("test", Context(user_id=user_id), "en", None, None)
        instance = await api.async_get_api_instance(context)
        data = await _call(instance, "proton_mail_get_instructions")
        assert ("error" in data) is refused
        assert "proton_mail_send_email" not in {t.name for t in instance.tools}


async def test_users_chosen_in_an_earlier_version_are_dropped(hass: HomeAssistant):
    instructions = await async_get_instructions(hass)
    await instructions._store.async_save({**instructions._state(), "text": "Hi", "users": ["x"]})
    await instructions.async_load()
    assert instructions.text == "Hi"
    await instructions.async_set("Hello")
    assert "users" not in await instructions._store.async_load()


async def test_send_exceptions(hass: HomeAssistant, hass_admin_user):
    entry = await _setup(hass, send_exceptions=["ann@example.org"])
    api = await _api(hass, hass_admin_user.id)
    info = await _call(api, "proton_mail_get_instructions")
    assert info["account_permissions"][0]["send_only_to"] == ["ann@example.org"]
    mail_args = {"subject": "Hello", "body": "Text"}
    with patch.object(mail, "send", return_value={"status": "sent"}) as sent:
        data = await _call(api, "proton_mail_send_email", to=["Ann@example.org"], **mail_args)
        assert data == {"status": "sent"}
        sent.reset_mock()
        for extra in ({}, {"cc": ["eve@example.net"]}, {"bcc": ["eve@example.net"]}):
            to = ["ann@example.org"] if extra else ["eve@example.net"]
            data = await _call(api, "proton_mail_send_email", to=to, **extra, **mail_args)
            assert "eve@example.net" in data["error"]
        # Removing the address applies at once, also to an already listed tool.
        hass.config_entries.async_update_entry(entry, options={"send_exceptions": []})
        data = await _call(api, "proton_mail_send_email", to=["ann@example.org"], **mail_args)
        assert "error" in data
        sent.assert_not_called()
        # The global switch allows anyone.
        hass.config_entries.async_update_entry(
            entry, options={"allow_send": True, "send_exceptions": ["ann@example.org"]}
        )
        data = await _call(api, "proton_mail_send_email", to=["eve@example.net"], **mail_args)
        assert data == {"status": "sent"}
