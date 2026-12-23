"""Unit tests for the kiwi-watch data builder (no network access)."""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_data.py"

spec = importlib.util.spec_from_file_location("build_data", SCRIPT)
assert spec and spec.loader
build_data = importlib.util.module_from_spec(spec)
sys.modules["build_data"] = build_data
spec.loader.exec_module(build_data)


def _hourly_season(start: date, end: date) -> list[str]:
    times: list[str] = []
    cur = start
    while cur <= end:
        for hour in range(24):
            times.append(f"{cur.isoformat()}T{hour:02d}:00")
        cur += timedelta(days=1)
    return times


def _temps_for_times(times: list[str]) -> list[float]:
    # 12 chill hours per full day: 40 F from 00:00 through 11:00, 50 F after.
    return [40.0 if int(ts[11:13]) < 12 else 50.0 for ts in times]


def _archive(start: date, end: date) -> dict:
    times = _hourly_season(start, end)
    return {"hourly": {"time": times, "temperature_2m": _temps_for_times(times)}}


def _forecast(today: date) -> dict:
    past = 10
    future = 16
    start = today - timedelta(days=past)
    end = today + timedelta(days=future - 1)
    times = _hourly_season(start, end)
    temps = _temps_for_times(times)
    daily_times = [(start + timedelta(days=i)).isoformat() for i in range(past + future)]
    return {
        "utc_offset_seconds": -28800,
        "hourly": {"time": times, "temperature_2m": temps, "precipitation": [0.0] * len(times)},
        "daily": {
            "time": daily_times,
            "temperature_2m_min": [40.0] * len(daily_times),
            "temperature_2m_max": [50.0] * len(daily_times),
            "precipitation_sum": [0.0] * len(daily_times),
        },
    }


def _histories(season_start_year: int) -> list[tuple[str, dict]]:
    out = []
    for y in range(season_start_year - build_data.HISTORY_YEARS, season_start_year):
        start = date(y, 11, 1)
        end = date(y + 1, 3, 31)
        out.append((build_data.season_label(start), _archive(start, end)))
    return out


class CalendarTests(unittest.TestCase):
    def test_season_start(self):
        self.assertEqual(build_data.season_start_for(date(2026, 11, 1)), date(2026, 11, 1))
        self.assertEqual(build_data.season_start_for(date(2026, 12, 23)), date(2026, 11, 1))
        self.assertEqual(build_data.season_start_for(date(2027, 3, 31)), date(2026, 11, 1))
        self.assertEqual(build_data.season_start_for(date(2027, 4, 1)), date(2026, 11, 1))
        self.assertEqual(build_data.season_start_for(date(2026, 10, 15)), date(2025, 11, 1))

    def test_active_season(self):
        self.assertTrue(build_data.is_chill_season_active(date(2026, 11, 1)))
        self.assertTrue(build_data.is_chill_season_active(date(2027, 1, 15)))
        self.assertTrue(build_data.is_chill_season_active(date(2027, 3, 31)))
        self.assertFalse(build_data.is_chill_season_active(date(2027, 4, 1)))
        self.assertFalse(build_data.is_chill_season_active(date(2026, 10, 31)))

    def test_season_dates_non_leap(self):
        dates = build_data.dates_between(date(2026, 11, 1), date(2027, 3, 31))
        self.assertEqual(len(dates), 151)
        self.assertEqual(dates[0], date(2026, 11, 1))
        self.assertEqual(dates[-1], date(2027, 3, 31))
        self.assertEqual(build_data.season_label(date(2026, 11, 1)), "2026-27")

    def test_season_dates_leap(self):
        dates = build_data.dates_between(date(2027, 11, 1), date(2028, 3, 31))
        self.assertEqual(len(dates), 152)
        self.assertIn(date(2028, 2, 29), dates)


