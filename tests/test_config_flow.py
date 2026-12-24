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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"manual_setup": True})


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
        {"allow_send": True, "instructions": "Sign as Erik.", "allow_agent_edit": False},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["allow_send"] and not entry.options["allow_modify"]
    assert entry.options["expose_get_message"] and not entry.options["expose_bridge_version"]
    instructions = await async_get_instructions(hass)
    assert instructions.text == "Sign as Erik."

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"instructions": "New text"}
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"restore_previous": True}
    )
    assert instructions.text == "Sign as Erik."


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


async def test_single_code_setup(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert set(result["data_schema"].schema) == {"setup_code", "manual_setup"}
    code = "PB1.local-proton-bridge." + "c" * 64 + "." + "b" * 64
    with (
        patch(
            "custom_components.proton_mail.control._post",
            return_value={**ENTRY_DATA, "allow_send": True, "host": "ignored"},
        ) as post,
        patch.object(mail, "verify_login") as login,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"setup_code": code}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        post.assert_called_once_with("local-proton-bridge", "c" * 64, "redeem", "Setup " + "b" * 64)
        login.assert_called_once()
        assert result["data"] == ENTRY_DATA


async def test_bad_setup_code(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    with (
        patch.object(mail, "verify_login") as login,
        patch(
            "custom_components.proton_mail.control._post", side_effect=mail.MailError("expired")
        ) as post,
    ):
        for code in ("", "bad", "PB1.local-proton-bridge." + "a" * 64 + "." + "b" * 64):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {"setup_code": code}
            )
            assert result["errors"]["base"] == "invalid_setup_code"
        post.assert_called_once()
        login.assert_not_called()


async def test_reconfigure_code_keeps_options_and_sender(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="test",
        unique_id=ENTRY_DATA["username"],
        options={"allow_send": True},
        data={**ENTRY_DATA, "management_pairing": "existing", "from_address": "alias@example.com"},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    with (
        patch(
            "custom_components.proton_mail.control.redeem",
            return_value={**ENTRY_DATA, "password": "changed"},
        ),
        patch.object(mail, "verify_login"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"setup_code": "example"}
        )
        await hass.async_block_till_done()  # the reload runs in the background
        assert result["reason"] == "reconfigure_successful"
        assert entry.data["password"] == "changed"
        assert entry.data["management_pairing"] == "existing"
        assert entry.data["from_address"] == "alias@example.com"
        assert entry.options["allow_send"]


async def test_options_send_exceptions(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test@example.com", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    async def configure(flow_id, user_input):
        return await hass.config_entries.options.async_configure(flow_id, user_input)

    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    result = await configure(flow, {"send_exceptions": ["nonsense"], "instructions": "Text"})
    assert result["errors"] == {"send_exceptions": "invalid_address"}
    assert (await async_get_instructions(hass)).text == ""
    await configure(flow, {"send_exceptions": ["Ann@example.org", "ann@example.org"]})
    assert entry.options["send_exceptions"] == ["ann@example.org"]
    assert entry.options["allow_send"] is False

    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    await configure(flow, {})
    assert entry.options["send_exceptions"] == []
