"""Blocking IMAP/SMTP client for Proton Mail Bridge.

Runs in Home Assistant's executor. Bridge listens with STARTTLS and a
self-signed certificate; the add-on relays it on the internal network.
"""

from __future__ import annotations

import base64
import imaplib
import re
import smtplib
import ssl
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from html.parser import HTMLParser
from typing import Any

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
    password: str
    from_address: str = ""

    @property
    def sender(self) -> str:
        return self.from_address or self.username


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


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
    if not uid.isdigit():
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
    except OSError as err:
        raise MailError(
            f"Cannot reach Proton Mail Bridge at {account.host}:{account.imap_port}: {err}"
        ) from err
    try:
        m.starttls(ssl_context=_tls())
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
        content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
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
    """UID SEARCH. At most one value may contain non-ASCII (sent as a literal)."""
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
            raise MailError("Only one search field may contain non-ASCII characters (æøå).")
    if literal:
        args = ["CHARSET", "UTF-8", *args, literal[0]]
        m.literal = literal[1].encode("utf-8")
    if not args:
        args = ["ALL"]
    typ, data = m.uid("SEARCH", *args)
    _check(typ, data, "SEARCH")
    return [u.decode() for u in (data[0] or b"").split()]


def _imap_date(iso: str) -> str:
    try:
        return time.strftime("%d-%b-%Y", time.strptime(iso, "%Y-%m-%d"))
    except ValueError as err:
        raise MailError(f"Dates must be YYYY-MM-DD, got {iso!r}") from err


def _fetch_full(m: imaplib.IMAP4, uid: str) -> tuple[str, Any]:
    typ, data = m.uid("FETCH", uid, "(UID FLAGS BODY.PEEK[])")
    _check(typ, data, "FETCH")
    items = _fetch_items(data)
    if not items:
        raise MailError(f"No message with UID {uid} in this folder.")
    meta, raw = items[0]
    return meta, message_from_bytes(raw, policy=policy.default)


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


def list_messages(
    account: MailAccount, folder: str, limit: int, unread_only: bool
) -> list[dict[str, Any]]:
    with imap(account, folder) as m:
        uids = _search(m, [("UNSEEN", None)] if unread_only else [])
        return _summaries(m, list(reversed(uids[-limit:])))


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
) -> list[dict[str, Any]]:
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
        uids = _search(m, crit)
        return _summaries(m, list(reversed(uids[-limit:])))


def get_message(account: MailAccount, folder: str, uid: str, max_chars: int) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder) as m:
        meta, msg = _fetch_full(m, uid)
    body = body_text(msg)
    attachments = [
        {
            "filename": att.get_filename(),
            "content_type": att.get_content_type(),
            "size": len(att.get_payload(decode=True) or b""),
        }
        for att in msg.iter_attachments()
    ]
    return {
        "uid": uid,
        "folder": folder,
        "from": str(msg.get("from", "")),
        "to": str(msg.get("to", "")),
        "cc": str(msg.get("cc", "")),
        "reply_to": str(msg.get("reply-to", "")),
        "subject": str(msg.get("subject", "")),
        "date": str(msg.get("date", "")),
        "unread": "\\Seen" not in meta,
        "body": body[:max_chars],
        "truncated": len(body) > max_chars,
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
        _, orig = _fetch_full(m, uid)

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

    quoted = "\n".join("> " + line for line in body_text(orig).splitlines())
    full = f"{body}\n\nOn {orig.get('date', '')}, {orig.get('from', '')} wrote:\n{quoted}\n"
    msg = build_message(account, to, subject, full, cc or None)
    if mid := str(orig.get("message-id", "")).strip():
        refs = str(orig.get("references", "") or orig.get("in-reply-to", ""))
        msg["In-Reply-To"] = mid
        msg["References"] = f"{refs} {mid}".strip()
    return msg


def send(account: MailAccount, msg: EmailMessage) -> dict[str, Any]:
    try:
        with smtplib.SMTP(account.host, account.smtp_port, timeout=60) as s:
            s.starttls(context=_tls())
            s.login(account.username, account.password)
            s.send_message(msg)
    except (OSError, smtplib.SMTPException) as err:
        raise MailError(f"Sending failed: {err}") from err
    return {"status": "sent", "to": msg["To"], "cc": msg["Cc"], "subject": msg["Subject"]}


def mark_read(account: MailAccount, folder: str, uid: str, read: bool) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder, readonly=False) as m:
        typ, data = m.uid("STORE", uid, "+FLAGS" if read else "-FLAGS", "(\\Seen)")
        _check(typ, data, "STORE")
    return {"status": "ok", "uid": uid, "read": read}


def move_message(account: MailAccount, folder: str, uid: str, target: str) -> dict[str, Any]:
    uid = check_uid(uid)
    with imap(account, folder, readonly=False) as m:
        typ, data = m.uid("MOVE", uid, _mailbox(target))
        _check(typ, data, "MOVE")
    return {"status": "moved", "uid": uid, "from": folder, "to": target}
