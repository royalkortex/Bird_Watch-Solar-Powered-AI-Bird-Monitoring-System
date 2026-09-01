"""Small async Birdwatch API client using Home Assistant's shared aiohttp session."""
from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import aiohttp


class BirdwatchApiError(Exception):
    """Base Birdwatch API error."""


class BirdwatchAuthError(BirdwatchApiError):
    """Authentication failed."""


class BirdwatchApi:
    """Birdwatch server API client."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str, api_key: str) -> None:
        self.session = session
        self.base_url = base_url.rstrip("/") + "/"
        self.api_key = api_key

    @property
    def headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def url(self, path: str) -> str:
        return urljoin(self.base_url, path.lstrip("/"))

    async def overview(self) -> dict[str, Any]:
        try:
            async with self.session.get(
                self.url("/api/ha/overview"),
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status in (401, 403):
                    raise BirdwatchAuthError("Invalid API key or Home Assistant API disabled")
                if response.status != 200:
                    raise BirdwatchApiError(f"Birdwatch returned HTTP {response.status}")
                data = await response.json()
        except BirdwatchApiError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise BirdwatchApiError(str(err)) from err
        if data.get("api_version") != 1:
            raise BirdwatchApiError("Unsupported Birdwatch Home Assistant API version")
        return data

    async def image(self, device_id: str) -> tuple[bytes | None, str | None]:
        try:
            async with self.session.get(
                self.url(f"/api/devices/{device_id}/latest.jpg"),
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status == 404:
                    return None, None
                if response.status in (401, 403):
                    raise BirdwatchAuthError("Unauthorized")
                if response.status != 200:
                    raise BirdwatchApiError(f"Image returned HTTP {response.status}")
                return await response.read(), response.headers.get("Content-Type", "image/jpeg")
        except BirdwatchApiError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BirdwatchApiError(str(err)) from err
