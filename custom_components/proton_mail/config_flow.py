"""Config and options flow for Proton Mail."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import control, mail
from .agent_instructions import MAX_INSTRUCTIONS_LENGTH, async_get_instructions, async_user_options
from .const import (
    ALL_TOOLS,
    CONF_ALLOW_AGENT_EDIT,
    CONF_ALLOW_MODIFY,
    CONF_ALLOW_SEND,
    CONF_FROM_ADDRESS,
    CONF_IMAP_PORT,
    CONF_INSTRUCTIONS,
    CONF_PAIRING,
    CONF_PIN,
    CONF_RESTORE_PREVIOUS,
    CONF_SEND_EXCEPTIONS,
    CONF_SMTP_PORT,
    CONF_USERS,
    DEFAULT_IMAP_PORT,
    DEFAULT_SMTP_PORT,
    DEFAULT_TOOLS,
    DOMAIN,
)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(
                CONF_IMAP_PORT, default=defaults.get(CONF_IMAP_PORT, DEFAULT_IMAP_PORT)
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            vol.Required(
                CONF_SMTP_PORT, default=defaults.get(CONF_SMTP_PORT, DEFAULT_SMTP_PORT)
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            vol.Required(CONF_PASSWORD): _PASSWORD,
            vol.Required(CONF_PIN, default=defaults.get(CONF_PIN, "")): str,
            vol.Optional(CONF_PAIRING): _PASSWORD,
            vol.Optional("clear_pairing", default=False): bool,
            vol.Optional(CONF_FROM_ADDRESS, default=defaults.get(CONF_FROM_ADDRESS, "")): str,
        }
    )


class ProtonMailConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _async_check(self, user_input: dict[str, Any]) -> str | None:
        user_input[CONF_PIN] = mail.normalize_pin(user_input[CONF_PIN])
        if not re.fullmatch("[0-9a-f]{64}", user_input[CONF_PIN]):
            return "certificate_mismatch"
        if user_input.pop("clear_pairing", False):
            user_input[CONF_PAIRING] = ""
        elif not user_input.get(CONF_PAIRING):
            user_input.pop(CONF_PAIRING, None)
        account = mail.MailAccount(
            pairing=user_input.get(CONF_PAIRING, ""),
            host=user_input[CONF_HOST].strip(),
            imap_port=user_input[CONF_IMAP_PORT],
            smtp_port=user_input[CONF_SMTP_PORT],
            username=user_input[CONF_USERNAME].strip(),
            password=user_input[CONF_PASSWORD],
            pin=user_input[CONF_PIN],
        )
        try:
            await self.hass.async_add_executor_job(mail.verify_login, account)
            if account.pairing:
                try:
                    await self.hass.async_add_executor_job(control.request, account, "version")
                except mail.MailError:
                    return "invalid_pairing"
        except mail.CertificateError:
            return "certificate_mismatch"
        except mail.AuthError:
            return "invalid_auth"
        except mail.MailError:
            return "cannot_connect"
        return None

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        return await self._setup_form("user", user_input)

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        return await self._setup_form("reconfigure", user_input)

    async def async_step_manual(self, user_input=None) -> ConfigFlowResult:
        return await self._setup_form("manual", user_input)

    async def _setup_form(self, step, user_input):
        entry = self._get_reconfigure_entry() if self.source == "reconfigure" else None
        manual = step == "manual"
        errors = {}
        defaults = dict(entry.data) if entry else {}
        if user_input is not None:
            if not manual and user_input.get("manual_setup"):
                return await self.async_step_manual()
            if manual:
                data = dict(user_input)
                defaults = data
            else:
                try:
                    data = await self.hass.async_add_executor_job(
                        control.redeem, user_input.get("setup_code", "")
                    )
                except mail.MailError:
                    errors["base"] = "invalid_setup_code"
            if not errors:
                username = data[CONF_USERNAME].strip()
                if entry and username.casefold() != entry.unique_id:
                    return self.async_abort(reason="unique_id_mismatch")
                if error := await self._async_check(data):
                    errors["base"] = error
                else:
                    await self.async_set_unique_id(username.casefold())
                    data[CONF_USERNAME] = username
                    data[CONF_HOST] = data[CONF_HOST].strip()
                    if entry:
                        self._abort_if_unique_id_mismatch()
                        return self.async_update_reload_and_abort(entry, data_updates=data)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=username, data=data)
        schema = (
            _schema(defaults)
            if manual
            else vol.Schema(
                {
                    vol.Optional("setup_code"): _PASSWORD,
                    vol.Optional("manual_setup", default=False): bool,
                }
            )
        )
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ProtonMailOptionsFlow()


class ProtonMailOptionsFlow(OptionsFlow):
    """Permissions for this account and the shared instructions for AI agents."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        instructions = await async_get_instructions(self.hass)
        errors: dict[str, str] = {}
        if user_input is not None:
            addresses = [a for a in user_input.get(CONF_SEND_EXCEPTIONS, []) if a.strip()]
            exceptions = [mail.normalize_address(a) for a in addresses]
            if None in exceptions:
                errors[CONF_SEND_EXCEPTIONS] = "invalid_address"
        if user_input is not None and not errors:
            try:
                if user_input.get(CONF_RESTORE_PREVIOUS):
                    await instructions.async_restore_previous()
                else:
                    await instructions.async_set(user_input.get(CONF_INSTRUCTIONS, ""))
                if bool(user_input.get(CONF_ALLOW_AGENT_EDIT)) != instructions.allow_agent_edit:
                    await instructions.async_set_allow_agent_edit(
                        bool(user_input.get(CONF_ALLOW_AGENT_EDIT))
                    )
                await instructions.async_set_users(user_input.get(CONF_USERS, []))
            except ValueError:
                errors["base"] = "instructions_invalid"
            else:
                return self.async_create_entry(
                    data={
                        **{
                            f"expose_{name}": user_input.get(
                                f"expose_{name}", name in DEFAULT_TOOLS
                            )
                            for name in ALL_TOOLS
                        },
                        CONF_ALLOW_SEND: user_input.get(CONF_ALLOW_SEND, False),
                        CONF_SEND_EXCEPTIONS: list(dict.fromkeys(exceptions)),
                        CONF_ALLOW_MODIFY: user_input.get(CONF_ALLOW_MODIFY, False),
                    }
                )

        options = self.config_entry.options
        users = await async_user_options(self.hass)
        schema: dict[Any, Any] = {
            vol.Optional(
                CONF_USERS, default=[u for u in instructions.users if u in users]
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value=u, label=name) for u, name in users.items()],
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Optional(CONF_ALLOW_SEND, default=options.get(CONF_ALLOW_SEND, False)): bool,
            # Suggested, not default: an emptied list must save as empty.
            vol.Optional(
                CONF_SEND_EXCEPTIONS,
                description={"suggested_value": options.get(CONF_SEND_EXCEPTIONS, [])},
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, multiple=True)),
            vol.Optional(CONF_ALLOW_MODIFY, default=options.get(CONF_ALLOW_MODIFY, False)): bool,
            vol.Optional(
                CONF_INSTRUCTIONS, description={"suggested_value": instructions.text}
            ): TextSelector(TextSelectorConfig(multiline=True)),
            vol.Optional(CONF_ALLOW_AGENT_EDIT, default=instructions.allow_agent_edit): bool,
        }
        for name in ALL_TOOLS:
            key = f"expose_{name}"
            schema[vol.Optional(key, default=options.get(key, name in DEFAULT_TOOLS))] = bool
        if instructions.history:
            schema[vol.Optional(CONF_RESTORE_PREVIOUS, default=False)] = bool
        data_schema = vol.Schema(schema)
        if user_input is not None:  # After an error, keep what the user typed.
            data_schema = self.add_suggested_values_to_schema(data_schema, user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "max_length": str(MAX_INSTRUCTIONS_LENGTH),
                "last_changed_by": {"agent": "an AI agent", "user": "you"}.get(
                    instructions.updated_by or "", "no one"
                ),
            },
        )
