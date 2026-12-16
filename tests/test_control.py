"""Never send the pairing token to a different TLS server."""

from unittest.mock import patch

import pytest

from custom_components.proton_mail import control, mail


def test_pinned_control():
    account = mail.MailAccount(
        "local", 1, 2, "demo", "synthetic", pairing="a" * 64 + "." + "b" * 64
    )
    with patch.object(control.http.client, "HTTPSConnection") as constructor:
        with pytest.raises(mail.MailError):
            control.request(account, "unknown")
        constructor.assert_not_called()
        client = constructor.return_value
        client.sock.getpeercert.return_value = b"different"
        with pytest.raises(mail.CertificateError):
            control.request(account, "version")
        client.request.assert_not_called()
        client.close.assert_called_once()
