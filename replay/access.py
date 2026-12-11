import os
from secrets import compare_digest
from typing import Annotated

from fastapi import Header, HTTPException


def write_mode() -> str:
    if os.getenv("REPLAY_READ_ONLY") == "1":
        return "disabled"
    return "token" if os.getenv("REPLAY_WRITE_TOKEN") else "open"


def require_write_access(authorization: Annotated[str | None, Header()] = None) -> None:
    mode = write_mode()
    if mode == "disabled":
        raise HTTPException(403, "Writes are disabled on this demo.")
    if mode == "token":
        expected = f"Bearer {os.environ['REPLAY_WRITE_TOKEN']}".encode()
        if not compare_digest((authorization or "").encode(), expected):
            raise HTTPException(401, "A write token is required.", headers={"WWW-Authenticate": "Bearer"})
