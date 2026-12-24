"""The IMAP/SMTP helpers, with a fake IMAP connection. Synthetic data."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from custom_components.proton_mail import mail

ACCOUNT = mail.MailAccount("bridge", 2143, 2525, "me@example.com", "pw")

ORIGINAL = (
    b"From: Bob <bob@example.org>\r\n"
    b"To: me@example.com, carol@example.org\r\n"
    b"Subject: =?utf-8?q?Caf=C3=A9_meeting?=\r\n"
    b"Date: Tue, 15 Dec 2026 10:00:00 +0100\r\n"
    b"Message-ID: <abc@example.org>\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n\r\n"
    b"<p>Hello</p><p>Are you free on <b>Thursday</b>?</p><script>x()</script>"
)


class FakeIMAP:
    literal = None

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def response(self, key):
        return key, [b"15"]

    def uid(self, *args):
        self.calls.append(("uid", *args))
        if args[0] == "SEARCH":
            return "OK", [b"3 7 9"]
        if args[0] == "FETCH" and args[1] == "*":
            return "OK", [b"3 (UID 9)"]
        if args[0] == "FETCH" and "BODYSTRUCTURE" in args[2]:
            return "OK", [
                b'1 (UID 7 FLAGS (\\Seen) BODYSTRUCTURE (("TEXT" "HTML" NIL NIL NIL "7BIT" 62 1)'
                b'("APPLICATION" "PDF" NIL NIL NIL "BASE64" 4000000 NIL '
                b'("ATTACHMENT" ("FILENAME" "foo.pdf"))) "MIXED"))'
            ]
        if args[0] == "FETCH" and "<0." in args[2]:
            header, body = ORIGINAL.split(b"\r\n\r\n")
            if "[1.MIME]" in args[2]:
                raw = b"Content-Type: text/html; charset=utf-8"
            elif "[1]" in args[2]:
                raw = body
            else:
                raw = header + b"\r\n\r\n"
            return "OK", [(b"1 (UID 7 BODY[1] {10}", raw), b")"]
        if args[0] == "FETCH":
            return "OK", [
                (
                    b"1 (UID 9 BODY[HEADER.FIELDS (FROM SUBJECT)] {40}",
                    b"From: A <a@example.org>\r\n\r\n",
                ),
                b" FLAGS (\\Flagged))",
                (b"2 (UID 7 FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM SUBJECT)] {40}", ORIGINAL),
                b")",
            ]
        return "OK", [b""]

    def list(self):
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Drafts) "/" "My Drafts"',
            b'(\\HasNoChildren) "/" "Labels/Caf&AOk-"',
        ]

    def append(self, *args):
        self.calls.append(("append", *args))
        return "OK", [b""]


@pytest.fixture
def fake(monkeypatch):
    conn = FakeIMAP()

    @contextmanager
    def _imap(account, folder=None, readonly=True):
        conn.calls.append(("select", folder, readonly))
        yield conn

    monkeypatch.setattr(mail, "imap", _imap)
    return conn


def test_utf7_roundtrip() -> None:
    for name in ["INBOX", "Labels/Café & school", "Sent 📤"]:
        assert mail.utf7_decode(mail.utf7_encode(name)) == name
    assert mail.utf7_encode("Résumé") == "R&AOk-sum&AOk-"


def test_html_to_text_drops_scripts() -> None:
    assert mail.html_to_text("<p>Hello  Erik</p><div>A&amp;B</div><script>x</script>") == (
        "Hello Erik\n\nA&B"
    )


def test_uid_must_be_digits() -> None:
    with pytest.raises(mail.MailError):
        mail.check_uid("5 OR 1")


def test_folders_decode_names(fake) -> None:
    names = [f["name"] for f in mail.list_folders(ACCOUNT)]
    assert names == ["INBOX", "My Drafts", "Labels/Café"]


def test_list_newest_first_with_flags(fake) -> None:
    page = mail.list_messages(ACCOUNT, "INBOX", 2, unread_only=True)
    messages = page["messages"]
    assert page["next_cursor"] == "15:6"
    assert [m["uid"] for m in messages] == ["9", "7"]
    assert messages[0]["flagged"] and messages[0]["unread"]
    assert not messages[1]["unread"]
    assert messages[1]["subject"] == "Café meeting"
    assert ("uid", "SEARCH", "UID 1:9", "UNSEEN") in fake.calls


def test_search_sends_one_non_ascii_value_as_literal(fake) -> None:
    mail.search_messages(ACCOUNT, "INBOX", sender="bob", subject="Café", since="2026-12-01")
    search = next(c for c in fake.calls if c[1] == "SEARCH")
    assert search[1:] == (
        "SEARCH",
        "CHARSET",
        "UTF-8",
        "UID 1:9",
        "SINCE",
        '"01-Dec-2026"',
        "FROM",
        '"bob"',
        "SUBJECT",
    )
    assert fake.literal == "Café".encode()
    mail.search_messages(ACCOUNT, "INBOX", sender="Zoë", subject="Café")
    assert len([c for c in fake.calls if c[1] == "SEARCH"]) == 3
    with pytest.raises(mail.MailError):
        mail.search_messages(ACCOUNT, "INBOX", since="1/12")


def test_get_message_reads_html_without_marking(fake) -> None:
    msg = mail.get_message(ACCOUNT, "INBOX", "7", 1000)
    assert msg["body"] == "Hello\n\nAre you free on Thursday?"
    assert msg["unread"] is False
    assert msg["attachments"][0]["filename"] == "foo.pdf"
    assert not any("PEEK[2" in str(c) or "PEEK[]" in str(c) for c in fake.calls)
    assert ("select", "INBOX", True) in fake.calls


def test_reply_draft_threads_and_quotes(fake) -> None:
    msg = mail.reply_message(ACCOUNT, "INBOX", "7", "Yes, that works.", reply_all=True)
    assert msg["To"] == "bob@example.org"
    assert msg["Cc"] == "carol@example.org"
    assert msg["Subject"] == "Re: Café meeting"
    assert msg["In-Reply-To"] == "<abc@example.org>"
    assert "> Are you free on Thursday?" in msg.get_content()

    result = mail.save_draft(ACCOUNT, msg)
    assert result["folder"] == "My Drafts"
    append = next(c for c in fake.calls if c[0] == "append")
    assert append[1] == '"My Drafts"' and append[2] == "(\\Draft \\Seen)"


def test_build_requires_recipient() -> None:
    with pytest.raises(mail.MailError):
        mail.build_message(ACCOUNT, [], "x", "y")
    msg = mail.build_message(
        mail.MailAccount("h", 1, 2, "me@example.com", "pw", "alias@example.com"),
        ["a@example.org"],
        "S",
        "B",
    )
    assert msg["From"] == "alias@example.com"


def test_build_rejects_header_injection() -> None:
    with pytest.raises(mail.MailError):
        mail.build_message(ACCOUNT, ["a@example.org"], "Hello\r\nBcc: evil@example.org", "B")


def test_imap_errors_become_mail_errors(monkeypatch) -> None:
    class Broken:
        error = mail.imaplib.IMAP4.error

        def __init__(self, *args, **kwargs) -> None:
            pass

        def starttls(self, **kwargs):
            raise TimeoutError("timed out")

        def logout(self):
            pass

    monkeypatch.setattr(mail.imaplib, "IMAP4", Broken)
    with pytest.raises(mail.MailError, match="IMAP error"):
        mail.verify_login(ACCOUNT)


def test_login_failure_is_auth_error(monkeypatch) -> None:
    class Refusing:
        sock = object()
        error = mail.imaplib.IMAP4.error

        def __init__(self, *args, **kwargs) -> None:
            pass

        def starttls(self, **kwargs):
            pass

        def login(self, *args):
            raise self.error("AUTHENTICATIONFAILED")

        def logout(self):
            pass

    monkeypatch.setattr(mail.imaplib, "IMAP4", Refusing)
    monkeypatch.setattr(mail, "_verify_peer", lambda *_: None)
    with pytest.raises(mail.AuthError):
        mail.verify_login(ACCOUNT)


def test_unknown_charset():
    raw = b"Content-Type: text/plain; charset=not-a-charset\r\n\r\nHello"
    assert mail.body_text(mail.message_from_bytes(raw, policy=mail.policy.default)) == "Hello"


def test_invalidated_cursor(fake):
    with pytest.raises(mail.MailError, match="Mailbox changed"):
        mail.list_messages(ACCOUNT, "INBOX", 20, False, "12:500")


def test_missing_uid_never_reports_success(fake):
    fake.uid = lambda *a: ("OK", [None])
    with pytest.raises(mail.MailError):
        mail.move_message(ACCOUNT, "INBOX", "7", "Trash")
    with pytest.raises(mail.MailError):
        mail.mark_read(ACCOUNT, "INBOX", "7", True)


def test_changes_verify_result(fake):
    before = ("OK", [b"1 (UID 7 FLAGS ())"])
    after = ("OK", [b"1 (UID 7 FLAGS (\\Seen))"])
    steps = iter([before, ("OK", []), after, after, ("OK", []), ("OK", [None])])
    fake.uid = lambda *a: next(steps)
    assert mail.mark_read(ACCOUNT, "INBOX", "7", True)["read"]
    assert mail.move_message(ACCOUNT, "INBOX", "7", "Archive")["status"] == "moved"


def test_partial_delivery(monkeypatch):
    from unittest.mock import MagicMock

    server = MagicMock()
    server.__enter__.return_value.send_message.return_value = {"y@example.org": (550, b"no")}
    monkeypatch.setattr(mail, "smtp", lambda account: server)
    msg = mail.build_message(ACCOUNT, ["x@example.org", "y@example.org"], "Subject", "Text")
    result = mail.send(ACCOUNT, msg)
    assert result["status"] == "partially_sent"
    assert result["accepted"] == ["x@example.org"]
    assert result["refused"] == ["y@example.org"]


def test_pin_checked_before_login():
    from unittest.mock import patch

    with patch.object(mail.imaplib, "IMAP4") as conn:
        conn.return_value.sock.getpeercert.return_value = b"unexpected"
        with pytest.raises(mail.CertificateError):
            mail.verify_login(ACCOUNT)
        conn.return_value.login.assert_not_called()
    with patch.object(mail.smtplib, "SMTP") as conn:
        server = conn.return_value.__enter__.return_value
        server.sock.getpeercert.return_value = b"unexpected"
        with pytest.raises(mail.CertificateError), mail.smtp(ACCOUNT):
            pass
        server.login.assert_not_called()


def test_check_recipients_covers_all_headers() -> None:
    allowed = ["ann@example.org", "bob@example.org"]

    def check(to, cc=None, bcc=None):
        mail.check_recipients(mail.build_message(ACCOUNT, to, "S", "B", cc, bcc), allowed)

    check(["Ann <ANN@example.org>"], ["bob@example.org"], ["ann@example.org"])
    for args in (
        (["eve@example.net"],),
        (["ann@example.org", "eve@example.net"],),
        (["ann@example.org"], ["eve@example.net"]),
        (["ann@example.org"], None, ["eve@example.net"]),
        (["ann@example.org, eve@example.net"],),  # two addresses in one argument
        (['"ann@example.org" <eve@example.net>'],),  # allowed address as display name
        (["ann@example.org <eve@example.net>"],),
        (["ann@example.org.example.net"],),
        (["ann+x@example.org"],),
        (["friends: ann@example.org, eve@example.net;"],),
        (["ann"],),
    ):
        with pytest.raises(mail.MailError):
            check(*args)


def test_normalize_address() -> None:
    assert mail.normalize_address(" Ann@Example.org ") == "ann@example.org"
    for bad in (
        "",
        "ann",
        "@example.org",
        "Ann <ann@example.org>",
        "a@b.dk, c@d.dk",
        "\u212aim@b.dk",
    ):
        assert mail.normalize_address(bad) is None
