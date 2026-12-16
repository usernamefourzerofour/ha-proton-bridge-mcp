"""Allowlisted add-on calls with a pinned TLS identity separate from mail."""

import hashlib
import hmac
import http.client
import json
import re

from . import mail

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
    conn = http.client.HTTPSConnection(account.host, 9443, context=mail._tls(), timeout=23)
    try:
        conn.connect()
        if not hmac.compare_digest(hashlib.sha256(conn.sock.getpeercert(True)).hexdigest(), pin):
            raise mail.CertificateError("Bridge control certificate mismatch")
        conn.auto_open = False
        conn.request("POST", "/" + path, headers={"Authorization": "Bearer " + token})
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
