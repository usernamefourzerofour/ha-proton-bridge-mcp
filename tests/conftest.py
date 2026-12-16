"""Shared fixtures. All test data is synthetic."""

from __future__ import annotations

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME

from custom_components.proton_mail.const import CONF_IMAP_PORT, CONF_SMTP_PORT

ENTRY_DATA = {
    CONF_HOST: "local-proton-bridge",
    CONF_IMAP_PORT: 2143,
    CONF_SMTP_PORT: 2525,
    CONF_USERNAME: "test@example.com",
    CONF_PASSWORD: "bridge-pass",
    "certificate_sha256": "a" * 64,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
