from __future__ import annotations

import re


AMQP_PASSWORD_RE = re.compile(r"(amqps?://[^:/@\s]+:)[^@\s]+@", re.I)


def safe_error(error: Exception) -> str:
    """Render connection errors without leaking an embedded AMQP password."""
    return AMQP_PASSWORD_RE.sub(r"\1[REDACTED]@", str(error))
