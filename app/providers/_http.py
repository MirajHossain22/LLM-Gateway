from __future__ import annotations

import httpx

from .base import ProviderError


def map_httpx_error(exc: Exception) -> ProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(f"upstream timeout ({type(exc).__name__})", retryable=True, reason="timeout")
    return ProviderError(f"upstream connection error ({type(exc).__name__})", retryable=True, reason="connection")
