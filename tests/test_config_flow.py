"""Config and options flow. Synthetic data."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proton_mail import mail
from custom_components.proton_mail.agent_instructions import async_get_instructions
from custom_components.proton_mail.const import DOMAIN

from .conftest import ENTRY_DATA


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    with patch.object(mail, "verify_login") as login:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**ENTRY_DATA, "host": " local-proton-bridge "}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "test@example.com"
    assert result["data"]["host"] == "local-proton-bridge"
    assert login.call_args.args[0].imap_port == 2143


async def test_user_flow_errors(hass: HomeAssistant) -> None:
    result = await _start(hass)
    for exc, error in (
        (mail.AuthError("Bridge login failed: no"), "invalid_auth"),
        (mail.MailError("Cannot reach Proton Mail Bridge"), "cannot_connect"),
    ):
        with patch.object(mail, "verify_login", side_effect=exc):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
        assert result["errors"] == {"base": error}


async def test_duplicate_account_aborts(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="test@example.com", data=ENTRY_DATA).add_to_hass(hass)
    result = await _start(hass)
    with patch.object(mail, "verify_login"):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_set_permissions_and_instructions(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test@example.com", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"allow_send": True, "instructions": "Underskriv med Erik.", "allow_agent_edit": False},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["allow_send"] and not entry.options["allow_modify"]
    assert entry.options["expose_get_message"] and not entry.options["expose_bridge_version"]
    instructions = await async_get_instructions(hass)
    assert instructions.text == "Underskriv med Erik."

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"instructions": "Ny tekst"}
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"restore_previous": True}
    )
    assert instructions.text == "Underskriv med Erik."


async def test_setup_fingerprint_and_optional_pairing(hass):
    result = await _start(hass)
    with patch.object(mail, "verify_login") as login:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**ENTRY_DATA, "certificate_sha256": "bad"}
        )
        assert result["errors"]["base"] == "certificate_mismatch"
        login.assert_not_called()
        with patch("custom_components.proton_mail.control.request") as request:
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    **ENTRY_DATA,
                    "certificate_sha256": ":".join(["AB"] * 32),
                    "management_pairing": "a" * 64 + "." + "b" * 64,
                },
            )
            assert result["data"]["certificate_sha256"] == "ab" * 32
            assert request.call_args.args[1] == "version"
