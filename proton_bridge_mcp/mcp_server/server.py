"""MCP server for Proton Mail via a local Proton Mail Bridge (IMAP/SMTP).

Runs inside the Home Assistant add-on next to Bridge and talks to it on
127.0.0.1. Exposed over streamable HTTP at /mcp, protected by a bearer token.
"""

from __future__ import annotations

import base64
import hmac
import imaplib
import os
import re
import smtplib
import ssl
import time
from contextlib import contextmanager
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from html.parser import HTMLParser

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

# --------------------------------------------------------------------------
# Configuration (set by run.sh from the add-on options)
# --------------------------------------------------------------------------
HOST = "127.0.0.1"
IMAP_PORT = int(os.environ.get("BRIDGE_IMAP_PORT", "1143"))
SMTP_PORT = int(os.environ.get("BRIDGE_SMTP_PORT", "1025"))
USER = os.environ.get("BRIDGE_USER", "")
PASSWORD = os.environ.get("BRIDGE_PASSWORD", "")
FROM_ADDRESS = os.environ.get("FROM_ADDRESS", "") or USER
TOKEN = os.environ.get("MCP_TOKEN", "")
ALLOW_SEND = os.environ.get("ALLOW_SEND", "false").lower() == "true"
ALLOW_MODIFY = os.environ.get("ALLOW_MODIFY", "false").lower() == "true"
LISTEN_PORT = int(os.environ.get("MCP_PORT", "8765"))

MAX_LIST = 100


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _tls() -> ssl.SSLContext:
    # Bridge uses a self-signed certificate on localhost.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def utf7_encode(s: str) -> str:
    """Encode a folder name as IMAP modified UTF-7 (RFC 3501)."""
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
    def repl(m: re.Match) -> str:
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


def _uid(uid: str | int) -> str:
    uid = str(uid).strip()
    if not uid.isdigit():
        raise ValueError(f"Invalid UID: {uid!r}")
    return uid


def _check(typ: str, data, what: str) -> None:
    if typ != "OK":
        raise RuntimeError(f"{what} failed: {data!r}")


@contextmanager
def imap(folder: str | None = None, readonly: bool = True):
    if not USER or not PASSWORD:
        raise RuntimeError(
            "Bridge username/password are not set in the add-on options. "
            "Log in via the add-on panel, run `info`, and copy the values."
        )
    m = imaplib.IMAP4(HOST, IMAP_PORT)
    try:
        m.starttls(ssl_context=_tls())
        m.login(USER, PASSWORD)
        if folder is not None:
            typ, data = m.select(_mailbox(folder), readonly=readonly)
            _check(typ, data, f"Opening folder {folder!r}")
        yield m
    finally:
        try:
            m.logout()
        except Exception:
            pass


_LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')


def _list_folders(m: imaplib.IMAP4) -> list[dict]:
    typ, data = m.list()
    _check(typ, data, "LIST")
    folders = []
    for line in data:
        if not line:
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
    for f in _list_folders(m):
        if "\\Drafts" in f["flags"]:
            return f["name"]
    return "Drafts"


