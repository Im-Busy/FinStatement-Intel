"""SEC request construction shared by the public-source tools."""

from __future__ import annotations

import os
from urllib.request import Request

SEC_USER_AGENT_ENV = "SEC_USER_AGENT"


def get_sec_user_agent() -> str:
    """Return the configured SEC contact string or fail before any request."""
    user_agent = os.environ.get(SEC_USER_AGENT_ENV, "").strip()
    if not user_agent:
        raise ValueError(
            f"Set {SEC_USER_AGENT_ENV} to an application identifier and contact address."
        )
    return user_agent


def build_sec_request(url: str) -> Request:
    """Build an SEC request with the configured identifying User-Agent."""
    return Request(
        url,
        headers={
            "User-Agent": get_sec_user_agent(),
            "Accept-Encoding": "gzip, deflate",
        },
    )
