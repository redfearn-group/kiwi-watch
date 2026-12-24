# Kiwi Chill & Frost Watch

Live page: **https://redfearn.group/kiwi-watch/**

The GitHub Pages address `https://redfearn-group.github.io/kiwi-watch/` redirects there because the account's Pages site uses the `redfearn.group` custom domain. HTTPS is enforced.

A public, daily-updated page for kiwi growers in the Marysville, California area. It tracks winter chill hours against green and red kiwifruit chilling targets and shows overnight frost risk for the next 16 nights.

It uses public weather data only. It does not contain grower-specific data, block names, costs or personnel, and it is not affiliated with or endorsed by any grower, packer or company.

## What the page shows

- **Chill hours:** hours below 45°F since November 1, with hours at or below 32°F counted separately.
- **Green target:** 900 to 1,000 hours, from published Hayward figures.
- **Red target:** 700 to 800 hours, provisional, from published figures for two other *Actinidia chinensis* cultivars. Visitors can enter their own bands; overrides stay in their browser via `localStorage`.
- **Projected dates:** the typical date each band is reached, with the range across the past 10 seasons, using this season's observed hours, the 16-day forecast and each past season's remaining daily chill.
- **Frost table:** 16-night forecast lows checked against 32°F (frost), 29°F (green buds, flowers, tender shoots) and 14°F (dormant buds).
- **Past 10 seasons:** final chill totals at the same weather grid point.
- **Light and dark themes:** dark by default. The button in the header switches between dark and light and remembers the choice in the browser via `localStorage` (`kiwi-watch-theme-v1`).
- **Accessibility:** built to WCAG 2.2 AA: keyboard-operable controls and forecast table scroller, visible focus indicators, screen-reader landmarks and labels, announced target errors and status messages, reduced-motion support, text-spacing and narrow-screen reflow, and contrast-checked light and dark palettes.

## How it updates

`.github/workflows/update.yml` runs once each morning at 13:20 UTC (5:20 AM PST, 6:20 AM PDT), and can be triggered by hand from the Actions tab.

Each run:

1. Fetches the Open-Meteo forecast and one combined historical archive (2 API calls total).
2. Rebuilds `docs/data.json`.
3. Runs the unit tests.
4. Commits `docs/data.json` only if it changed.
5. Publishes `docs/` to GitHub Pages.

Requests retry with exponential backoff and honour `Retry-After` headers, because shared GitHub Actions runner addresses can occasionally receive HTTP 429 rate limits from Open-Meteo's free tier.

The daily data commit also keeps the scheduled workflow active; GitHub pauses schedules in repositories with no activity for 60 days.

## Data and method

- Weather: [Open-Meteo](https://open-meteo.com/) forecast and historical archive APIs at 39.14° N, 121.59° W. This is a grid point near Marysville, not an on-farm sensor.
- Chill model: simple hours below 45°F, November 1 through March 31, including hours at or below freezing. It is not the Utah or Dynamic chill model.
- Seasonal alignment: past seasons are matched to the current season by month and day, so leap years stay aligned.
- Projection: observed total, plus forecast daily chill for the next 15 days, plus each past season's remaining daily chill; the median and min/max across 10 seasons form the line and fan on the chart.
- Off-season (April through October): the last completed season stays on the page, and the workflow continues to refresh the forecast table.

### Thresholds and sources

| Threshold | Meaning | Source |
| --- | --- | --- |
| 45°F | Chill hour threshold | Common chilling-hours definition; see the 2024 review in *Plants* for "below 7 °C for 700 to 1000 h" |
| 900 h / 1,000 h | Green (Hayward) | [HortScience 43(3), 2008](https://doi.org/10.21273/HORTSCI.43.3.644); [HortScience 30(4), 1995](https://doi.org/10.21273/HORTSCI.30.4.845E) |
| 700 h / 800 h | Red reference band (Golden Sunshine / Golden Dragon, *A. chinensis*) | [HortScience 43(3), 2008](https://doi.org/10.21273/HORTSCI.43.3.644) |
| 29°F (-1.5°C) | Green buds, flowers and tender shoots | [HortScience, 2024](https://doi.org/10.21273/HORTSCI17485-23), citing Davison 1990 and Hewett & Young 1981; [Scientific Reports, 2025](https://doi.org/10.1038/s41598-025-33823-9) |
| 14°F (-10°C) | Dormant buds | [Scientific Reports, 2025](https://doi.org/10.1038/s41598-025-33823-9) |

The red band is labelled provisional on the page. No published chilling requirement was found for the specific red variety grown on the site.

## Local development

Requires Python 3.10 or newer; no third-party packages.

```powershell
# Rebuild docs/data.json from Open-Meteo (about 15 seconds, 2 API calls)
python scripts/build_data.py

# Run the unit tests (no network access)
python -m unittest discover -s tests -v

# Preview the site locally
python -m http.server 8000 -d docs
# then open http://localhost:8000/
```

The builder always uses the current date and time in Pacific time. It makes 2 requests to Open-Meteo: one forecast and one archive request covering the 10 past seasons plus the current season, which is then split by season locally.

## Layout

```text
docs/                    GitHub Pages site
  index.html             Page structure
  style.css              Styling
  app.js                 Renders data.json, SVG chart, target editor, frost table
  data.json              Generated daily snapshot
  favicon.svg            Kiwi slice icon
scripts/build_data.py    Data fetch, chill maths, 10-season projection, JSON writer
tests/test_build.py      Unit tests for calendar, thresholds, alignment and payloads
.github/workflows/       Daily update, test, commit and deploy workflow
```
