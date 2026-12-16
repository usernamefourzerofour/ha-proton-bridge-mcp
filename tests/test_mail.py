"""The IMAP/SMTP helpers, with a fake IMAP connection. Synthetic data."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from custom_components.proton_mail import mail

ACCOUNT = mail.MailAccount("bridge", 2143, 2525, "me@example.com", "pw")

ORIGINAL = (
    b"From: Bob <bob@example.org>\r\n"
    b"To: me@example.com, carol@example.org\r\n"
    b"Subject: =?utf-8?q?Fodboldtr=C3=A6ning?=\r\n"
    b"Date: Tue, 15 Dec 2026 10:00:00 +0100\r\n"
    b"Message-ID: <abc@example.org>\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n\r\n"
    b"<p>Hej</p><p>Kan du <b>torsdag</b>?</p><script>x()</script>"
)


class FakeIMAP:
    literal = None

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def uid(self, *args):
        self.calls.append(("uid", *args))
        if args[0] == "SEARCH":
            return "OK", [b"3 7 9"]
        if args[0] == "FETCH" and "BODY.PEEK[]" in args[2]:
            return "OK", [(b"1 (UID 7 FLAGS (\\Seen) BODY[] {10}", ORIGINAL), b")"]
        if args[0] == "FETCH":
            return "OK", [
                (b"1 (UID 9 BODY[HEADER.FIELDS (FROM SUBJECT)] {40}", b"From: A <a@x.dk>\r\n\r\n"),
                b" FLAGS (\\Flagged))",
                (b"2 (UID 7 FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM SUBJECT)] {40}", ORIGINAL),
                b")",
            ]
        return "OK", [b""]

    def list(self):
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Drafts) "/" "Kladder"',
            b'(\\HasNoChildren) "/" "Labels/B&APg-rn"',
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
    for name in ["INBOX", "Labels/Børn & skole", "Sendt 📤"]:
        assert mail.utf7_decode(mail.utf7_encode(name)) == name
    assert mail.utf7_encode("Entwürfe") == "Entw&APw-rfe"


def test_html_to_text_drops_scripts() -> None:
    assert mail.html_to_text("<p>Hej  Erik</p><div>A&amp;B</div><script>x</script>") == (
        "Hej Erik\n\nA&B"
    )


def test_uid_must_be_digits() -> None:
    with pytest.raises(mail.MailError):
        mail.check_uid("5 OR 1")


def test_folders_decode_names(fake) -> None:
    names = [f["name"] for f in mail.list_folders(ACCOUNT)]
    assert names == ["INBOX", "Kladder", "Labels/Børn"]


def test_list_newest_first_with_flags(fake) -> None:
    messages = mail.list_messages(ACCOUNT, "INBOX", 2, unread_only=True)
    assert [m["uid"] for m in messages] == ["9", "7"]
    assert messages[0]["flagged"] and messages[0]["unread"]
    assert not messages[1]["unread"]
    assert messages[1]["subject"] == "Fodboldtræning"
    assert ("uid", "SEARCH", "UNSEEN") in fake.calls


def test_search_sends_one_non_ascii_value_as_literal(fake) -> None:
    mail.search_messages(ACCOUNT, "INBOX", sender="bob", subject="Børn", since="2026-12-01")
    search = next(c for c in fake.calls if c[1] == "SEARCH")
    assert search[1:] == (
        "SEARCH",
        "CHARSET",
        "UTF-8",
        "SINCE",
        '"01-Dec-2026"',
        "FROM",
        '"bob"',
        "SUBJECT",
    )
    assert fake.literal == "Børn".encode()
    with pytest.raises(mail.MailError):
        mail.search_messages(ACCOUNT, "INBOX", sender="Søren", subject="Børn")
    with pytest.raises(mail.MailError):
        mail.search_messages(ACCOUNT, "INBOX", since="1/12")


def test_get_message_reads_html_without_marking(fake) -> None:
    msg = mail.get_message(ACCOUNT, "INBOX", "7", 1000)
    assert msg["body"] == "Hej\n\nKan du torsdag?"
    assert msg["unread"] is False
    assert ("select", "INBOX", True) in fake.calls


def test_reply_draft_threads_and_quotes(fake) -> None:
    msg = mail.reply_message(ACCOUNT, "INBOX", "7", "Ja, det passer.", reply_all=True)
    assert msg["To"] == "bob@example.org"
    assert msg["Cc"] == "carol@example.org"
    assert msg["Subject"] == "Re: Fodboldtræning"
    assert msg["In-Reply-To"] == "<abc@example.org>"
    assert "> Kan du torsdag?" in msg.get_content()

    result = mail.save_draft(ACCOUNT, msg)
    assert result["folder"] == "Kladder"
    append = next(c for c in fake.calls if c[0] == "append")
    assert append[1] == '"Kladder"' and append[2] == "(\\Draft \\Seen)"


def test_build_requires_recipient() -> None:
    with pytest.raises(mail.MailError):
        mail.build_message(ACCOUNT, [], "x", "y")
    msg = mail.build_message(
        mail.MailAccount("h", 1, 2, "me@example.com", "pw", "alias@example.com"),
        ["a@b.dk"],
        "S",
        "B",
    )
    assert msg["From"] == "alias@example.com"


def test_build_rejects_header_injection() -> None:
    with pytest.raises(mail.MailError):
        mail.build_message(ACCOUNT, ["a@b.dk"], "Hej\r\nBcc: evil@example.org", "B")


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
    with pytest.raises(mail.AuthError):
        mail.verify_login(ACCOUNT)
