"""PII redaction applied to every message sent to a CLOUD provider (enforced in AIService).

What it removes: email addresses, phone numbers, URLs (incl. LinkedIn/GitHub profiles), and
caller-supplied identifying terms (the user's own name/email).

Known limitations (documented to users in Settings): it cannot reliably detect other people's
names, employer or client names, project codenames, street addresses or free-text identifiers.
That's why the most sensitive purpose (resume analysis) never goes to cloud providers at all.
"""

from __future__ import annotations

import re

from app.ai.types import Message

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\b(?:https?://|www\.)\S+|\b(?:linkedin\.com|github\.com)/\S+", re.IGNORECASE)
# International-ish phone numbers: optional +, 9-15 digits, allowing up to two separator
# characters between digits (e.g. "+1 (555) 123-4567"). 9+ digits keeps version numbers,
# year ranges ("2019-2024") and grouped numbers ("2,000,000") out.
_PHONE = re.compile(r"(?<![\w/])\+?\(?\d(?:[\s().-]{0,2}\d){8,14}(?![\w/])")


def redact_text(text: str, terms: tuple[str, ...] = ()) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _URL.sub("[link]", text)
    text = _PHONE.sub("[phone]", text)
    for term in sorted({t.strip() for t in terms if len(t.strip()) >= 3}, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(term)}\b", "[name]", text, flags=re.IGNORECASE)
    return text


def redact_messages(messages: list[Message], terms: tuple[str, ...] = ()) -> list[Message]:
    return [m.model_copy(update={"content": redact_text(m.content, terms)}) for m in messages]
