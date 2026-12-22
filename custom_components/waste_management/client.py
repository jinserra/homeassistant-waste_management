"""Waste Management client with tolerant parsing of pickup data.

The upstream ``waste-management`` library raises ``TypeError`` when WM returns
a null where it expects a date string (for example a holiday notice with no
``date``, or a null entry in ``pickupDates``), which makes every sensor
unavailable. This subclass overrides only the pickup fetch so that malformed
entries are skipped and logged instead of failing the whole update.
"""
from __future__ import annotations

from datetime import datetime
import logging

from waste_management import WMClient
from waste_management.const import API_KEY_CUSTOMER_SERVICES

_LOGGER = logging.getLogger(__name__)

_DATE_FORMAT = "%m-%d-%Y"


def _parse_date(value) -> datetime | None:
    """Parse a WM date string, returning None for missing or malformed values."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, _DATE_FORMAT)
    except ValueError:
        return None


def _holiday_delay_date(json_data: dict) -> datetime | None:
    """Return the date WM says is delayed by a holiday, if it is usable."""
    day_info = json_data.get("pickupDayInfo")
    if not isinstance(day_info, dict):
        return None
    message = day_info.get("message")
    if not isinstance(message, str) or "HOLIDAY" not in message.upper():
        return None
    parsed = _parse_date(day_info.get("date"))
    if parsed is None:
        _LOGGER.warning(
            "WM reported a holiday notice without a usable date; "
            "skipping holiday adjustment"
        )
    return parsed


class TolerantWMClient(WMClient):
    """WMClient that tolerates null or malformed values in pickup data."""

    async def async_get_service_pickup(self, account_id, service_id):
        """Return upcoming pickup dates for a service, skipping bad entries."""
        self._apiKey = API_KEY_CUSTOMER_SERVICES

        json_data = await self.async_api_get(
            f"account/{account_id}/service/{service_id}/pickupinfo",
            {"lang": "en_US", "checkAlerts": "Y", "userId": self._user_id},
        )

        holiday_date = _holiday_delay_date(json_data)
        holiday_info: dict = {}
        if holiday_date is not None:
            try:
                holiday_info = await self.async_get_holidays(account_id) or {}
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Could not load holiday adjustments, using scheduled dates: %s",
                    err,
                )

        schedule = json_data.get("pickupScheduleInfo")
        raw_dates = schedule.get("pickupDates") if isinstance(schedule, dict) else None

        pickup_dates: list[datetime] = []
        skipped = 0
        for raw in raw_dates or []:
            date = _parse_date(raw)
            if date is None:
                skipped += 1
                continue
            if holiday_date is not None and date == holiday_date:
                date = holiday_info.get(date, date)
            pickup_dates.append(date)

        if skipped:
            _LOGGER.warning(
                "Skipped %s pickup date(s) with missing or invalid values", skipped
            )
        return pickup_dates
