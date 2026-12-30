"""The negotiation watch's text reader (negotiation/text.py): each kind it reads,
a scan sent to vision, and a failure that is never an empty document."""

from __future__ import annotations

import io
import zipfile
from email.message import EmailMessage

import pytest

from tasks.litigation import extract as litigation
from tasks.negotiation import messages as msgs, text as T
from jobs_testkit import make_pdf


def test_a_pdf_with_a_text_layer_is_read_page_by_page(tmp_path):
    p = tmp_path / "offer.pdf"
    p.write_bytes(
        make_pdf(["Example Mutual offers $15,000 to settle all claims.", "Signed by the adjuster for Example Mutual."])
    )
    text, scanned = T.text_of(p, ".pdf", None)
    assert "offers $15,000" in text and "===== page 2 =====" in text and scanned == 0


def test_a_scanned_page_goes_to_vision(tmp_path):
    p = tmp_path / "scan.pdf"
    p.write_bytes(make_pdf([""]))
    seen = []
    text, scanned = T.text_of(p, ".pdf", lambda png: seen.append(png) or "OCR: offer of $9,000")
    assert scanned == 1 and seen and "offer of $9,000" in text
    with pytest.raises(T.ExtractFailure):
        T.text_of(p, ".pdf", None)


def test_an_eml_carries_headers_and_body(tmp_path):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = "adj@carrier.example", "firm@firm.example", "Offer", "Wed, 7 Oct 2026"
    m.set_content("We offer $12,500.")
    p = tmp_path / "offer.eml"
    p.write_bytes(m.as_bytes())
    text, _ = T.text_of(p, ".eml", None)
    assert "From: adj@carrier.example" in text and "We offer $12,500." in text


def test_a_docx_is_read(tmp_path):
    import docx

    d = docx.Document()
    d.add_paragraph("Our demand is $50,000.")
    buf = io.BytesIO()
    d.save(buf)
    p = tmp_path / "demand.docx"
    p.write_bytes(buf.getvalue())
    assert "Our demand is $50,000." in T.text_of(p, ".docx", None)[0]


def test_an_empty_or_unsupported_file_is_a_failure_never_empty_text(tmp_path):
    empty = tmp_path / "x.pdf"
    empty.write_bytes(b"")
    with pytest.raises(T.ExtractFailure, match="empty_file"):
        T.text_of(empty, ".pdf", None)
    other = tmp_path / "x.xlsx"
    other.write_bytes(b"data")
    with pytest.raises(T.ExtractFailure, match="unsupported"):
        T.text_of(other, ".xlsx", None)


class _FakeMsg:
    """An Outlook container as extract_msg presents it: header values carry
    display names, and a sender saved inside Exchange carries an X500 address."""

    def __init__(self, path, **_kw):
        self.subject = "Offer"
        self.sender = "Pat Paralegal </O=EXCHANGELABS/OU=EXCHANGE ADMINISTRATIVE GROUP (FYDIBOHF23SPDLT)/CN=RECIPIENTS/CN=ab12-pat>"
        self.to = "Jane Adjuster <jadjuster@carrier.example>"
        self.cc = ""
        self.bcc = ""
        self.date = "Wed, 7 Oct 2026 10:00:00 -0700"
        self.body = "Forwarding the carrier's offer of $12,500."
        self.attachments = []

    def close(self):
        pass


def test_an_msg_head_shows_who_sent_it_to_whom_even_from_inside_exchange(tmp_path, monkeypatch):
    # 2026-10-21: the head kept only regex-matched SMTP addresses, so this sender
    # rendered as a blank "From:" and every display name was gone, while the
    # review's first check is exactly who sent the email to whom.
    import sys
    import types

    monkeypatch.setitem(sys.modules, "extract_msg", types.SimpleNamespace(Message=_FakeMsg))
    p = tmp_path / "fwd.msg"
    p.write_bytes(b"not read by the fake")
    text, _ = T.text_of(p, ".msg", None)
    head = dict(line.split(": ", 1) for line in text.split("\n\n", 1)[0].splitlines())
    assert head["From"] == "Pat Paralegal <internal Exchange address>"
    assert head["To"] == "Jane Adjuster <jadjuster@carrier.example>"
    assert "/O=EXCHANGELABS" not in text