class WeatherMathTests(unittest.TestCase):
    def test_hour_thresholds(self):
        self.assertEqual(build_data.hour_counts(44.9)["chill"], 1)
        self.assertEqual(build_data.hour_counts(45.0)["chill"], 0)
        self.assertEqual(build_data.hour_counts(32.0)["freeze"], 1)
        self.assertEqual(build_data.hour_counts(32.1)["freeze"], 0)
        self.assertEqual(build_data.hour_counts(29.3)["green"], 1)
        self.assertEqual(build_data.hour_counts(29.4)["green"], 0)
        self.assertEqual(build_data.hour_counts(14.0)["dormant"], 1)
        self.assertEqual(build_data.hour_counts(14.1)["dormant"], 0)
        cold = build_data.hour_counts(10.0)
        self.assertEqual(cold, {"chill": 1, "freeze": 1, "green": 1, "dormant": 1})

    def test_daily_metrics(self):
        times = ["2026-11-01T00:00", "2026-11-01T01:00", "2026-11-01T02:00", "2026-11-02T00:00"]
        temps = [44.0, 32.0, 50.0, 29.0]
        precip = [0.1, 0.2, None, 0.0]
        out = build_data.daily_metrics(times, temps, precip)
        day1 = out["2026-11-01"]
        self.assertEqual(day1["hours"], 3)
        self.assertEqual(day1["chill"], 2)
        self.assertEqual(day1["freeze"], 1)
        self.assertEqual(day1["green"], 0)
        self.assertEqual(day1["min"], 32.0)
        self.assertEqual(day1["max"], 50.0)
        self.assertAlmostEqual(day1["precip"], 0.3)
        self.assertEqual(out["2026-11-02"]["chill"], 1)
        self.assertEqual(out["2026-11-02"]["freeze"], 1)
        self.assertEqual(out["2026-11-02"]["green"], 1)

    def test_align_daily_chill_matches_month_day_and_fills_feb_29(self):
        hist_daily = {
            "2020-02-28": {"chill": 10},
            "2020-03-01": {"chill": 20},
            "2019-11-01": {"chill": 5},
        }
        dates = [date(2027, 11, 1), date(2028, 2, 28), date(2028, 2, 29), date(2028, 3, 1)]
        aligned = build_data.align_daily_chill(hist_daily, dates)
        self.assertEqual(aligned, [5.0, 10.0, 15.0, 20.0])

    def test_project_target(self):
        dates = ["2027-01-01", "2027-01-02", "2027-01-03", "2027-01-04"]
        observed = [100, 200, None, None]
        pmin = [None, None, 250, 300]
        pmed = [None, None, 320, 400]
        pmax = [None, None, 380, 450]
        reached = build_data.project_target(150, observed, pmin, pmed, pmax, dates)
        self.assertEqual(reached["status"], "reached")
        self.assertEqual(reached["date"], dates[1])
        projected = build_data.project_target(350, observed, pmin, pmed, pmax, dates)
        self.assertEqual(projected, {"status": "projected", "date": dates[3],
                                     "earliest": dates[2], "latest": None})
        never = build_data.project_target(999, observed, pmin, pmed, pmax, dates)
        self.assertEqual(never["status"], "not_reached")
        self.assertIsNone(never["date"])


class PayloadTests(unittest.TestCase):
    def test_active_season_payload(self):
        today = date(2026, 12, 23)
        now_utc = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)  # 12:00 PST
        forecast = _forecast(today)
        current_archive = _archive(date(2026, 11, 1), today)
        payload = build_data.build_payload(forecast, current_archive, _histories(2026), now_utc=now_utc)

        self.assertEqual(payload["season"]["label"], "2026-27")
        self.assertTrue(payload["season"]["active"])
        self.assertEqual(payload["season"]["today_index"], 52)

        current = payload["current"]
        # Nov 1 through Dec 22 = 52 full days; Dec 23 through 12:00 = 12 chill hours.
        self.assertEqual(current["chill_hours"], 53 * 12)
        self.assertEqual(current["freezing_hours"], 0)
        self.assertEqual(current["lowest_f"], 40.0)
        self.assertEqual(current["typical_at_date"], 53 * 12)
        self.assertEqual(current["vs_typical"], 0.0)
        self.assertEqual(current["projected_total"], 151 * 12)
        self.assertEqual(current["typical_total"], 151 * 12)
        self.assertEqual(current["observed_through"], "2026-12-23T12:00")
        self.assertFalse(current["season_complete"])

        self.assertEqual(len(payload["forecast_daily"]), 16)
        self.assertEqual(payload["forecast_daily"][0]["date"], "2026-12-23")
        self.assertEqual(payload["forecast_daily"][0]["chill_hours"], 12)
        self.assertEqual(payload["forecast_daily"][-1]["date"], "2027-01-07")

        chart = payload["chart"]
        self.assertEqual(len(chart["dates"]), 151)
        self.assertEqual(chart["observed"][52], 53 * 12)
        self.assertEqual(chart["observed"][51], 52 * 12)
        self.assertIsNone(chart["observed"][53])
        self.assertEqual(chart["projected_median"][52], 53 * 12)
        self.assertEqual(chart["projected_median"][-1], 151 * 12)
        self.assertIsNone(chart["projected_min"][51])
        self.assertEqual(chart["typical"][-1], 151 * 12)
        self.assertEqual(payload["history"]["median_total"], 151 * 12)
        self.assertEqual(payload["history"]["years"], 10)

        green_low = payload["targets"]["green"]["projection"]["low"]
        self.assertEqual(green_low, {"status": "projected", "date": "2027-01-14",
                                     "earliest": "2027-01-14", "latest": "2027-01-14"})
        green_high = payload["targets"]["green"]["projection"]["high"]
        self.assertEqual(green_high["date"], "2027-01-23")
        self.assertTrue(payload["targets"]["red"]["provisional"])
        red_low = payload["targets"]["red"]["projection"]["low"]
        # 636 observed + 12 per day: 700 h is reached after 6 days (Jan 1 is index 61).
        self.assertEqual(red_low["date"], "2026-12-29")

        # Data must be JSON serialisable.
        json.dumps(payload)

    def test_off_season_payload(self):
        today = date(2027, 4, 15)
        now_utc = datetime(2027, 4, 15, 19, 0, tzinfo=timezone.utc)  # 12:00 PDT
        forecast = _forecast(today)
        forecast["utc_offset_seconds"] = -25200
        current_archive = _archive(date(2026, 11, 1), date(2027, 3, 31))
        payload = build_data.build_payload(forecast, current_archive, _histories(2026), now_utc=now_utc)

        self.assertEqual(payload["season"]["label"], "2026-27")
        self.assertFalse(payload["season"]["active"])
        self.assertEqual(payload["season"]["today_index"], 150)
        current = payload["current"]
        self.assertTrue(current["season_complete"])
        self.assertEqual(current["chill_hours"], 151 * 12)
        self.assertEqual(current["projected_total"], 151 * 12)
        self.assertEqual(current["observed_through"], "2027-03-31T23:00")
        self.assertEqual(len(payload["forecast_daily"]), 16)
        self.assertEqual(payload["forecast_daily"][0]["date"], "2027-04-15")
        chart = payload["chart"]
        self.assertEqual(chart["observed"][-1], 151 * 12)
        self.assertTrue(all(v is None for v in chart["projected_median"]))
        self.assertTrue(all(v is None for v in chart["projected_min"]))
        self.assertTrue(all(v is None for v in chart["projected_max"]))
        green_low = payload["targets"]["green"]["projection"]["low"]
        self.assertEqual(green_low["status"], "reached")
        self.assertEqual(green_low["date"], "2027-01-14")


