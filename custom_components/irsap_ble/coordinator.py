"""Polling coordinator for an IRSAP radiator."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN
from .protocol import RadiatorState, build_settings_command
from .radiator import IrsapError, IrsapRadiator

_LOGGER = logging.getLogger(__name__)

COMMAND_ATTEMPTS = 3  # a command is sent again after a connection failure (radiator at the edge of the proxy range)
COMMAND_RETRY_PAUSE = 5  # seconds between two attempts
REFRESH_DELAY = 3  # seconds to let the radiator close the connection before reading it back
MAX_TOLERATED_FAILURES = 3  # keep the last known state for a few failed polls (e.g. phone app connected)


class IrsapCoordinator(DataUpdateCoordinator[RadiatorState]):
    """Reads the radiator state at a fixed interval."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, radiator: IrsapRadiator) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {radiator.address}",
            config_entry=entry,
            update_interval=timedelta(seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )
        self.radiator = radiator
        self._failures = 0
        self.polls_ok = 0       # statistics for the stability test, exposed as climate attributes
        self.polls_failed = 0
        self.last_success: datetime | None = None

    async def _async_update_data(self) -> RadiatorState:
        try:
            state = await self.radiator.async_read_state()
        except IrsapError as err:
            self._failures += 1
            self.polls_failed += 1
            if self.data is not None and self._failures < MAX_TOLERATED_FAILURES:
                _LOGGER.debug("Poll failed (%s), keeping the last known state", err)
                return self.data
            raise UpdateFailed(str(err)) from err
        self._failures = 0
        self.polls_ok += 1
        self.last_success = datetime.now().astimezone()
        return state

    async def async_command(self, name: str, build: Callable[[RadiatorState], tuple[bytes, bytes]]) -> None:
        """Send the command that `build` makes from the current state, then read the radiator back."""
        for attempt in range(1, COMMAND_ATTEMPTS + 1):
            try:
                await self.radiator.async_send(build)
                break
            except IrsapError as err:
                # The error shown in the UI is not written to the log, so keep a trace here
                _LOGGER.warning(
                    "Command %s for %s failed (attempt %d of %d): %s",
                    name, self.config_entry.title, attempt, COMMAND_ATTEMPTS, err,
                )
                if attempt == COMMAND_ATTEMPTS:
                    # Still raised to the entity, so scripts and automations can detect the failure
                    raise HomeAssistantError(str(err)) from err
                await asyncio.sleep(COMMAND_RETRY_PAUSE)
        _LOGGER.debug("Command %s sent to %s", name, self.config_entry.title)
        await asyncio.sleep(REFRESH_DELAY)
        await self.async_refresh()

    async def async_change_setting(self, name: str, key: tuple[int, int], value: bytes) -> None:
        """Change one setting (protocol.SETTING_*) and leave everything else as it is."""
        await self.async_command(name, lambda state: build_settings_command(state, {key: value}))
