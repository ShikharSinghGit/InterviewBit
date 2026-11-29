"""Outgoing email behind a small interface. No provider is integrated (no cost).

- console (default): logs the message, including links, to the server log: DEV ONLY.
- smtp: any SMTP relay you configure later via env (host/port/user/password/from); STARTTLS.
- memory: captures messages (tests).
"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    text: str


class EmailSender(Protocol):
    name: str

    async def send(self, message: OutgoingEmail) -> None: ...


class ConsoleEmailSender:
    name = "console"

    async def send(self, message: OutgoingEmail) -> None:
        log.info("email.console", to=message.to, subject=message.subject, body=message.text)


@dataclass
class MemoryEmailSender:
    name: str = "memory"
    sent: list[OutgoingEmail] = field(default_factory=list)

    async def send(self, message: OutgoingEmail) -> None:
        self.sent.append(message)


class SmtpEmailSender:
    name = "smtp"

    def __init__(
        self,
        host: str,
        port: int,
        *,
        username: str | None,
        password: str | None,
        sender: str,
        starttls: bool = True,
        timeout_s: float = 15,
    ) -> None:
        self.host, self.port, self.username, self.password = host, port, username, password
        self.sender, self.starttls, self.timeout_s = sender, starttls, timeout_s

    def _send_sync(self, message: OutgoingEmail) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, message.to, message.subject
        msg.set_content(message.text)
        with smtplib.SMTP(self.host, self.port, timeout=self.timeout_s) as smtp:
            if self.starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self.username and self.password:
                smtp.login(self.username, self.password)
            smtp.send_message(msg)

    async def send(self, message: OutgoingEmail) -> None:
        await asyncio.to_thread(self._send_sync, message)


def build_email_sender(
    provider: str,
    *,
    host: str | None = None,
    port: int = 587,
    username: str | None = None,
    password: str | None = None,
    sender: str = "InterviewReady <no-reply@localhost>",
    starttls: bool = True,
) -> EmailSender:
    if provider == "console":
        return ConsoleEmailSender()
    if provider == "smtp":
        if not host:
            raise ValueError("EMAIL_PROVIDER=smtp needs SMTP_HOST")
        return SmtpEmailSender(
            host, port, username=username, password=password, sender=sender, starttls=starttls
        )
    raise ValueError(f"Unknown EMAIL_PROVIDER {provider!r} (expected console | smtp)")
