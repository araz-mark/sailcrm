"""Service-JWT HTTP calls. Tests inject a transport and do not open a socket."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from backend.libs.auth.service_auth import create_service_token

Transport = Callable[..., Awaitable["ServiceResponse"]]


@dataclass(frozen=True)
class ServiceResponse:
    """Status and JSON body from one internal service call."""

    status_code: int
    body: dict[str, Any]


async def request_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    target: str,
    scopes: list[str],
    timeout: float = 10.0,
    transport: Transport | None = None,
) -> ServiceResponse:
    """POST or GET JSON with a short-lived service token."""
    if transport is not None:
        return await transport(method, url, body, params)
    token = create_service_token(caller="chatbot", target=target, scopes=scopes)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.request(
            method,
            url,
            json=body,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
        )
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {"items": payload}
    return ServiceResponse(status_code=response.status_code, body=payload)
