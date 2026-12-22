"""The Waste Management Pickup integration."""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform, CONF_USERNAME, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import TolerantWMClient
from .const import DOMAIN, CONF_ACCOUNT, CONF_SERVICES

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.CALENDAR]
UPDATE_INTERVAL = timedelta(hours=6)

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Waste Management Pickup from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    username = entry.data[CONF_USERNAME]
    password = entry.data[CONF_PASSWORD]
    account_id = entry.data[CONF_ACCOUNT]

    # Check if options exist for CONF_SERVICES, otherwise fall back to data
    services = entry.options.get(CONF_SERVICES, entry.data.get(CONF_SERVICES, []))

    client = TolerantWMClient(username, password, get_async_client(hass))
    service_names: dict[str, str] = {}

    async def async_update_data():
        """Fetch data from API endpoint."""
        try:
            await client.async_authenticate()
            await client.async_okta_authorize()

            if not service_names:
                wm_services = await client.async_get_services(account_id)
                service_names.update({svc.id: svc.name for svc in wm_services})

            previous = coordinator.data or {}
            pickups = {}
            failed = {}
            for svc_id in services:
                # One service returning bad data (for example a null date in a
                # holiday notice) must not make every service unavailable.
                try:
                    pickups[svc_id] = await client.async_get_service_pickup(account_id, svc_id)
                except Exception as err:  # noqa: BLE001
                    failed[svc_id] = err
                    if svc_id in previous:
                        _LOGGER.warning(
                            "Could not update service %s, keeping last known pickup dates: %s",
                            svc_id,
                            err,
                        )
                        pickups[svc_id] = previous[svc_id]
                    else:
                        _LOGGER.warning(
                            "Could not update service %s and no earlier data is available: %s",
                            svc_id,
                            err,
                        )

            if services and len(failed) == len(services):
                raise UpdateFailed(
                    f"Could not fetch pickup data for any service: {next(iter(failed.values()))}"
                )
            return pickups
        except UpdateFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"Error communicating with Waste Management API: {err}") from err

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=DOMAIN,
        update_method=async_update_data,
        update_interval=UPDATE_INTERVAL,
    )

    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = {
        "coordinator": coordinator,
        "service_names": service_names,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Listen for options updates and reload
    entry.async_on_unload(entry.add_update_listener(update_listener))

    return True


async def update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok
