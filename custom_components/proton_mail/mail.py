"""Blocking IMAP/SMTP client for Proton Mail Bridge.

Runs in Home Assistant's executor. Bridge listens with STARTTLS and a
self-signed certificate; the add-on relays it on the internal network.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import imaplib
import re
import smtplib
import ssl
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from html.parser import HTMLParser
from typing import Any

from imapclient.exceptions import IMAPClientError
from imapclient.response_parser import parse_fetch_response

MAX_LIST = 100
TIMEOUT = 30


class MailError(Exception):
    """An error the agent or the user should see as text."""


class AuthError(MailError):
    """Bridge refused the username or Bridge password."""


@dataclass(frozen=True)
class MailAccount:
    host: str
    imap_port: int
    smtp_port: int
    username: str
    password: str = field(repr=False)
    from_address: str = ""
    pin: str = ""
    pairing: str = field(default="", repr=False)

    @property
    def sender(self) -> str:
        return self.from_address or self.username


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _tls() -> ssl.SSLContext:
    # Bridge uses a self-signed certificate. All callers pin DER before auth.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class CertificateError(MailError):
    """No credentials may be sent until the peer has been verified."""


def normalize_pin(value: str) -> str:
    return value.replace(":", "").strip().lower()


def _verify_peer(sock, account: MailAccount) -> None:
    pin = normalize_pin(account.pin)
    cert = sock.getpeercert(binary_form=True) if sock else None
    if (
        not cert
        or not re.fullmatch("[0-9a-f]{64}", pin)
        or not hmac.compare_digest(hashlib.sha256(cert).hexdigest(), pin)
    ):
        raise CertificateError("Check Bridge certificate SHA-256 and reconfigure Proton Mail.")


def utf7_encode(s: str) -> str:
    """Folder name to IMAP modified UTF-7 (RFC 3501)."""
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            raw = "".join(buf).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode().rstrip("=").replace("/", ",") + "-")
            buf.clear()

    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def utf7_decode(s: str) -> str:
    def repl(m: re.Match[str]) -> str:
        part = m.group(1)
        if part == "":
            return "&"
        part = part.replace(",", "/")
        part += "=" * (-len(part) % 4)
        return base64.b64decode(part).decode("utf-16-be")

    return re.sub(r"&([^-]*)-", repl, s)


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _mailbox(folder: str) -> str:
    return _quote(utf7_encode(folder))


def check_uid(uid: str | int) -> str:
    uid = str(uid).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,9}", uid) or int(uid) > 4294967295:
        raise MailError(f"Invalid UID: {uid!r}")
    return uid


def _check(typ: str, data: Any, what: str) -> None:
    if typ != "OK":
        raise MailError(f"{what} failed: {data!r}")


@contextmanager
def imap(
    account: MailAccount, folder: str | None = None, readonly: bool = True
) -> Iterator[imaplib.IMAP4]:
    try:
        m = imaplib.IMAP4(account.host, account.imap_port, timeout=TIMEOUT)
    except (OSError, imaplib.IMAP4.error) as err:
        raise MailError(
            f"Cannot reach Proton Mail Bridge at {account.host}:{account.imap_port}: {err}"
        ) from err
    try:
        # Verify the exact certificate before disclosing the password.
        m.starttls(ssl_context=_tls())
        _verify_peer(m.sock, account)
        try:
            m.login(account.username, account.password)
        except imaplib.IMAP4.error as err:
            raise AuthError(f"Bridge login failed: {err}") from err
        if folder is not None:
            typ, data = m.select(_mailbox(folder), readonly=readonly)
            _check(typ, data, f"Opening folder {folder!r}")
        yield m
    except MailError:
        raise
    except (imaplib.IMAP4.error, OSError, ValueError) as err:
        # Protocol errors, timeouts, TLS problems and CR/LF in arguments.
        raise MailError(f"IMAP error: {err}") from err
    finally:
        with suppress(Exception):
            m.logout()


def verify_login(account: MailAccount) -> None:
    """Raise MailError if Bridge can't be reached or the login fails."""
    with imap(account):
        pass
    with smtp(account):
        pass


_LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')


