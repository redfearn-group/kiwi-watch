#!/usr/bin/env python3
"""Build docs/data.json for the Marysville Kiwi Chill & Frost Watch.

Data source: Open-Meteo public forecast and historical archive APIs.
No API key is needed. Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import http.client
import json
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

LATITUDE = 39.14
LONGITUDE = -121.59
LOCATION_NAME = "Marysville area, California"
TIMEZONE = "America/Los_Angeles"

CHILL_THRESHOLD_F = 45.0      # hours strictly below 45 F
FREEZE_THRESHOLD_F = 32.0     # hours at or below 32 F
GREEN_TISSUE_THRESHOLD_F = 29.3  # -1.5 C: green buds, flowers, tender shoots
DORMANT_BUD_THRESHOLD_F = 14.0   # -10 C: dormant buds

FORECAST_PAST_DAYS = 10
FORECAST_DAYS = 16
HISTORY_YEARS = 10

REQUEST_RETRIES = 6
ARCHIVE_TIMEOUT_SECONDS = 120

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "data.json"

TARGET_DEFINITIONS: dict[str, dict[str, Any]] = {
    "green": {
        "label": "Green",
        "variety": "Hayward",
        "low": 900,
        "high": 1000,
        "provisional": False,
        "basis": (
            "900 hours for maximum budbreak in cold storage (HortScience, 2008) "
            "and about 1,000 hours for satisfactory flowering (HortScience, 1995)."
        ),
    },
    "red": {
        "label": "Red",
        "variety": "Actinidia chinensis types",
        "low": 700,
        "high": 800,
        "provisional": True,
        "basis": (
            "700 hours for Golden Sunshine and 800 hours for Golden Dragon in cold "
            "storage (HortScience, 2008). No published figure was found for the "
            "specific red variety grown at the site, so treat this band as provisional."
        ),
    },
}


# ---------------------------------------------------------------------------
# Calendar helpers
# ---------------------------------------------------------------------------

def season_start_for(day: date) -> date:
    """Return the November 1 that starts (or most recently started) the chill season."""
    if day.month >= 11:
        return date(day.year, 11, 1)
    return date(day.year - 1, 11, 1)


def season_end_for(start: date) -> date:
    """Return March 31 that ends the chill season starting on `start`."""
    return date(start.year + 1, 3, 31)


def is_chill_season_active(day: date) -> bool:
    """November through March is the active chill season."""
    return day.month >= 11 or day.month <= 3


def dates_between(start: date, end: date) -> list[date]:
    out: list[date] = []
    cur = start
    while cur <= end:
        out.append(cur)
        cur += timedelta(days=1)
    return out


def season_label(start: date) -> str:
    return f"{start.year}-{str(start.year + 1)[-2:]}"


def history_label(start: date, years: int) -> str:
    first = start.year - years
    last = start.year - 1
    return f"{first}-{str(first + 1)[-2:]} to {last}-{str(last + 1)[-2:]}"


def season_windows(season_start: date, active: bool, today: date) -> list[tuple[str, date, date]]:
    """Return (label, start, end) for each of the 10 past seasons and the current one."""
    windows: list[tuple[str, date, date]] = []
    for k in range(HISTORY_YEARS, 0, -1):
        start = date(season_start.year - k, 11, 1)
        windows.append((season_label(start), start, season_end_for(start)))
    current_end = today if active else season_end_for(season_start)
    windows.append((season_label(season_start), season_start, current_end))
    return windows


# ---------------------------------------------------------------------------
# Weather math
# ---------------------------------------------------------------------------

def hour_counts(temp_f: float) -> dict[str, int]:
    """Classify one hourly temperature in Fahrenheit."""
    return {
        "chill": int(temp_f < CHILL_THRESHOLD_F),
        "freeze": int(temp_f <= FREEZE_THRESHOLD_F),
        "green": int(temp_f <= GREEN_TISSUE_THRESHOLD_F),
        "dormant": int(temp_f <= DORMANT_BUD_THRESHOLD_F),
    }


def daily_metrics(times: Iterable[str], temps: Iterable[float | None],
                  precips: Iterable[float | None] | None = None) -> dict[str, dict[str, Any]]:
    """Aggregate hourly local timestamps into per-day chill, freeze and temperature stats."""
    out: dict[str, dict[str, Any]] = {}
    precip_list = list(precips) if precips is not None else None
    for i, (ts, temp) in enumerate(zip(times, temps)):
        if temp is None:
            continue
        day = ts[:10]
        row = out.get(day)
        if row is None:
            row = {
                "hours": 0, "chill": 0, "freeze": 0, "green": 0, "dormant": 0,
                "min": None, "max": None, "precip": 0.0,
            }
            out[day] = row
        row["hours"] += 1
        c = hour_counts(float(temp))
        row["chill"] += c["chill"]
        row["freeze"] += c["freeze"]
        row["green"] += c["green"]
        row["dormant"] += c["dormant"]
        row["min"] = float(temp) if row["min"] is None else min(row["min"], float(temp))
        row["max"] = float(temp) if row["max"] is None else max(row["max"], float(temp))
        if precip_list is not None and i < len(precip_list) and precip_list[i] is not None:
            row["precip"] += float(precip_list[i])
    return out


def align_daily_chill(hist_daily: dict[str, dict[str, Any]],
                      dates: list[date]) -> list[float]:
    """Align a past season's daily chill onto the current season's month-days.

    Matching by month and day keeps leap and non-leap seasons aligned. A Feb 29
    in the current season borrows the average of Feb 28 and Mar 1 from past
    non-leap seasons.
    """
    by_month_day: dict[tuple[int, int], float] = {}
    for ds, row in hist_daily.items():
        parsed = date.fromisoformat(ds)
        by_month_day[(parsed.month, parsed.day)] = float(row["chill"])
    aligned: list[float] = []
    for d in dates:
        key = (d.month, d.day)
        if key in by_month_day:
            aligned.append(by_month_day[key])
        elif key == (2, 29):
            vals = [by_month_day[k] for k in ((2, 28), (3, 1)) if k in by_month_day]
            aligned.append(sum(vals) / len(vals) if vals else 0.0)
        else:
            aligned.append(0.0)
    return aligned


def cumulative(values: list[float]) -> list[float]:
    total = 0.0
    out: list[float] = []
    for v in values:
        total += v
        out.append(total)
    return out


def median_at(curves: list[list[float]], index: int) -> float:
    return float(statistics.median(curve[index] for curve in curves))


def first_reached(series: list[float | None], target: float) -> int | None:
    for i, value in enumerate(series):
        if value is not None and value >= target:
            return i
    return None


def project_target(target: float, observed: list[float | None],
                   projected_min: list[float | None],
                   projected_median: list[float | None],
                   projected_max: list[float | None],
                   dates: list[str]) -> dict[str, Any]:
    """Describe when a chill target was or should be reached."""
    obs_i = first_reached(observed, target)
    if obs_i is not None:
        return {"status": "reached", "date": dates[obs_i], "earliest": dates[obs_i],
                "latest": dates[obs_i]}
    med_i = first_reached(projected_median, target)
    if med_i is None:
        return {"status": "not_reached", "date": None, "earliest": None, "latest": None}
    max_i = first_reached(projected_max, target)
    min_i = first_reached(projected_min, target)
    return {
        "status": "projected",
        "date": dates[med_i],
        "earliest": dates[max_i] if max_i is not None else None,
        "latest": dates[min_i] if min_i is not None else None,
    }


# ---------------------------------------------------------------------------
# Open-Meteo access
# ---------------------------------------------------------------------------

def retry_delay(exc: Exception, attempt: int) -> float:
    """Seconds to wait before retrying; honours Retry-After when the server sends it."""
    if isinstance(exc, urllib.error.HTTPError) and exc.headers:
        header = exc.headers.get("Retry-After")
        if header:
            try:
                return min(120.0, max(0.0, float(header)))
            except ValueError:
                pass
    return min(60.0, 3.0 * (2 ** attempt)) + random.uniform(0.0, 1.5)


def fetch_json(url: str, params: dict[str, Any], retries: int = REQUEST_RETRIES,
               timeout: int = 90) -> Any:
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}"
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                full_url,
                headers={"User-Agent": "kiwi-watch/1.0 (https://github.com/redfearn-group/kiwi-watch)"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code not in (408, 425, 429):
                raise RuntimeError(f"Request rejected: {full_url}: HTTP {exc.code}") from exc
            last_error = exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError,
                ConnectionError, json.JSONDecodeError) as exc:
            last_error = exc
        if attempt < retries - 1:
            time.sleep(retry_delay(last_error, attempt))
    raise RuntimeError(f"Request failed after {retries} attempts: {full_url}: {last_error}")


def fetch_archive(start: date, end: date) -> dict[str, Any]:
    payload = fetch_json(ARCHIVE_URL, {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": "temperature_2m",
        "timezone": TIMEZONE,
        "temperature_unit": "fahrenheit",
    }, timeout=ARCHIVE_TIMEOUT_SECONDS)
    hourly = payload.get("hourly") or {}
    if not hourly.get("time"):
        raise RuntimeError(f"Archive response has no hourly data for {start} to {end}")
    return payload


def slice_hourly_archive(archive: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    """Return only the hourly rows that fall on or between start and end."""
    hourly = archive.get("hourly") or {}
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    lo = start.isoformat() + "T00:00"
    hi = end.isoformat() + "T23:59"
    selected_times: list[str] = []
    selected_temps: list[float | None] = []
    for ts, temp in zip(times, temps):
        if lo <= ts <= hi:
            selected_times.append(ts)
            selected_temps.append(temp)
    return {"hourly": {"time": selected_times, "temperature_2m": selected_temps}}


def fetch_forecast() -> dict[str, Any]:
    payload = fetch_json(FORECAST_URL, {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "past_days": FORECAST_PAST_DAYS,
        "forecast_days": FORECAST_DAYS,
        "hourly": "temperature_2m,precipitation",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
        "timezone": TIMEZONE,
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
    })
    for key in ("hourly", "daily"):
        if not (payload.get(key) or {}).get("time"):
            raise RuntimeError(f"Forecast response is missing {key} data")
    return payload


# ---------------------------------------------------------------------------
# Core build
# ---------------------------------------------------------------------------

def build_payload(forecast: dict[str, Any], current_archive: dict[str, Any] | None,
                  history_archives: list[tuple[str, dict[str, Any]]],
                  now_utc: datetime | None = None) -> dict[str, Any]:
    """Turn raw API payloads into the compact data.json structure."""
    now_utc = now_utc or datetime.now(timezone.utc)
    offset_seconds = int(forecast.get("utc_offset_seconds", -8 * 3600))
    now_local = (now_utc + timedelta(seconds=offset_seconds)).replace(tzinfo=None)
    today = now_local.date()
    cutoff = now_local.replace(minute=0, second=0, microsecond=0)

    active = is_chill_season_active(today)
    season_start = season_start_for(today)
    season_end = season_end_for(season_start)
    dates = dates_between(season_start, season_end)
    date_strs = [d.isoformat() for d in dates]
    date_to_idx = {ds: i for i, ds in enumerate(date_strs)}
    n_days = len(dates)
    today_idx = date_to_idx.get(today.isoformat(), n_days - 1 if not active else 0)

    # --- Merge observed/archive and forecast hourly temperatures -------------
    fc_hourly = forecast["hourly"]
    fc_times: list[str] = list(fc_hourly["time"])
    fc_temps: list[float | None] = list(fc_hourly.get("temperature_2m") or [])
    fc_precips: list[float | None] = list(fc_hourly.get("precipitation") or [])
    forecast_metrics = daily_metrics(fc_times, fc_temps, fc_precips)

    merged_temps: dict[str, float] = {}
    for ts, temp in zip(fc_times, fc_temps):
        if temp is not None:
            merged_temps[ts] = float(temp)
    if current_archive is not None:
        arch_hourly = current_archive.get("hourly") or {}
        for ts, temp in zip(arch_hourly.get("time") or [], arch_hourly.get("temperature_2m") or []):
            if temp is not None:
                merged_temps[ts] = float(temp)

    # Observed window: through the current hour during the season, or the whole
    # completed season from April through October.
    if active:
        observed_end_dt = cutoff
        observed_end_date = today
    else:
        observed_end_dt = datetime.combine(season_end, dtime(23, 0))
        observed_end_date = season_end

    observed_hour_times: list[str] = []
    observed_hour_temps: list[float] = []
    for ts in sorted(merged_temps):
        dt = datetime.fromisoformat(ts)
        if dt < datetime.combine(season_start, dtime(0, 0)):
            continue
        if dt > observed_end_dt:
            continue
        if dt.date() > observed_end_date:
            continue
        observed_hour_times.append(ts)
        observed_hour_temps.append(merged_temps[ts])

    observed_daily = daily_metrics(observed_hour_times, observed_hour_temps)

    obs_freeze_total = 0
    obs_lowest = None
    obs_lowest_date = None
    daily_obs_chill = [0.0] * n_days
    for ds, row in observed_daily.items():
        idx = date_to_idx.get(ds)
        if idx is not None:
            daily_obs_chill[idx] = float(row["chill"])
        obs_freeze_total += int(row["freeze"])
        if row["min"] is not None and (obs_lowest is None or row["min"] < obs_lowest):
            obs_lowest = float(row["min"])
            obs_lowest_date = ds

    # Current-season daily metrics for the observed window (used by build_payload callers/tests).
    d_now = today_idx if active else n_days - 1
    if active:
        d_now = max(0, min(d_now, n_days - 1))
    else:
        d_now = n_days - 1

    # --- 16-day forecast rows ------------------------------------------------
    daily_payload = forecast["daily"]
    fc_daily_min = daily_payload.get("temperature_2m_min") or []
    fc_daily_max = daily_payload.get("temperature_2m_max") or []
    fc_daily_precip = daily_payload.get("precipitation_sum") or []
    fc_last_allowed = today + timedelta(days=FORECAST_DAYS - 1)
    forecast_daily: list[dict[str, Any]] = []
    for i, ds in enumerate(daily_payload["time"]):
        if ds < today.isoformat() or ds > fc_last_allowed.isoformat():
            continue
        hm = forecast_metrics.get(ds, {})
        tmin = fc_daily_min[i] if i < len(fc_daily_min) else hm.get("min")
        tmax = fc_daily_max[i] if i < len(fc_daily_max) else hm.get("max")
        pr = fc_daily_precip[i] if i < len(fc_daily_precip) else hm.get("precip", 0.0)
        forecast_daily.append({
            "date": ds,
            "min": round(float(tmin), 1) if tmin is not None else None,
            "max": round(float(tmax), 1) if tmax is not None else None,
            "precip": round(float(pr), 2) if pr is not None else 0.0,
            "chill_hours": int(hm.get("chill", 0)),
            "freeze_hours": int(hm.get("freeze", 0)),
            "green_hours": int(hm.get("green", 0)),
            "dormant_hours": int(hm.get("dormant", 0)),
        })

    # --- Historical seasons --------------------------------------------------
    history_curves: list[list[float]] = []
    history_totals: list[int] = []
    history_seasons_meta: list[dict[str, Any]] = []
    for label, archive in history_archives:
        hourly = archive.get("hourly") or {}
        hm = daily_metrics(hourly.get("time") or [], hourly.get("temperature_2m") or [])
        aligned = align_daily_chill(hm, dates)
        cum = cumulative(aligned)
        history_curves.append(cum)
        total = int(round(cum[-1]))
        history_totals.append(total)
        history_seasons_meta.append({"label": label, "total": total})

    if not history_curves:
        raise RuntimeError("No historical seasons were supplied")

    typical = [median_at(history_curves, i) for i in range(n_days)]
    typical_at_date = typical[d_now]
    typical_total = typical[-1]

    # --- Observed cumulative curve -------------------------------------------
    observed_series: list[float | None] = []
    running = 0.0
    for i in range(n_days):
        if i <= d_now:
            running += daily_obs_chill[i]
            observed_series.append(round(running, 1))
        else:
            observed_series.append(None)

    # --- Projection ----------------------------------------------------------
    projected_min: list[float | None] = [None] * n_days
    projected_median: list[float | None] = [None] * n_days
    projected_max: list[float | None] = [None] * n_days
    projected_season_curves: list[list[float]] = []

    if active:
        forecast_by_idx: dict[int, float] = {}
        for row in forecast_daily:
            idx = date_to_idx.get(row["date"])
            if idx is not None and idx > d_now:
                forecast_by_idx[idx] = float(row["chill_hours"])
        for curve in history_curves:
            vals: list[float] = [observed_series[d_now] or 0.0] * (d_now + 1)
            value = vals[d_now]
            for i in range(d_now + 1, n_days):
                step = forecast_by_idx[i] if i in forecast_by_idx else (curve[i] - curve[i - 1])
                value += step
                vals.append(value)
            projected_season_curves.append(vals)
        for i in range(d_now, n_days):
            col = [curve[i] for curve in projected_season_curves]
            projected_min[i] = round(min(col), 1)
            projected_median[i] = round(float(statistics.median(col)), 1)
            projected_max[i] = round(max(col), 1)

    projected_total = projected_median[-1] if active and projected_median[-1] is not None else running

    # --- Targets and their projected dates -----------------------------------
    targets: dict[str, dict[str, Any]] = {}
    for key, spec in TARGET_DEFINITIONS.items():
        item = dict(spec)
        item["projection"] = {
            "low": project_target(spec["low"], observed_series, projected_min,
                                  projected_median, projected_max, date_strs),
            "high": project_target(spec["high"], observed_series, projected_min,
                                   projected_median, projected_max, date_strs),
        }
        targets[key] = item

    generated_local = f"{now_local.strftime('%b')} {now_local.day}, {now_local.year}, " \
                      f"{now_local.strftime('%I:%M %p').lstrip('0')} PT"
    observed_through = observed_end_dt.strftime("%Y-%m-%dT%H:%M")

    payload: dict[str, Any] = {
        "generated_at_utc": now_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_local": generated_local,
        "location": {
            "name": LOCATION_NAME,
            "latitude": LATITUDE,
            "longitude": LONGITUDE,
            "note": "Open-Meteo weather grid point, not an on-farm sensor.",
        },
        "season": {
            "label": season_label(season_start),
            "start": season_start.isoformat(),
            "end": season_end.isoformat(),
            "today": today.isoformat(),
            "today_index": d_now,
            "active": active,
        },
        "current": {
            "chill_hours": int(round(running)),
            "freezing_hours": int(obs_freeze_total),
            "lowest_f": round(obs_lowest, 1) if obs_lowest is not None else None,
            "lowest_date": obs_lowest_date,
            "typical_at_date": round(typical_at_date, 1),
            "vs_typical": round(running - typical_at_date, 1),
            "projected_total": round(projected_total, 1),
            "typical_total": round(typical_total, 1),
            "observed_through": observed_through,
            "season_complete": not active,
        },
        "targets": targets,
        "forecast_daily": forecast_daily,
        "chart": {
            "dates": date_strs,
            "today_index": d_now,
            "observed": observed_series,
            "projected_min": projected_min,
            "projected_median": projected_median,
            "projected_max": projected_max,
            "typical": [round(v, 1) for v in typical],
        },
        "history": {
            "years": len(history_curves),
            "label": history_label(season_start, len(history_curves)),
            "seasons": sorted(history_seasons_meta, key=lambda x: x["label"]),
            "median_total": int(round(statistics.median(history_totals))),
            "min_total": int(min(history_totals)),
            "max_total": int(max(history_totals)),
        },
        "thresholds_f": {
            "chill": CHILL_THRESHOLD_F,
            "freeze": FREEZE_THRESHOLD_F,
            "green_tissue": GREEN_TISSUE_THRESHOLD_F,
            "dormant_bud": DORMANT_BUD_THRESHOLD_F,
        },
        "sources": [
            {
                "title": "Vegetative and Floral Chilling Requirements of Four New Kiwi Cultivars of Actinidia chinensis and A. deliciosa",
                "journal": "HortScience 43(3), 2008",
                "url": "https://doi.org/10.21273/HORTSCI.43.3.644",
            },
            {
                "title": "Effect of Hydrogen Cyanamide (Dormex) on Replacing Lack of Chilling in Kiwifruit (Actinidia deliciosa)",
                "journal": "HortScience 30(4), 1995",
                "url": "https://doi.org/10.21273/HORTSCI.30.4.845E",
            },
            {
                "title": "Tango Female and Hombre Male Freeze-tolerant Kiwis (Actinidia chinensis)",
                "journal": "HortScience, 2024",
                "url": "https://doi.org/10.21273/HORTSCI17485-23",
            },
            {
                "title": "Impacts of cold stress and temperature fluctuations on bud abortion and malformed flower development on Hayward kiwifruit",
                "journal": "Scientific Reports, 2025",
                "url": "https://doi.org/10.1038/s41598-025-33823-9",
            },
            {
                "title": "Open-Meteo forecast and historical weather APIs",
                "journal": "open-meteo.com",
                "url": "https://open-meteo.com/",
            },
        ],
    }
    return payload


def fetch_and_build() -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    # The local date comes from the forecast response's utc_offset_seconds.
    forecast = fetch_forecast()
    offset_seconds = int(forecast.get("utc_offset_seconds", -8 * 3600))
    now_local = (now_utc + timedelta(seconds=offset_seconds)).replace(tzinfo=None)
    today = now_local.date()
    active = is_chill_season_active(today)
    season_start = season_start_for(today)
    windows = season_windows(season_start, active, today)

    # One archive request covers the 10 past seasons plus the current season.
    # Keeping the run to two API calls avoids the rate limits that shared
    # GitHub Actions runner addresses can hit on Open-Meteo's free tier.
    archive_start = windows[0][1]
    archive_end = windows[-1][2]
    print(f"Fetching forecast and archive {archive_start} to {archive_end}...", file=sys.stderr)
    archive = fetch_archive(archive_start, archive_end)

    slices = {label: slice_hourly_archive(archive, start, end) for label, start, end in windows}
    current_archive: dict[str, Any] | None = slices[windows[-1][0]]
    if not (current_archive.get("hourly") or {}).get("time"):
        current_archive = None  # season has not started in the archive yet; forecast fills in
    history_archives = [(label, slices[label]) for label, _, _ in windows[:-1]]
    missing = [label for label, arc in history_archives if not (arc.get("hourly") or {}).get("time")]
    if missing:
        raise RuntimeError(f"Archive response has no hourly data for: {', '.join(missing)}")

    return build_payload(forecast, current_archive, history_archives, now_utc=now_utc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help=f"Where to write the JSON (default: {DEFAULT_OUTPUT})")
    args = parser.parse_args(argv)

    payload = fetch_and_build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    current = payload["current"]
    print(
        f"Wrote {args.output} | season {payload['season']['label']} active={payload['season']['active']} | "
        f"chill={current['chill_hours']} h (typical {current['typical_at_date']} h) | "
        f"freezing={current['freezing_hours']} h | forecast days={len(payload['forecast_daily'])}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
