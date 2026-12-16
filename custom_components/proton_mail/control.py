"""Allowlisted add-on calls with a pinned TLS identity separate from mail."""

import hashlib
import hmac
import http.client
import json
import re

from . import mail
from .const import CONF_PAIRING, CONF_PIN, DEFAULT_IMAP_PORT, DEFAULT_SMTP_PORT

PAIRING_PATTERN = r"^[a-f0-9]{64}\.[a-f0-9]{64}$"
PATHS = {
    "version",
    "accounts",
    "updates",
    "all-mail",
    "all-mail/show",
    "all-mail/hide",
    "check",
    "check/status",
    "check/flags",
}


def request(account, path):
    if path not in PATHS or not re.fullmatch(PAIRING_PATTERN, account.pairing):
        raise mail.MailError("Use Integration setup in the Bridge panel to pair first.")
    pin, token = account.pairing.split(".")
    return _post(account.host, pin, path, "Bearer " + token)


def redeem(code: str) -> dict:
    match = re.fullmatch(
        r"PB1\.((?:[a-z0-9]{1,32}-)?proton-bridge)\.([a-f0-9]{64})\.([a-f0-9]{64})",
        code.strip(),
    )
    if not match:
        raise mail.MailError("Invalid setup code")
    host, pin, secret = match.groups()
    result = _post(host, pin, "redeem", "Setup " + secret)
    if not all(
        isinstance(result.get(k), str) and result[k].strip()
        for k in ("username", "password", CONF_PIN)
    ):
        raise mail.MailError("Incomplete setup")
    data = {
        "host": host,
        "imap_port": DEFAULT_IMAP_PORT,
        "smtp_port": DEFAULT_SMTP_PORT,
        "username": result["username"],
        "password": result["password"],
        CONF_PIN: result[CONF_PIN],
    }
    if CONF_PAIRING in result:
        pairing = result[CONF_PAIRING]
        if (
            not isinstance(pairing, str)
            or not re.fullmatch(PAIRING_PATTERN, pairing)
            or not pairing.startswith(pin + ".")
        ):
            raise mail.MailError("Invalid pairing")
        data[CONF_PAIRING] = pairing
    return data


def _post(host, pin, path, authorization):
    conn = http.client.HTTPSConnection(host, 9443, context=mail._tls(), timeout=23)
    try:
        conn.connect()
        if not hmac.compare_digest(hashlib.sha256(conn.sock.getpeercert(True)).hexdigest(), pin):
            raise mail.CertificateError("Bridge control certificate mismatch")
        conn.auto_open = False
        conn.request("POST", "/" + path, headers={"Authorization": authorization})
        response = conn.getresponse()
        if response.status != 200:
            raise mail.MailError(f"Bridge management failed ({response.status})")
        result = json.loads(response.read(65536))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError, http.client.HTTPException) as err:
        raise mail.MailError("Bridge management unavailable") from err
    finally:
        conn.close()
