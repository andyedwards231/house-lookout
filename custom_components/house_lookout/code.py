"""The code that turns Lookout off. Only a salted hash of it is ever kept."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_FREE = 5  # Wrong codes before the waiting starts.
_LONGEST = 60
_FORGET = 600  # A slip last night shouldn't slow anyone down tonight.


class CodeError(HomeAssistantError):
    """The code can't be set."""


class CodeWait(HomeAssistantError):
    """Too many wrong codes from this account."""

    def __init__(self, seconds: int) -> None:
        """Say how long to wait."""
        self.seconds = seconds
        unit = "second" if seconds == 1 else "seconds"
        super().__init__(f"Too many wrong codes. Try again in {seconds} {unit}.")


def _hash(code: str, salt: bytes) -> bytes:
    return hashlib.scrypt(code.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26, dklen=32)


def _well_formed(code: Any) -> bool:
    return isinstance(code, str) and re.fullmatch(r"[0-9]{4,8}", code) is not None


class Code:
    """Keeps and checks the code."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare."""
        self._hass = hass
        self._store = _store(hass)
        self._saved: tuple[bytes, bytes] | None = None  # Salt and hash.
        self.damaged = False  # There was a code, and it can't be used.
        self._tries: dict[str, tuple[int, float, float]] = {}  # Wrong, wait until, last try.
        self._busy = asyncio.Lock()

    @property
    def is_set(self) -> bool:
        """Whether there is a code."""
        return self._saved is not None

    async def async_load(self) -> None:
        """Load the saved hash."""
        there = await self._hass.async_add_executor_job(os.path.exists, self._store.path)
        try:
            if saved := await self._store.async_load():
                self._saved = bytes.fromhex(saved["salt"]), bytes.fromhex(saved["hash"])
            else:  # Home Assistant puts a file it can't read aside, and says nothing.
                self.damaged = there
        except HomeAssistantError, KeyError, TypeError, ValueError:
            self.damaged = True
            _LOGGER.error("The saved code can't be used. Set a new one in Setup.")

    async def async_set(self, code: Any) -> None:
        """Set a new code."""
        if not _well_formed(code):
            raise CodeError("The code must be 4 to 8 numbers.")
        salt = secrets.token_bytes(16)
        async with self._busy:
            hashed = await self._hass.async_add_executor_job(_hash, code, salt)
            await self._store.async_save({"salt": salt.hex(), "hash": hashed.hex()})
            self._saved = salt, hashed
            self.damaged = False
        self._tries.clear()

    async def async_check(self, account: str, code: Any) -> bool:
        """Whether the code is right. Raises CodeWait after too many wrong ones.

        Always False while no code is set.
        """
        if self._saved is None:
            return False
        now = time.monotonic()
        wrong, until, last = self._tries.get(account, (0, 0.0, now))
        if now < until:
            raise CodeWait(max(1, round(until - now)))
        if now - last > _FORGET:
            wrong = 0
        # Counted before the slow part, so sending many at once doesn't help.
        wrong += 1
        wait = min(5 * 2 ** (wrong - _FREE), _LONGEST) if wrong >= _FREE else 0
        self._tries[account] = wrong, now + wait, now
        if not _well_formed(code):
            return False
        async with self._busy:  # One at a time: each check uses 32 MB.
            salt, hashed = self._saved
            found = await self._hass.async_add_executor_job(_hash, code, salt)
        if not hmac.compare_digest(found, hashed):
            return False
        self._tries.pop(account, None)
        return True


def _store(hass: HomeAssistant) -> Store[dict[str, str]]:
    return Store(hass, 1, f"{DOMAIN}.code", private=True, atomic_writes=True)


async def async_forget_code(hass: HomeAssistant) -> None:
    """Delete the code."""
    await _store(hass).async_remove()
