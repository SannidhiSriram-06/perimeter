"""Optional bearer token for the engine. Set PERIMETER_ENGINE_TOKEN to require it on every endpoint except /health."""

import hmac
import os
from typing import Annotated, Optional

from fastapi import Header, HTTPException


def require_engine_token(authorization: Annotated[Optional[str], Header()] = None) -> None:
    expected = os.getenv("PERIMETER_ENGINE_TOKEN", "").strip()
    if not expected:
        return
    given = (authorization or "").removeprefix("Bearer ")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "invalid or missing engine token")
