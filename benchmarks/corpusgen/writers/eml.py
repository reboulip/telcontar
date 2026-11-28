"""``.eml``: one message, plain text, UTF-8 body sent as 8bit."""

from __future__ import annotations

from email.message import EmailMessage
from email.policy import SMTP

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers.common import text_lines


def locate(spec: DocSpec) -> list[str]:
    return ["msg=1"] * len(spec.units)


def write(spec: DocSpec) -> bytes:
    headers = spec.email
    if headers is None:
        raise ValueError("an .eml document needs email headers")
    message = EmailMessage(policy=SMTP)
    message["Message-ID"] = headers.message_id
    message["Date"] = headers.date
    message["From"] = headers.sender
    message["To"] = ", ".join(headers.to)
    if headers.cc:
        message["Cc"] = ", ".join(headers.cc)
    message["Subject"] = headers.subject
    body = "\n\n".join(text for text, _ in text_lines(spec, False)) + "\n"
    message.set_content(body, cte="8bit")
    return message.as_bytes()