def test_the_wall_still_decides_on_addresses_alone(tmp_path, monkeypatch):
    import sys
    import types

    from tasks.demand import pull

    monkeypatch.setitem(sys.modules, "extract_msg", types.SimpleNamespace(Message=_FakeMsg))
    m = pull._open_msg(tmp_path / "x.msg")
    assert m["sender"] == "" and m["recipients"] == ["jadjuster@carrier.example"]


def _letter_with_edges(first: str | None, running: str, footer: str) -> bytes:
    """A made-up Word letter whose letterhead is only in its page header."""
    import docx

    d = docx.Document()
    s = d.sections[0]
    s.header.paragraphs[0].text = running
    s.footer.paragraphs[0].text = footer
    if first is not None:
        s.different_first_page_header_footer = True
        s.first_page_header.paragraphs[0].text = first
    d.add_paragraph("October 8, 2026")
    d.add_paragraph("Sample Mutual offers $18,000.")
    d.add_section()  # its header and footer are the first section's: read once
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_a_word_letters_page_headers_and_footers_are_read_after_the_letter(tmp_path):
    p = tmp_path / "letter.docx"
    p.write_bytes(_letter_with_edges("Sample Mutual\n9 Carrier Way", "Pat Lawyer, March 3, 2025, page 2", "Claims"))
    lines = [x for x in T.text_of(p, ".docx", None)[0].splitlines() if x]
    assert lines == [
        "October 8, 2026", "Sample Mutual offers $18,000.",
        "Sample Mutual", "9 Carrier Way", "Pat Lawyer, March 3, 2025, page 2", "Claims",
    ]  # fmt: skip


def _mail(when: str, *parts: tuple[str, str, bytes, dict[str, str]]) -> bytes:
    from email.message import EmailMessage

    m = EmailMessage()
    m["From"], m["To"], m["Date"], m["Subject"] = "ann@carrier.example", "pat@firm.example", when, "Claim"
    m.set_content("Please see attached.")
    for name, kind, blob, extra in parts:
        main, sub = kind.split("/")
        m.add_attachment(blob, maintype=main, subtype=sub, filename=name)
        for k, v in extra.items():
            list(m.iter_attachments())[-1][k] = v
    return m.as_bytes()


def test_an_attachment_with_no_text_is_named_and_a_signatures_logo_is_not(tmp_path):
    p = tmp_path / "offer.eml"
    big = b"\x89PNG" + b"0" * 30_000
    p.write_bytes(_mail("Mon, 05 Oct 2026 09:00:00 -0700",
                        ("Letter.png", "image/png", big, {}), ("logo.png", "image/png", b"\x89PNG", {}),
                        ("banner.png", "image/png", big, {"Content-ID": "<x>"}),
                        ("Letter.zip", "application/zip", b"PK", {})))  # fmt: skip
    top, *atts = msgs.split(T.text_of(p, ".eml", None)[0], ".eml")
    assert not top.unread and [a.unread for a in atts] == [True, True]


@pytest.mark.parametrize(("zone", "day"), [("America/Los_Angeles", "2026-10-05"), ("", "2026-10-06")])
def test_an_evening_email_is_dated_on_the_firms_own_day_in_either_format(tmp_path, monkeypatch, zone, day):
    """The seat's clock is UTC: an email sent at 7 PM Pacific was dated the next day when saved from Outlook."""
    import sys
    import types
    from datetime import datetime, timezone

    monkeypatch.setenv("HERMES_TIMEZONE", zone)
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setenv("SMD_CUSTOMER_YAML", str(tmp_path / "none.yaml"))
    p = tmp_path / "offer.eml"
    p.write_bytes(_mail("Tue, 06 Oct 2026 02:00:00 +0000"))
    assert msgs.split(T.text_of(p, ".eml", None)[0], ".eml")[0].sent == day

    class Msg(_FakeMsg):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.date = datetime(2026, 10, 6, 2, tzinfo=timezone.utc)

    monkeypatch.setitem(sys.modules, "extract_msg", types.SimpleNamespace(Message=Msg))
    (tmp_path / "x.msg").write_bytes(b"msg")
    assert msgs.split(T.text_of(tmp_path / "x.msg", ".msg", None)[0], ".msg")[0].sent == day