class _HTMLText(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _HTMLText()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except Exception:
        payload = part.get_payload(decode=True) or b""
        content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        return html_to_text(content)
    return content.strip()


def _fetch_items(data) -> list[tuple[str, bytes]]:
    """Turn imaplib FETCH output into (metadata, literal) pairs."""
    items = []
    for i, item in enumerate(data):
        if isinstance(item, tuple):
            meta = item[0].decode(errors="replace")
            nxt = data[i + 1] if i + 1 < len(data) else None
            if isinstance(nxt, bytes):
                meta += nxt.decode(errors="replace")
            items.append((meta, item[1]))
    return items


def _summaries(m: imaplib.IMAP4, uids: list[str]) -> list[dict]:
    if not uids:
        return []
    typ, data = m.uid(
        "FETCH",
        ",".join(uids),
        "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE)])",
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
            raise ValueError("Only one search field may contain non-ASCII characters (e.g. æøå) at a time.")
    if literal:
        args = ["CHARSET", "UTF-8"] + (args or []) + [literal[0]]
        m.literal = literal[1].encode("utf-8")
    if not args:
        args = ["ALL"]
    typ, data = m.uid("SEARCH", *args)
    _check(typ, data, "SEARCH")
    return [u.decode() for u in (data[0] or b"").split()]


def _imap_date(iso: str) -> str:
    return time.strftime("%d-%b-%Y", time.strptime(iso, "%Y-%m-%d"))


def _fetch_full(m: imaplib.IMAP4, uid: str):
    typ, data = m.uid("FETCH", uid, "(UID FLAGS BODY.PEEK[])")
    _check(typ, data, "FETCH")
    items = _fetch_items(data)
    if not items:
        raise ValueError(f"No message with UID {uid} in this folder.")
    meta, raw = items[0]
    return meta, message_from_bytes(raw, policy=policy.default)


def _build(to, subject, body, cc=None, bcc=None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = FROM_ADDRESS
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    domain = FROM_ADDRESS.split("@")[-1] if "@" in FROM_ADDRESS else None
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(body)
    return msg


def _save_draft(msg: EmailMessage) -> dict:
    with imap() as m:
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
        "subject": msg["Subject"],
        "note": "The draft is in Proton Mail's drafts. The user reviews and sends it.",
    }


def _require(flag: bool, option: str) -> None:
    if not flag:
        raise PermissionError(f"Disabled. Turn on '{option}' in the add-on options to allow this.")


# --------------------------------------------------------------------------
# MCP tools
# --------------------------------------------------------------------------
# host="0.0.0.0" so the SDK doesn't restrict the Host header to localhost.
mcp = FastMCP("Proton Mail", host="0.0.0.0", stateless_http=True, json_response=True)


@mcp.tool()
def list_folders() -> list[dict]:
    """List all mail folders and labels (e.g. INBOX, Sent, Drafts, Folders/x, Labels/y)."""
    with imap() as m:
        return _list_folders(m)


@mcp.tool()
def list_messages(folder: str = "INBOX", limit: int = 20, unread_only: bool = False) -> list[dict]:
    """List the newest messages in a folder (newest first). Does not mark anything as read."""
    limit = max(1, min(limit, MAX_LIST))
    with imap(folder) as m:
        uids = _search(m, [("UNSEEN", None)] if unread_only else [])
        return _summaries(m, list(reversed(uids[-limit:])))


@mcp.tool()
def search_messages(
    folder: str = "INBOX",
    sender: str | None = None,
    subject: str | None = None,
    text: str | None = None,
    since: str | None = None,
    before: str | None = None,
    unread_only: bool = False,
    limit: int = 20,
) -> list[dict]:
    """Search a folder. Dates are YYYY-MM-DD. `text` searches headers and body.
    Use folder "All Mail" to search everything. Results are newest first."""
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
    limit = max(1, min(limit, MAX_LIST))
    with imap(folder) as m:
        uids = _search(m, crit)
        return _summaries(m, list(reversed(uids[-limit:])))


@mcp.tool()
def get_message(uid: str, folder: str = "INBOX", max_chars: int = 20000) -> dict:
    """Read one message: headers, plain-text body and attachment names. Does not mark it as read."""
    uid = _uid(uid)
    with imap(folder) as m:
        meta, msg = _fetch_full(m, uid)
    body = _body_text(msg)
    truncated = len(body) > max_chars
    attachments = []
    for att in msg.iter_attachments():
        payload = att.get_payload(decode=True) or b""
        attachments.append(
            {"filename": att.get_filename(), "content_type": att.get_content_type(), "size": len(payload)}
        )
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
        "truncated": truncated,
        "attachments": attachments,
    }


@mcp.tool()
def create_draft(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
) -> dict:
    """Create a new plain-text draft in Proton Mail's Drafts. Nothing is sent;
    the user reviews and sends it. Prefer this over send_email."""
    return _save_draft(_build(to, subject, body, cc, bcc))


@mcp.tool()
def create_reply_draft(uid: str, body: str, folder: str = "INBOX", reply_all: bool = False) -> dict:
    """Create a reply draft to a message (threaded, with the original quoted). Nothing is sent."""
    uid = _uid(uid)
    with imap(folder) as m:
        _, orig = _fetch_full(m, uid)

    own = parseaddr(FROM_ADDRESS)[1].lower()
    reply_to = orig.get("reply-to") or orig.get("from", "")
    to = [a for _, a in getaddresses([str(reply_to)]) if a]
    cc: list[str] = []
    if reply_all:
        others = getaddresses([str(orig.get("to", "")), str(orig.get("cc", ""))])
        cc = [a for _, a in others if a and a.lower() != own and a not in to]

    subj = str(orig.get("subject", ""))
    if not re.match(r"^(re|sv|aw):", subj, re.I):
        subj = "Re: " + subj

    quoted = "\n".join("> " + line for line in _body_text(orig).splitlines())
    full_body = f"{body}\n\nOn {orig.get('date', '')}, {orig.get('from', '')} wrote:\n{quoted}\n"

    msg = _build(to, subj, full_body, cc or None)
    mid = orig.get("message-id")
    if mid:
        msg["In-Reply-To"] = mid
        refs = (str(orig.get("references", "")) + " " + mid).strip()
        msg["References"] = refs
    return _save_draft(msg)


@mcp.tool()
def send_email(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
) -> dict:
    """Send a plain-text email right away. Only works if 'allow_send' is on in the add-on.
    Always confirm recipients and text with the user first."""
    _require(ALLOW_SEND, "allow_send")
    msg = _build(to, subject, body, cc, bcc)
    with smtplib.SMTP(HOST, SMTP_PORT, timeout=60) as s:
        s.starttls(context=_tls())
        s.login(USER, PASSWORD)
        s.send_message(msg)
    return {"status": "sent", "to": msg["To"], "subject": subject}


@mcp.tool()
def mark_read(uid: str, folder: str = "INBOX", read: bool = True) -> dict:
    """Mark a message as read or unread. Requires 'allow_modify'."""
    _require(ALLOW_MODIFY, "allow_modify")
    uid = _uid(uid)
    with imap(folder, readonly=False) as m:
        typ, data = m.uid("STORE", uid, "+FLAGS" if read else "-FLAGS", "(\\Seen)")
        _check(typ, data, "STORE")
    return {"status": "ok", "uid": uid, "read": read}


@mcp.tool()
def move_message(uid: str, target_folder: str, folder: str = "INBOX") -> dict:
    """Move a message to another folder (e.g. Archive, Trash, Folders/x). Requires 'allow_modify'."""
    _require(ALLOW_MODIFY, "allow_modify")
    uid = _uid(uid)
    with imap(folder, readonly=False) as m:
        typ, data = m.uid("MOVE", uid, _mailbox(target_folder))
        _check(typ, data, "MOVE")
    return {"status": "moved", "uid": uid, "to": target_folder}


# --------------------------------------------------------------------------
# HTTP app with bearer-token auth
# --------------------------------------------------------------------------
class BearerAuth:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            got = headers.get(b"authorization", b"").decode(errors="replace")
            if not TOKEN or not hmac.compare_digest(got, f"Bearer {TOKEN}"):
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = BearerAuth(mcp.streamable_http_app())

if __name__ == "__main__":
    print(
        f"[mcp] Listening on :{LISTEN_PORT}/mcp "
        f"(allow_send={ALLOW_SEND}, allow_modify={ALLOW_MODIFY})",
        flush=True,
    )
    uvicorn.run(app, host="0.0.0.0", port=LISTEN_PORT, log_level="warning")