class FetchAndSliceTests(unittest.TestCase):
    def test_season_windows_active(self):
        windows = build_data.season_windows(date(2026, 11, 1), True, date(2026, 12, 23))
        self.assertEqual(len(windows), 11)
        self.assertEqual(windows[0], ("2016-17", date(2016, 11, 1), date(2017, 3, 31)))
        self.assertEqual(windows[-2], ("2025-26", date(2025, 11, 1), date(2026, 3, 31)))
        self.assertEqual(windows[-1], ("2026-27", date(2026, 11, 1), date(2026, 12, 23)))
        self.assertTrue(all(end >= start for _, start, end in windows))

    def test_season_windows_off_season(self):
        windows = build_data.season_windows(date(2026, 11, 1), False, date(2027, 6, 15))
        self.assertEqual(windows[-1], ("2026-27", date(2026, 11, 1), date(2027, 3, 31)))

    def test_slice_hourly_archive_keeps_only_window(self):
        times = ["2026-10-31T23:00", "2026-11-01T00:00", "2026-11-01T23:00", "2026-11-02T00:00"]
        archive = {"hourly": {"time": times, "temperature_2m": [50.0, 41.0, 40.0, 39.0]}}
        sliced = build_data.slice_hourly_archive(archive, date(2026, 11, 1), date(2026, 11, 1))
        self.assertEqual(sliced["hourly"]["time"], ["2026-11-01T00:00", "2026-11-01T23:00"])
        self.assertEqual(sliced["hourly"]["temperature_2m"], [41.0, 40.0])
        self.assertEqual(len(archive["hourly"]["time"]), 4)

    def test_sliced_combined_archive_matches_single_season(self):
        start = date(2016, 11, 1)
        end = date(2017, 3, 31)
        before = _hourly_season(date(2016, 10, 1), date(2016, 10, 31))
        current = _hourly_season(start, end)
        after = _hourly_season(date(2017, 4, 1), date(2017, 4, 30))
        times = before + current + after
        combined = {"hourly": {"time": times, "temperature_2m": _temps_for_times(times)}}
        sliced = build_data.slice_hourly_archive(combined, start, end)
        self.assertEqual(sliced["hourly"], _archive(start, end)["hourly"])

    def test_fetch_json_retries_rate_limit_and_succeeds(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return b'{"ok": true}'

        calls = []

        def fake_urlopen(req, timeout):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
            return FakeResponse()

        sleeps = []
        with mock.patch.object(build_data.urllib.request, "urlopen", side_effect=fake_urlopen), \
                mock.patch.object(build_data.time, "sleep", side_effect=sleeps.append):
            result = build_data.fetch_json("https://example.test/api", {"a": 1})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertIn("a=1", calls[0])
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 3.0)
        self.assertLessEqual(sleeps[0], 61.5)

    def test_fetch_json_honours_retry_after_header(self):
        calls = []

        def fake_urlopen(req, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests",
                                         {"Retry-After": "7"}, None)

        sleeps = []
        with mock.patch.object(build_data.urllib.request, "urlopen", side_effect=fake_urlopen), \
                mock.patch.object(build_data.time, "sleep", side_effect=sleeps.append):
            with self.assertRaises(RuntimeError):
                build_data.fetch_json("https://example.test/api", {}, retries=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [7.0])

    def test_fetch_json_does_not_retry_bad_request(self):
        calls = []

        def fake_urlopen(req, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)

        with mock.patch.object(build_data.urllib.request, "urlopen", side_effect=fake_urlopen), \
                mock.patch.object(build_data.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError):
                build_data.fetch_json("https://example.test/api", {})
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