def test_the_readers_are_shown_each_emails_subject_line():
    """The subject is often all that says whose claim an email is about."""
    text = (
        "From: Ann <ann@carrier.example>\nTo: Pat <pat@firm.example>\nDate: Mon, 05 Oct 2026 15:12:00 -0700\n"
        "Subject: Claim EX-0001\n\nWe accept.\n\nFrom: Pat <pat@firm.example>\nSent: Friday, October 2, 2026\n"
        "To: Ann\nSubject: Dana Example\n\nOur demand.\n"
    )
    shown = msgs.render(msgs.split(text, ".eml")).splitlines()
    assert shown[0].endswith("| dated: 2026-10-05 | subject: Claim EX-0001 ===")
    assert any(ln.endswith("| dated: 2026-10-02 | subject: Dana Example ===") for ln in shown)


def _zip(name: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, "x")
    return buf.getvalue()


BROKEN_WORD = {"locked with a password": b"\xd0\xcf\x11\xe0" + b"\0" * 600, "a zip that is no letter": _zip("a.txt"),
               "cut short": _letter_with_edges(None, "Running", "Foot")[:900]}  # fmt: skip


@pytest.mark.parametrize("reader", [T, litigation], ids=["offers", "litigation"])
@pytest.mark.parametrize("why", BROKEN_WORD)
def test_an_email_with_a_word_file_that_will_not_open_keeps_its_own_words(tmp_path, reader, why):
    p = tmp_path / "re claim.eml"
    p.write_bytes(_mail("Wed, 7 Oct 2026 10:00:00 -0700", ("Letter.docx", "application/msword", BROKEN_WORD[why], {})))
    text = reader.text_of(p, ".eml", None)[0]
    assert "Please see attached." in text and "[ATTACHMENT] Letter.docx\n[attachment could not be read: docx_un" in text
    alone = tmp_path / "Offer.docx"
    alone.write_bytes(BROKEN_WORD[why])
    with pytest.raises(T.ExtractFailure, match="docx_unreadable"):
        reader.text_of(alone, ".docx", None)


@pytest.mark.parametrize("reader", [T, litigation], ids=["offers", "litigation"])
@pytest.mark.parametrize("fault", [ModuleNotFoundError("docx"), MemoryError()], ids=["no reader here", "no memory"])
def test_a_fault_of_the_seat_is_never_put_on_the_firms_file(tmp_path, monkeypatch, reader, fault):
    def broken(*_a, **_k):
        raise fault

    p = tmp_path / "offer.eml"
    good = _letter_with_edges(None, "Running", "Foot")
    p.write_bytes(_mail("Wed, 7 Oct 2026 10:00:00 -0700", ("Letter.docx", "application/msword", good, {})))
    monkeypatch.setattr("docx.Document", broken)
    with pytest.raises(type(fault)):
        reader.text_of(p, ".eml", None)


@pytest.mark.parametrize("reader", [T, litigation], ids=["offers", "litigation"])
@pytest.mark.parametrize("charset", ["iso-8859-8-i", "cp-850", "default_charset"])
@pytest.mark.parametrize("kind", ["plain", "html"])
def test_an_email_in_a_character_set_python_does_not_know_is_read(tmp_path, reader, charset, kind):
    p = tmp_path / "offer.eml"
    body = "We offer $12,500 \xe0 titre." if kind == "plain" else "<p>We offer $12,500 \xe0 titre.</p>"
    head = f'From: a@carrier.example\r\nSubject: Offer\r\nContent-Type: text/{kind}; charset="{charset}"\r\n\r\n'
    p.write_bytes(head.encode() + body.encode("latin-1"))
    text = reader.text_of(p, ".eml", None)[0]
    assert "We offer $12,500" in text and "<p>" not in text
