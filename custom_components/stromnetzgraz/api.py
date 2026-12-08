"""Minimal async client for the Stromnetz Graz web-portal API (no Home Assistant imports)."""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timezone
from typing import Any

import aiohttp

from .const import API_URL


class SNGrazError(Exception):
    """Generic API error."""


class SNGrazAuthError(SNGrazError):
    """Login rejected."""


def _jwt_expiry(token: str) -> float:
    """Expiry (unix time) from a JWT without verifying it; 0 if unknown."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return float(json.loads(base64.urlsafe_b64decode(payload)).get("exp", 0))
    except (IndexError, ValueError, TypeError):
        return 0.0


class SNGrazApi:
    """Read-only access to installations, metadata and readings."""

    def __init__(self, session: aiohttp.ClientSession, username: str, password: str) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._token: str | None = None
        self._token_exp = 0.0

    async def _post(self, path: str, payload: dict[str, Any], auth: bool = True, retry: bool = True) -> Any:
        if auth:
            await self._ensure_token()
        headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "HomeAssistant-stromnetzgraz"}
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        async with self._session.post(
            API_URL + path, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=90)
        ) as resp:
            if resp.status in (401, 403) and auth and retry:
                self._token = None
                return await self._post(path, payload, auth, retry=False)
            if resp.status != 200:
                raise SNGrazError(f"{path}: HTTP {resp.status}")
            if "json" not in resp.headers.get("Content-Type", ""):
                # wrong credentials and firewall rejections come back as HTML with status 200
                if path == "login":
                    raise SNGrazAuthError("login rejected (no JSON response)")
                raise SNGrazError(f"{path}: unexpected non-JSON response")
            return await resp.json()

    async def login(self) -> None:
        data = await self._post("login", {"email": self._username, "password": self._password}, auth=False)
        if not isinstance(data, dict) or not data.get("token"):
            raise SNGrazAuthError((data or {}).get("error") or "login failed")
        self._token = data["token"]
        self._token_exp = _jwt_expiry(self._token)

    async def _ensure_token(self) -> None:
        if not self._token or (self._token_exp and self._token_exp < time.time() + 60):
            await self.login()

    async def installations(self) -> list[dict[str, Any]]:
        data = await self._post("getInstallations", {})
        if not isinstance(data, list):
            raise SNGrazError("getInstallations: unexpected response")
        return data

    async def metadata(self, meter_point_id: int) -> dict[str, Any]:
        return await self._post("getMeterReadingMetaData", {"meterPointId": meter_point_id})

    async def readings(
        self, meter_point_id: int, start: datetime, end: datetime,
        interval: str = "QuarterHourly", unit: str = "KWH",
    ) -> list[dict[str, Any]]:
        data = await self._post("getMeterReading", {
            "meterPointId": meter_point_id,
            "interval": interval,
            "unitOfConsump": unit,
            "fromDate": start.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
            "toDate": end.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
        })
        return (data or {}).get("readings") or []
