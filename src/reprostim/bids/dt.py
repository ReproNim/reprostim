# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
Datetime / timezone helpers for converting between the BIDS, DICOM and
ReproStim time domains.
"""

import logging
import re
from datetime import datetime, time, timezone, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo

# initialize the logger
logger = logging.getLogger(__name__)
logger.debug(f"name={__name__}")


####################################################################
# Datetime / Timezone Public API
####################################################################


@lru_cache(maxsize=32)
def dt_resolve_tz(name: str) -> tzinfo:
    """Resolve a timezone name string to a :class:`datetime.tzinfo` object.

    Results are cached via :func:`functools.lru_cache`, so repeated calls
    with the same *name* are free after the first resolution.

    :param name: ``'local'`` to use the OS system timezone, or any IANA
        timezone name (e.g. ``'America/New_York'``, ``'UTC'``).
    :type name: str
    :returns: Corresponding :class:`tzinfo` instance.
    :rtype: datetime.tzinfo
    :raises ZoneInfoNotFoundError: If *name* is not a recognised IANA timezone.
    """
    if name.lower() == "local":
        return datetime.now().astimezone().tzinfo
    return ZoneInfo(name)


def dt_tz_label(name: str) -> str:
    """Return the current UTC offset for a timezone name, e.g. ``UTC-05:00``.

    Resolves the timezone name via :func:`dt_resolve_tz` and formats the
    UTC offset as ``"UTC±HH:MM"``, e.g. ``"UTC-05:00"`` or ``"UTC+00:00"``.

    :param name: Timezone name accepted by :func:`dt_resolve_tz`.
    :type name: str
    :returns: UTC offset string.
    :rtype: str
    """
    tz = dt_resolve_tz(name)
    offset = datetime.now(tz).utcoffset()
    total_sec = int(offset.total_seconds())
    sign = "+" if total_sec >= 0 else "-"
    h, m = divmod(abs(total_sec), 3600)
    return f"UTC{sign}{h:02d}:{m // 60:02d}"


def dt_parse_dicom_time(value: str) -> time:
    """Parse a DICOM TM (Time) string into a :class:`datetime.time` object.

    Accepts the DICOM TM format ``HHMMSS.FFFFFF`` where:

    - ``HH`` — hours, 00–23
    - ``MM`` — minutes, 00–59
    - ``SS`` — seconds, 00–60 (60 permitted for leap seconds; clamped to 59
      for :class:`datetime.time` compatibility)
    - ``.FFFFFF`` — optional fractional seconds (1–6 digits, right-padded
      with zeros to form microseconds)

    :param value: DICOM TM string, e.g. ``'151953.397500'`` or ``'151953'``.
    :type value: str
    :returns: Corresponding :class:`datetime.time` instance.
    :rtype: datetime.time
    :raises ValueError: If *value* does not match the expected DICOM TM format.
    """
    m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})(?:\.(\d{1,6}))?", value.strip())
    if not m:
        raise ValueError(f"Invalid DICOM TM value: {value!r}")
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3))
    frac = m.group(4)
    microsecond = int(frac.ljust(6, "0")) if frac else 0
    # datetime.time does not support leap second 60; clamp to 59
    if ss == 60:
        ss = 59
    return time(hh, mm, ss, microsecond)


def dt_time_to_sec(t: time) -> float:
    """Convert a :class:`datetime.time` to total seconds since midnight.

    :param t: Time value to convert.
    :type t: datetime.time
    :returns: Total seconds since midnight, including microseconds as a
        fractional part.
    :rtype: float
    """
    return t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1_000_000


def dt_parse_bids(s: str) -> datetime:
    """Parse a BIDS ``acq_time`` ISO 8601 string to a naive :class:`datetime`.

    Any UTC offset present in *s* is stripped so the returned object has no
    ``tzinfo`` attached, matching the naive-datetime convention used throughout
    this module.

    :param s: ISO 8601 datetime string, e.g. ``'2025-08-14T15:06:09.742500'``.
    :type s: str
    :returns: Naive :class:`datetime` (no ``tzinfo``).
    :rtype: datetime.datetime
    :raises ValueError: If *s* cannot be parsed as an ISO 8601 datetime.
    """
    return datetime.fromisoformat(s).replace(tzinfo=None)


def dt_convert(dt: datetime, tz_from: tzinfo, tz_to: tzinfo) -> datetime:
    """Convert a naive datetime from one timezone context to another.

    Attaches *tz_from* to *dt*, converts to *tz_to*, then strips ``tzinfo``
    to return a naive datetime.  This is the primitive that all higher-level
    helpers delegate to.

    :param dt: Naive source datetime (no ``tzinfo``).
    :type dt: datetime.datetime
    :param tz_from: Timezone the naive *dt* implicitly represents.
    :type tz_from: datetime.tzinfo
    :param tz_to: Target timezone to convert into.
    :type tz_to: datetime.tzinfo
    :returns: Naive datetime in *tz_to*.
    :rtype: datetime.datetime
    """
    return dt.replace(tzinfo=tz_from).astimezone(tz_to).replace(tzinfo=None)


def dt_reprostim_to_utc(dt: datetime, tz: tzinfo) -> datetime:
    """Convert a naive ReproStim datetime to a naive UTC datetime.

    :param dt: Naive ReproStim datetime from ``videos.tsv``.
    :type dt: datetime.datetime
    :param tz: Timezone the ReproStim capture machine was using.
    :type tz: datetime.tzinfo
    :returns: Naive UTC datetime.
    :rtype: datetime.datetime
    """
    return dt_convert(dt, tz, timezone.utc)


def dt_bids_to_utc(dt: datetime, tz: tzinfo) -> datetime:
    """Convert a naive BIDS datetime to a naive UTC datetime.

    :param dt: Naive BIDS ``acq_time`` datetime.
    :type dt: datetime.datetime
    :param tz: Timezone assumed for the BIDS timestamps.
    :type tz: datetime.tzinfo
    :returns: Naive UTC datetime.
    :rtype: datetime.datetime
    """
    return dt_convert(dt, tz, timezone.utc)


def dt_utc_to_reprostim(dt: datetime, tz: tzinfo) -> datetime:
    """Convert a naive UTC datetime to a naive ReproStim-domain datetime.

    :param dt: Naive UTC datetime.
    :type dt: datetime.datetime
    :param tz: Target timezone (ReproStim capture machine timezone).
    :type tz: datetime.tzinfo
    :returns: Naive datetime in *tz*.
    :rtype: datetime.datetime
    """
    return dt_convert(dt, timezone.utc, tz)


def dt_utc_to_bids(dt: datetime, tz: tzinfo) -> datetime:
    """Convert a naive UTC datetime to a naive BIDS-domain datetime.

    :param dt: Naive UTC datetime.
    :type dt: datetime.datetime
    :param tz: Target timezone (BIDS dataset timezone).
    :type tz: datetime.tzinfo
    :returns: Naive datetime in *tz*.
    :rtype: datetime.datetime
    """
    return dt_convert(dt, timezone.utc, tz)


def dt_reprostim_to_bids(
    dt: datetime, reprostim_tz: tzinfo, bids_tz: tzinfo
) -> datetime:
    """Convert a naive ReproStim datetime directly to a naive BIDS datetime.

    Routes through UTC internally:
    ``dt_utc_to_bids(dt_reprostim_to_utc(dt, reprostim_tz), bids_tz)``.

    :param dt: Naive ReproStim datetime.
    :type dt: datetime.datetime
    :param reprostim_tz: ReproStim capture machine timezone.
    :type reprostim_tz: datetime.tzinfo
    :param bids_tz: BIDS dataset timezone.
    :type bids_tz: datetime.tzinfo
    :returns: Naive datetime in the BIDS timezone.
    :rtype: datetime.datetime
    """
    return dt_utc_to_bids(dt_reprostim_to_utc(dt, reprostim_tz), bids_tz)


def dt_bids_to_reprostim(
    dt: datetime, bids_tz: tzinfo, reprostim_tz: tzinfo
) -> datetime:
    """Convert a naive BIDS datetime directly to a naive ReproStim datetime.

    Routes through UTC internally:
    ``dt_utc_to_reprostim(dt_bids_to_utc(dt, bids_tz), reprostim_tz)``.

    :param dt: Naive BIDS ``acq_time`` datetime.
    :type dt: datetime.datetime
    :param bids_tz: BIDS dataset timezone.
    :type bids_tz: datetime.tzinfo
    :param reprostim_tz: ReproStim capture machine timezone.
    :type reprostim_tz: datetime.tzinfo
    :returns: Naive datetime in the ReproStim timezone.
    :rtype: datetime.datetime
    """
    return dt_utc_to_reprostim(dt_bids_to_utc(dt, bids_tz), reprostim_tz)