def _list(m: imaplib.IMAP4) -> list[dict[str, Any]]:
    typ, data = m.list()
    _check(typ, data, "LIST")
    folders = []
    for line in data:
        if not isinstance(line, bytes):
            continue
        mt = _LIST_RE.match(line.decode(errors="replace"))
        if not mt:
            continue
        name = mt.group("name").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        folders.append({"name": utf7_decode(name), "flags": mt.group("flags").split()})
    return folders


def _drafts_folder(m: imaplib.IMAP4) -> str:
    for folder in _list(m):
        if "\\Drafts" in folder["flags"]:
            return folder["name"]
    return "Drafts"


class _HTMLText(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _HTMLText()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def body_text(msg: Any) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except Exception:  # noqa: BLE001
        payload = part.get_payload(decode=True) or b""
        try:
            content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except (LookupError, ValueError):
            content = payload.decode("utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        return html_to_text(content)
    return content.strip()


def _fetch_items(data: list[Any]) -> list[tuple[str, bytes]]:
    items = []
    for i, item in enumerate(data):
        if isinstance(item, tuple):
            meta = item[0].decode(errors="replace")
            nxt = data[i + 1] if i + 1 < len(data) else None
            if isinstance(nxt, bytes):
                meta += nxt.decode(errors="replace")
            items.append((meta, item[1]))
    return items


def _summaries(m: imaplib.IMAP4, uids: list[str]) -> list[dict[str, Any]]:
    if not uids:
        return []
    typ, data = m.uid(
        "FETCH", ",".join(uids), "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE)])"
    )
    _check(typ, data, "FETCH")
    by_uid = {}
    for meta, raw in _fetch_items(data):
        um = re.search(r"UID (\d+)", meta)
        if not um:
            continue
        fm = re.search(r"FLAGS \(([^)]*)\)", meta)
        flags = fm.group(1).split() if fm else []
        h = message_from_bytes(raw, policy=policy.default)
        by_uid[um.group(1)] = {
            "uid": um.group(1),
            "from": str(h.get("from", "")),
            "to": str(h.get("to", "")),
            "subject": str(h.get("subject", "")),
            "date": str(h.get("date", "")),
            "unread": "\\Seen" not in flags,
            "flagged": "\\Flagged" in flags,
        }
    return [by_uid[u] for u in uids if u in by_uid]


def _search(m: imaplib.IMAP4, criteria: list[tuple[str, str | None]]) -> list[str]:
    """IMAP literals are sent last. Intersect additional UTF-8 filters locally."""
    extra = []

    args: list[str] = []
    literal: tuple[str, str] | None = None
    for key, value in criteria:
        if value is None:
            args.append(key)
        elif value.isascii():
            args += [key, _quote(value)]
        elif literal is None:
            literal = (key, value)
        else:
            extra.append((key, value))
    if literal:
        args = ["CHARSET", "UTF-8", *args, literal[0]]
        m.literal = literal[1].encode("utf-8")
    if not args:
        args = ["ALL"]
    typ, data = m.uid("SEARCH", *args)
    _check(typ, data, "SEARCH")
    matches = {check_uid(u.decode()) for u in (data[0] or b"").split()}
    for condition in extra:
        if not matches:
            break
        matches.intersection_update(_search(m, [criteria[0], condition]))
    return sorted(matches, key=int, reverse=True)


def _imap_date(iso: str) -> str:
    try:
        return time.strftime("%d-%b-%Y", time.strptime(iso, "%Y-%m-%d"))
    except ValueError as err:
        raise MailError(f"Dates must be YYYY-MM-DD, got {iso!r}") from err


def _params(values):
    values = values or ()
    return {k.lower(): v for k, v in zip(values[::2], values[1::2], strict=True)}


def _parts(node, path=""):
    if node.is_multipart:
        for index, child in enumerate(node[0], 1):
            yield from _parts(child, f"{path}.{index}" if path else str(index))
        return
    kind = (node[0] + b"/" + node[1]).decode("ascii").lower()
    params = _params(node[2])
    offset = {"message/rfc822": 11}.get(kind, 9 if kind.startswith("text/") else 8)
    disp = node[offset] if len(node) > offset else None
    filename = (_params(disp[1]).get(b"filename") if disp else None) or params.get(b"name")
    attached = bool(filename or (disp and disp[0].lower() == b"attachment"))
    yield path or "1", kind, node[6], filename, attached


def _section(m, uid, section, limit):
    typ, data = m.uid("FETCH", uid, f"(UID BODY.PEEK[{section}]<0.{limit}>)")
    _check(typ, data, "FETCH")
    for meta, raw in _fetch_items(data):
        if re.search(rf"\bUID {uid}\b", meta):
            return raw
    raise MailError("Message section unavailable")


def _fetch_text(m, uid):
    typ, data = m.uid("FETCH", uid, "(UID FLAGS BODYSTRUCTURE)")
    _check(typ, data, "FETCH")
    try:
        info = parse_fetch_response(data)[int(uid)]
        parts = list(_parts(info[b"BODYSTRUCTURE"]))
    except (
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        IMAPClientError,
        RecursionError,
    ) as err:
        raise MailError("Message missing or invalid MIME structure") from err
    attachments = []
    bodies = {}
    for path, kind, size, filename, attached in parts:
        if kind in ("text/plain", "text/html") and not attached:
            bodies.setdefault(kind, (path, size))
        else:
            attachments.append(
                {
                    "filename": filename.decode(errors="replace") if filename else None,
                    "content_type": kind,
                    "encoded_size": size,
                }
            )
    headers = _section(
        m,
        uid,
        "HEADER.FIELDS (FROM TO CC DATE SUBJECT REPLY-TO MESSAGE-ID REFERENCES IN-REPLY-TO)",
        65536,
    )
    msg = message_from_bytes(headers, policy=policy.default)
    text = ""
    clipped = False
    if bodies:
        path, size = bodies.get("text/plain") or bodies["text/html"]
        mime = _section(m, uid, path + ".MIME", 16384)
        raw = _section(m, uid, path, 1048576)
        clipped = size > len(raw)
        text = body_text(
            message_from_bytes(mime.rstrip(b"\r\n") + b"\r\n\r\n" + raw, policy=policy.default)
        )
    return (
        msg,
        text,
        attachments,
        b"\\seen" not in [f.lower() for f in info.get(b"FLAGS", ())],
        clipped,
    )


_ADDRESS_RE = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")


def normalize_address(address: str) -> str | None:
    """A plain ASCII address in lower case, or None if it isn't one.

    ASCII only, so a look-alike character can never match an allowed address.
    """
    address = address.strip()
    if not address.isascii() or not _ADDRESS_RE.fullmatch(address.lower()):
        return None
    return address.lower()


def check_recipients(msg: EmailMessage, allowed: Collection[str]) -> None:
    """Raise MailError unless every To, Cc and Bcc address is in ``allowed``.

    Reads the finished headers instead of the tool arguments. Both the parser
    smtplib uses for the envelope and the header's own must agree.
    """
    headers = [msg[key] for key in ("To", "Cc", "Bcc") if msg[key] is not None]
    found = {addr for _, addr in getaddresses([str(h) for h in headers])}
    found |= {a.addr_spec for h in headers for a in h.addresses}
    refused = sorted(a for a in found if normalize_address(a) not in allowed)
    if refused or not found:
        raise MailError(
            "Nothing was sent. The user only allows sending to chosen addresses, not to: "
            + ", ".join(a or "(invalid address)" for a in refused)
            + ". Create a draft instead."
        )


def build_message(
    account: MailAccount,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
) -> EmailMessage:
    if not to:
        raise MailError("At least one recipient is required.")
    try:
        return _build_message(account, to, subject, body, cc, bcc)
    except (ValueError, TypeError) as err:
        # E.g. a line break in the subject or an address that can't be parsed.
        raise MailError(f"Invalid message: {err}") from err


def _build_message(
    account: MailAccount,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None,
    bcc: list[str] | None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = account.sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    domain = account.sender.split("@")[-1] if "@" in account.sender else None
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(body)
    return msg


# --------------------------------------------------------------------------
# Operations used by the tools
# --------------------------------------------------------------------------
def list_folders(account: MailAccount) -> list[dict[str, Any]]:
    with imap(account) as m:
        return _list(m)


def _page(m, folder, criteria, limit, cursor):
    # Bound SEARCH responses even on very large mailboxes. A cursor includes
    # UIDVALIDITY so a resync cannot silently reuse the previous UID space.
    validity = (m.response("UIDVALIDITY")[1][0] or b"0").decode()
    if cursor:
        epoch, _, upper = cursor.partition(":")
        if epoch != validity:
            raise MailError("Mailbox changed. Restart the search.")
        high = int(check_uid(upper))
    else:
        typ, data = m.uid("FETCH", "*", "(UID)")
        _check(typ, data, "Last UID")
        high = max(
            (
                int(match[1])
                for item in data
                if isinstance(item, bytes)
                if (match := re.search(rb"\bUID (\d+)", item))
            ),
            default=0,
        )
    found = []
    for _ in range(12):
        if not high:
            break
        low = max(1, high - 4095)
        ids = _search(m, [(f"UID {low}:{high}", None), *criteria])
        found.extend(ids)
        high = low - 1
        if len(found) > limit:
            high = int(found[limit - 1]) - 1
            break
        if len(found) == limit:
            break
    return {
        "folder": folder,
        "messages": _summaries(m, found[:limit]),
        "next_cursor": f"{validity}:{high}" if high else None,
    }


def list_messages(account, folder, limit, unread_only, cursor=None):
    with imap(account, folder) as m:
        return _page(m, folder, [("UNSEEN", None)] if unread_only else [], limit, cursor)


def search_messages(
    account: MailAccount,
    folder: str,
    *,
    sender: str | None = None,
    subject: str | None = None,
    text: str | None = None,
    since: str | None = None,
    before: str | None = None,
    unread_only: bool = False,
    limit: int = 20,
    cursor: str | None = None,
) -> dict[str, Any]:
    crit: list[tuple[str, str | None]] = []
    if unread_only:
        crit.append(("UNSEEN", None))
    if since:
        crit.append(("SINCE", _imap_date(since)))
    if before:
        crit.append(("BEFORE", _imap_date(before)))
    if sender:
        crit.append(("FROM", sender))
    if subject:
        crit.append(("SUBJECT", subject))
    if text:
        crit.append(("TEXT", text))
    with imap(account, folder) as m:
        return _page(m, folder, crit, limit, cursor)


def get_message(account: MailAccount, folder: str, uid: str, max_chars: int) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder) as m:
        msg, body, attachments, unread, clipped = _fetch_text(m, uid)
    return {
        "uid": uid,
        "folder": folder,
        "from": str(msg.get("from", "")),
        "to": str(msg.get("to", "")),
        "cc": str(msg.get("cc", "")),
        "reply_to": str(msg.get("reply-to", "")),
        "subject": str(msg.get("subject", "")),
        "date": str(msg.get("date", "")),
        "unread": unread,
        "body": body[:max_chars],
        "truncated": clipped or len(body) > max_chars,
        "attachments": attachments,
    }


def save_draft(account: MailAccount, msg: EmailMessage) -> dict[str, Any]:
    with imap(account) as m:
        drafts = _drafts_folder(m)
        typ, data = m.append(
            _mailbox(drafts),
            "(\\Draft \\Seen)",
            imaplib.Time2Internaldate(time.time()),
            msg.as_bytes(),
        )
        _check(typ, data, "Saving draft")
    return {
        "status": "draft_created",
        "folder": drafts,
        "to": msg["To"],
        "cc": msg["Cc"],
        "subject": msg["Subject"],
        "note": "The draft is in Proton Mail's drafts. Nothing was sent; the user sends it.",
    }


def reply_message(
    account: MailAccount, folder: str, uid: str, body: str, reply_all: bool
) -> EmailMessage:
    uid = check_uid(uid)
    with imap(account, folder) as m:
        orig, original, _, _, clipped = _fetch_text(m, uid)
        if clipped:
            original += "\n[quotation truncated]"

    own = parseaddr(account.sender)[1].lower()
    reply_to = orig.get("reply-to") or orig.get("from", "")
    to = [a for _, a in getaddresses([str(reply_to)]) if a]
    cc: list[str] = []
    if reply_all:
        others = getaddresses([str(orig.get("to", "")), str(orig.get("cc", ""))])
        seen = {a.lower() for a in to} | {own}
        for _, a in others:
            if a and a.lower() not in seen:
                seen.add(a.lower())
                cc.append(a)

    subject = str(orig.get("subject", ""))
    if not re.match(r"^(re|sv|aw):", subject, re.IGNORECASE):
        subject = "Re: " + subject

    quoted = "\n".join("> " + line for line in original.splitlines())
    full = f"{body}\n\nOn {orig.get('date', '')}, {orig.get('from', '')} wrote:\n{quoted}\n"
    msg = build_message(account, to, subject, full, cc or None)
    if mid := str(orig.get("message-id", "")).strip():
        refs = str(orig.get("references", "") or orig.get("in-reply-to", ""))
        msg["In-Reply-To"] = mid
        msg["References"] = f"{refs} {mid}".strip()
    return msg


@contextmanager
def smtp(account: MailAccount):
    try:
        with smtplib.SMTP(account.host, account.smtp_port, timeout=TIMEOUT) as client:
            client.starttls(context=_tls())
            _verify_peer(client.sock, account)
            client.login(account.username, account.password)
            yield client
    except smtplib.SMTPAuthenticationError as err:
        raise AuthError("SMTP authentication failed") from err
    except (OSError, smtplib.SMTPException) as err:
        raise MailError("SMTP error. Check Sent before retrying any delivery.") from err


def send(account: MailAccount, msg: EmailMessage) -> dict[str, Any]:
    with smtp(account) as client:
        try:
            refused = client.send_message(msg)
        except smtplib.SMTPRecipientsRefused as err:
            refused = err.recipients
    recipients = [
        addr for _, addr in getaddresses([str(msg[k]) for k in ("To", "Cc", "Bcc") if msg[k]])
    ]
    accepted = [a for a in recipients if a not in refused]
    return {
        "status": ("partially_sent" if accepted else "rejected") if refused else "sent",
        "accepted": accepted,
        "refused": list(refused),
        "to": msg["To"],
        "cc": msg["Cc"],
        "subject": msg["Subject"],
    }


def _flags(m, uid):
    typ, data = m.uid("FETCH", uid, "(UID FLAGS)")
    _check(typ, data, "Checking message")
    for item in data:
        if isinstance(item, bytes) and re.search(rb"\bUID " + uid.encode() + rb"\b", item):
            match = re.search(rb"FLAGS \(([^)]*)\)", item, re.I)
            if match:
                return match[1].lower().split()
            raise MailError("Missing flags in server response")
    return None


def _require_message(m, uid):
    if _flags(m, uid) is None:
        raise MailError("Message no longer exists in this folder")


def mark_read(account: MailAccount, folder: str, uid: str, read: bool) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder, readonly=False) as m:
        _require_message(m, uid)
        typ, data = m.uid("STORE", uid, "+FLAGS" if read else "-FLAGS", "(\\Seen)")
        _check(typ, data, "STORE")
        flags = _flags(m, uid)
        if flags is None or (b"\\seen" in flags) != read:
            raise MailError("Read status could not be verified")
    return {"status": "ok", "uid": uid, "read": read}


def move_message(account: MailAccount, folder: str, uid: str, target: str) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder, readonly=False) as m:
        _require_message(m, uid)
        typ, data = m.uid("MOVE", uid, _mailbox(target))
        _check(typ, data, "MOVE")
        if _flags(m, uid) is not None:
            raise MailError("Move could not be verified")
    return {"status": "moved", "uid": uid, "from": folder, "to": target}


def health(account):
    result = {"imap_available": False, "smtp_available": False, "version": None}
    try:
        with imap(account) as m:
            result["imap_available"] = True
            if "ID" in m.capabilities:
                with suppress(imaplib.IMAP4.error, ValueError, TypeError, IndexError):
                    typ, data = m._simple_command("ID", "NIL")
                    typ, data = m._untagged_response(typ, data, "ID")
                    if typ == "OK" and data and isinstance(data[0], bytes):
                        match = re.search(rb'"version"\s+"([a-z0-9.+_-]{1,60})"', data[0], re.I)
                        if match:
                            result["version"] = match[1].decode()
    except MailError as err:
        result["last_error"] = "IMAP " + type(err).__name__
    try:
        with smtp(account):
            result["smtp_available"] = True
    except MailError as err:
        result["last_error"] = "SMTP " + type(err).__name__
    if account.pairing:
        from . import control

        try:
            result["version"] = control.request(account, "version")["version"]
        except (MailError, KeyError):
            result["last_error"] = "Management unavailable"
    result["connected"] = result["imap_available"] and result["smtp_available"]
    return result
