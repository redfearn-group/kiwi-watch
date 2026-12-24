/* Kiwi Chill & Frost Watch: client-side rendering for docs/data.json */
(() => {
  'use strict';

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const DOWS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const BANDS = ['green', 'red'];
  const STORAGE_KEY = 'kiwi-watch-targets-v1';
  const THEME_STORAGE_KEY = 'kiwi-watch-theme-v1';
  const THEME_COLORS = { light: '#2f5a36', dark: '#0e1410' };

  const FREEZE_F = 32;
  const GREEN_TISSUE_F = 29.3;
  const DORMANT_BUD_F = 14;

  let DATA = null;
  let defaults = null;
  let statusTimer = null;
  const state = { targets: null };

  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------------------
  // Formatting helpers
  // ---------------------------------------------------------------------

  function parseISO(iso) {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d);
  }

  function fmtShort(iso) {
    const d = parseISO(iso);
    return `${MONTHS[d.getMonth()]} ${d.getDate()}`;
  }

  function fmtLong(iso) {
    const d = parseISO(iso);
    return `${DOWS[d.getDay()]}, ${MONTHS[d.getMonth()]} ${d.getDate()}`;
  }

  function fmtInt(n) {
    return Math.round(Number(n)).toLocaleString('en-US');
  }

  function fmtNum(n) {
    const v = Math.round(Number(n) * 10) / 10;
    return Number.isInteger(v) ? fmtInt(v) : v.toFixed(1);
  }

  function fmtClock(s) {
    const [datePart, timePart] = s.split('T');
    const d = parseISO(datePart);
    const [hh, mm] = (timePart || '00:00').split(':').map(Number);
    const suffix = hh >= 12 ? 'PM' : 'AM';
    const h12 = hh % 12 === 0 ? 12 : hh % 12;
    return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${h12}:${String(mm).padStart(2, '0')} ${suffix}`;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  // ---------------------------------------------------------------------
  // Theme (dark by default until the visitor picks light in this browser)
  // ---------------------------------------------------------------------

  function currentTheme() {
    return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
  }

  function updateThemeToggle() {
    const button = $('theme-toggle');
    if (!button) return;
    const next = currentTheme() === 'dark' ? 'light' : 'dark';
    const label = next === 'dark' ? 'Dark' : 'Light';
    const description = `Switch to ${next} theme`;
    button.setAttribute('aria-label', description);
    button.setAttribute('title', description);
    const text = $('theme-toggle-label');
    if (text) text.textContent = label;
  }

  function applyTheme(theme) {
    const next = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    document.documentElement.style.colorScheme = next;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', THEME_COLORS[next]);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch (err) {
      /* storage can be unavailable; the choice still applies for this visit */
    }
    updateThemeToggle();
  }

  function bindTheme() {
    const button = $('theme-toggle');
    if (button) {
      button.addEventListener('click', () => {
        applyTheme(currentTheme() === 'dark' ? 'light' : 'dark');
      });
    }
    updateThemeToggle();
  }

  // ---------------------------------------------------------------------
  // Target settings (published bands, with optional browser-only overrides)
  // ---------------------------------------------------------------------

  function validBand(v) {
    return v && Number.isInteger(v.low) && Number.isInteger(v.high)
      && v.low >= 1 && v.high <= 2000 && v.low <= v.high;
  }

  function loadTargets() {
    const base = {};
    BANDS.forEach((key) => {
      base[key] = { low: defaults[key].low, high: defaults[key].high };
    });
    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    } catch (err) {
      saved = null;
    }
    if (saved && typeof saved === 'object') {
      BANDS.forEach((key) => {
        if (validBand(saved[key])) {
          base[key] = { low: saved[key].low, high: saved[key].high };
        }
      });
    }
    return base;
  }

  function saveTargets() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state.targets));
    } catch (err) {
      /* storage can be unavailable; the session still works */
    }
  }

  function isCustom(key) {
    return state.targets[key].low !== defaults[key].low
      || state.targets[key].high !== defaults[key].high;
  }

  function clearInvalidState() {
    BANDS.forEach((key) => {
      for (const id of [`${key}-low`, `${key}-high`]) {
        const el = $(id);
        el.removeAttribute('aria-invalid');
        el.removeAttribute('aria-describedby');
      }
    });
  }

  function setStatus(message) {
    const el = $('target-status');
    if (!el) return;
    if (statusTimer !== null) {
      window.clearTimeout(statusTimer);
      statusTimer = null;
    }
    el.textContent = '';
    if (!message) return;
    statusTimer = window.setTimeout(() => {
      el.textContent = message;
      statusTimer = null;
    }, 30);
  }

  function syncForm() {
    BANDS.forEach((key) => {
      $(`${key}-low`).value = state.targets[key].low;
      $(`${key}-high`).value = state.targets[key].high;
    });
    clearInvalidState();
    showFormError('');
  }

  function showFormError(message) {
    const el = $('target-error');
    if (message) {
      el.hidden = false;
      el.textContent = message;
    } else {
      el.textContent = '';
      el.hidden = true;
    }
  }

  function bindForm() {
    const form = $('target-form');
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      if (!DATA) return;
      const parsed = {};
      let error = '';
      let invalid = [];
      for (const key of BANDS) {
        const label = DATA.targets[key].label;
        const lowEl = $(`${key}-low`);
        const highEl = $(`${key}-high`);
        const low = Number(lowEl.value);
        const high = Number(highEl.value);
        if (!Number.isInteger(low)) {
          error = `${label} lower band needs a whole number of hours.`;
          invalid = [lowEl];
          break;
        }
        if (!Number.isInteger(high)) {
          error = `${label} upper band needs a whole number of hours.`;
          invalid = [highEl];
          break;
        }
        if (low < 1 || low > 2000) {
          error = `${label} lower band must be between 1 and 2,000 hours.`;
          invalid = [lowEl];
          break;
        }
        if (high < 1 || high > 2000) {
          error = `${label} upper band must be between 1 and 2,000 hours.`;
          invalid = [highEl];
          break;
        }
        if (low > high) {
          error = `${label}: the lower band cannot be higher than the upper band.`;
          invalid = [lowEl, highEl];
          break;
        }
        parsed[key] = { low, high };
      }
      clearInvalidState();
      if (error) {
        showFormError(error);
        invalid.forEach((el) => {
          el.setAttribute('aria-invalid', 'true');
          el.setAttribute('aria-describedby', 'target-error');
        });
        setStatus('');
        if (invalid[0]) invalid[0].focus();
        return;
      }
      showFormError('');
      state.targets = parsed;
      saveTargets();
      renderAll();
      setStatus(`Target bands applied: Green ${fmtInt(parsed.green.low)} to ${fmtInt(parsed.green.high)} hours; Red ${fmtInt(parsed.red.low)} to ${fmtInt(parsed.red.high)} hours.`);
    });

    form.addEventListener('input', (event) => {
      if (event.target.matches('input')) {
        clearInvalidState();
        showFormError('');
      }
    });

    $('reset-targets').addEventListener('click', () => {
      if (!DATA) return;
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (err) {
        /* ignore */
      }
      BANDS.forEach((key) => {
        state.targets[key] = { low: defaults[key].low, high: defaults[key].high };
      });
      syncForm();
      renderAll();
      setStatus('Target bands reset to the published defaults.');
    });
  }

  // ---------------------------------------------------------------------
  // Target projections
  // ---------------------------------------------------------------------

  function firstReached(series, target) {
    for (let i = 0; i < series.length; i++) {
      const v = series[i];
      if (v != null && v >= target) return i;
    }
    return -1;
  }

  function projectTargetJs(target) {
    const c = DATA.chart;
    const obs = firstReached(c.observed, target);
    if (obs >= 0) {
      return { status: 'reached', date: c.dates[obs], earliest: c.dates[obs], latest: c.dates[obs] };
    }
    const med = firstReached(c.projected_median, target);
    if (med < 0) {
      return { status: 'not_reached', date: null, earliest: null, latest: null };
    }
    const maxI = firstReached(c.projected_max, target);
    const minI = firstReached(c.projected_min, target);
    return {
      status: 'projected',
      date: c.dates[med],
      earliest: maxI >= 0 ? c.dates[maxI] : null,
      latest: minI >= 0 ? c.dates[minI] : null,
    };
  }

  function describeProjection(proj) {
    if (!proj) return { main: '–', sub: '' };
    if (proj.status === 'reached') {
      return { main: fmtShort(proj.date), sub: 'Reached this season' };
    }
    if (proj.status === 'not_reached') {
      return {
        main: 'Not by Mar 31',
        sub: DATA.season.active ? 'Below target in a typical year' : 'Below target this season',
      };
    }
    let sub = 'Projected from 10 past seasons and the 16-day forecast';
    if (proj.earliest && proj.latest) {
      if (proj.earliest === proj.latest) {
        sub = 'Same date in all 10 past seasons';
      } else {
        sub = `Range ${fmtShort(proj.earliest)} to ${fmtShort(proj.latest)} across 10 past seasons`;
      }
    } else if (proj.earliest && !proj.latest) {
      sub = `Earliest ${fmtShort(proj.earliest)}; some cool seasons miss Mar 31`;
    } else if (!proj.earliest && proj.latest) {
      sub = `Latest ${fmtShort(proj.latest)}; some warm seasons miss Mar 31`;
    }
    return { main: fmtShort(proj.date), sub };
  }

  function targetStatusText(current, low, high) {
    if (current >= high) {
      const over = current - high;
      return over >= 1
        ? `Upper target cleared by ${fmtInt(over)} hours.`
        : 'Upper target reached right on the line.';
    }
    if (current >= low) {
      return `Inside the target band. ${fmtInt(high - current)} hours to the upper target.`;
    }
    return `${fmtInt(low - current)} hours to the lower target, ${fmtInt(high - current)} to the upper target.`;
  }

  // ---------------------------------------------------------------------
  // Render: header and headline stats
  // ---------------------------------------------------------------------

  function renderSeason() {
    const s = DATA.season;
    $('eyebrow-season').textContent = s.active
      ? `Winter chill season ${s.label}`
      : `Completed chill season ${s.label}`;
    $('updated-local').textContent = DATA.generated_at_local;
    $('observed-through').textContent = `${fmtClock(DATA.current.observed_through)} PT`;
  }

  function renderStats() {
    const c = DATA.current;
    $('chill-total').textContent = fmtInt(c.chill_hours);
    $('freeze-total').textContent = fmtInt(c.freezing_hours);
    $('lowest-so-far').textContent = c.lowest_f == null ? '–' : fmtNum(c.lowest_f);
    $('lowest-date').textContent = c.lowest_date ? `on ${fmtLong(c.lowest_date)}` : '';

    const delta = $('chill-delta');
    if (DATA.season.active) {
      const diff = c.vs_typical;
      if (Math.abs(diff) < 0.5) {
        delta.textContent = `Right at the 10-season median for this date (${fmtNum(c.typical_at_date)} h)`;
      } else {
        delta.textContent = `${fmtNum(Math.abs(diff))} h ${diff > 0 ? 'ahead of' : 'behind'} the 10-season median for this date (${fmtNum(c.typical_at_date)} h)`;
      }
    } else {
      const diff = c.chill_hours - c.typical_total;
      if (Math.abs(diff) < 0.5) {
        delta.textContent = `Season complete: right at the 10-season median (${fmtNum(c.typical_total)} h)`;
      } else {
        delta.textContent = `Season complete: ${fmtNum(Math.abs(diff))} h ${diff > 0 ? 'above' : 'below'} the 10-season median (${fmtNum(c.typical_total)} h)`;
      }
    }
  }

  // ---------------------------------------------------------------------
  // Render: green and red target cards
  // ---------------------------------------------------------------------

  function renderTargets() {
    const current = DATA.current.chill_hours;
    let scaleMax = Math.max(1000, state.targets.green.high, state.targets.red.high, current);
    scaleMax = Math.ceil(scaleMax / 100) * 100;
    $('scale-max-label').textContent = fmtInt(scaleMax);
    $('target-grid').innerHTML = BANDS.map((key) => targetCardHtml(key, current, scaleMax)).join('');
    renderTargetsFootnote();
  }

  function targetCardHtml(key, current, scaleMax) {
    const spec = DATA.targets[key];
    const band = state.targets[key];
    const custom = isCustom(key);
    const projection = custom
      ? { low: projectTargetJs(band.low), high: projectTargetJs(band.high) }
      : spec.projection;
    const lowP = describeProjection(projection.low);
    const highP = describeProjection(projection.high);

    const fillPct = clamp((current / scaleMax) * 100, 0, 100);
    const bandLeft = clamp((band.low / scaleMax) * 100, 0, 100);
    const bandWidth = clamp(((band.high - band.low) / scaleMax) * 100, 0, 100 - bandLeft);

    let badgeClass = 'badge-published';
    let badgeText = 'Published band';
    if (custom) {
      badgeClass = 'badge-custom';
      badgeText = 'Your numbers';
    } else if (spec.provisional) {
      badgeClass = 'badge-provisional';
      badgeText = 'Provisional band';
    }

    const status = targetStatusText(current, band.low, band.high);
    const aria = `${spec.label} chilling target: ${fmtInt(band.low)} to ${fmtInt(band.high)} hours. ${fmtInt(current)} hours accumulated so far, ${Math.round(fillPct)} percent of the scale.`;

    return `
      <article class="target-card target-${key}">
        <div class="target-top">
          <div>
            <p class="target-kicker">${spec.label} &middot; ${spec.variety}</p>
            <h3 class="target-range">${fmtInt(band.low)}&ndash;${fmtInt(band.high)}<span>h</span></h3>
          </div>
          <span class="badge ${badgeClass}">${badgeText}</span>
        </div>
        <p class="target-status">${status}</p>
        <div class="progress" role="img" aria-label="${aria}">
          <div class="progress-band" style="left:${bandLeft.toFixed(2)}%; width:${bandWidth.toFixed(2)}%"></div>
          <div class="progress-fill" style="width:${fillPct.toFixed(2)}%"></div>
        </div>
        <div class="progress-scale"><span>0 h</span><span>${fmtInt(scaleMax)} h scale</span></div>
        <dl class="target-dates">
          <div class="date-row">
            <dt>Lower target <span>${fmtInt(band.low)} h</span></dt>
            <dd><strong>${lowP.main}</strong><span>${lowP.sub}</span></dd>
          </div>
          <div class="date-row">
            <dt>Upper target <span>${fmtInt(band.high)} h</span></dt>
            <dd><strong>${highP.main}</strong><span>${highP.sub}</span></dd>
          </div>
        </dl>
        <p class="target-basis">${spec.basis}</p>
      </article>`;
  }

  function renderTargetsFootnote() {
    const anyCustom = BANDS.some(isCustom);
    $('targets-footnote').textContent =
      'Green bands come from published Hayward figures. The red band is provisional: 700 to 800 hours comes from two other Actinidia chinensis cultivars, not a published requirement for the specific red variety on this site. '
      + (anyCustom
        ? 'Custom numbers are active in this browser and are being used for the dates and chart.'
        : 'If the growing program uses different numbers, enter them above; they stay in this browser.');
  }

  // ---------------------------------------------------------------------
  // Render: chill curve SVG
  // ---------------------------------------------------------------------

  function pathFor(series, from, to, x, y) {
    let d = '';
    let pen = false;
    for (let i = from; i <= to; i++) {
      const v = series[i];
      if (v == null || !isFinite(v)) {
        pen = false;
        continue;
      }
      d += `${pen ? 'L' : 'M'} ${x(i).toFixed(1)} ${y(v).toFixed(1)} `;
      pen = true;
    }
    return d.trim();
  }

  function renderChart() {
    const c = DATA.chart;
    const host = $('chill-chart');
    const dates = c.dates;
    const n = dates.length;
    const tIdx = c.today_index;
    const active = DATA.season.active;

    const targetHighs = BANDS.map((k) => state.targets[k].high);
    const allVals = [
      ...c.typical, ...c.observed, ...c.projected_median,
      ...c.projected_min, ...c.projected_max,
      DATA.current.chill_hours, ...targetHighs,
    ].filter((v) => typeof v === 'number' && isFinite(v));
    const rawMax = Math.max(1000, ...allVals);
    const yMax = Math.ceil(rawMax / 250) * 250;

    // Match the viewBox to the rendered width so 10-12px SVG labels stay that
    // size on phones instead of shrinking with a fixed 840-unit drawing.
    const W = Math.round(clamp(host.clientWidth || 840, 300, 840));
    const narrow = W < 520;
    const H = narrow ? 300 : 390;
    const L = narrow ? 40 : 54;
    const R = narrow ? 88 : 132;
    const T = narrow ? 16 : 24;
    const B = narrow ? 38 : 48;
    const pw = W - L - R;
    const ph = H - T - B;
    const x = (i) => L + (i / (n - 1)) * pw;
    const y = (v) => T + ph - (v / yMax) * ph;
    const gridStep = yMax > 2000 ? 500 : (narrow ? 500 : 250);

    let s = `<svg class="${narrow ? 'is-narrow' : ''}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">`;

    // Horizontal grid and y-axis labels.
    for (let v = 0; v <= yMax; v += gridStep) {
      const yy = y(v).toFixed(1);
      s += `<line class="grid-line" x1="${L}" x2="${L + pw}" y1="${yy}" y2="${yy}"/>`;
      s += `<text class="axis-text" x="${L - 10}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${v === 0 ? '0' : fmtInt(v)}</text>`;
    }

    // Month bands along the x-axis.
    const segments = [];
    let segStart = 0;
    for (let i = 1; i <= n; i++) {
      if (i === n || dates[i].slice(0, 7) !== dates[i - 1].slice(0, 7)) {
        const month = Number(dates[segStart].slice(5, 7));
        segments.push({ start: segStart, end: i - 1, label: MONTHS[month - 1] });
        segStart = i;
      }
    }
    for (const seg of segments) {
      if (seg.start > 0) {
        const xx = x(seg.start).toFixed(1);
        s += `<line class="month-line" x1="${xx}" x2="${xx}" y1="${T}" y2="${T + ph}"/>`;
      }
      const mid = (x(seg.start) + x(seg.end)) / 2;
      s += `<text class="month-text" x="${mid.toFixed(1)}" y="${H - (narrow ? 14 : 18)}" text-anchor="middle">${seg.label}</text>`;
    }

    // Target bands with collision-adjusted labels in the right margin.
    const labels = [];
    for (const key of BANDS) {
      const t = state.targets[key];
      const yHigh = y(t.high);
      const yLow = y(t.low);
      const top = Math.min(yHigh, yLow);
      const height = Math.max(1.5, Math.abs(yLow - yHigh));
      s += `<rect class="target-band target-band-${key}" x="${L}" y="${top.toFixed(1)}" width="${pw}" height="${height.toFixed(1)}"/>`;
      s += `<line class="target-line target-line-${key}" x1="${L}" x2="${L + pw}" y1="${yHigh.toFixed(1)}" y2="${yHigh.toFixed(1)}"/>`;
      s += `<line class="target-line target-line-${key}" x1="${L}" x2="${L + pw}" y1="${yLow.toFixed(1)}" y2="${yLow.toFixed(1)}"/>`;
      labels.push({
        key,
        y: top + height / 2,
        title: `${DATA.targets[key].label} target`,
        value: `${fmtInt(t.low)}–${fmtInt(t.high)} h`,
      });
    }
    labels.sort((a, b) => a.y - b.y);
    const labelGap = narrow ? 30 : 34;
    for (let i = 1; i < labels.length; i++) {
      if (labels[i].y < labels[i - 1].y + labelGap) labels[i].y = labels[i - 1].y + labelGap;
    }
    const labelX = L + pw + (narrow ? 10 : 12);
    for (const lb of labels) {
      const ly = clamp(lb.y, T + 14, T + ph - (narrow ? 16 : 20));
      s += `<text class="band-label-title band-label-${lb.key}" x="${labelX}" y="${(ly - 3).toFixed(1)}">${lb.title}</text>`;
      s += `<text class="band-label-value" x="${labelX}" y="${(ly + 10).toFixed(1)}">${lb.value}</text>`;
    }

    // Projected range fan.
    const pIdx = [];
    for (let i = tIdx; i < n; i++) {
      if (c.projected_min[i] != null && c.projected_max[i] != null) pIdx.push(i);
    }
    if (pIdx.length > 1) {
      let d = `M ${x(pIdx[0]).toFixed(1)} ${y(c.projected_max[pIdx[0]]).toFixed(1)} `;
      for (let j = 1; j < pIdx.length; j++) {
        d += `L ${x(pIdx[j]).toFixed(1)} ${y(c.projected_max[pIdx[j]]).toFixed(1)} `;
      }
      for (let j = pIdx.length - 1; j >= 0; j--) {
        d += `L ${x(pIdx[j]).toFixed(1)} ${y(c.projected_min[pIdx[j]]).toFixed(1)} `;
      }
      d += 'Z';
      s += `<path class="projection-fan" d="${d}"/>`;
      for (const series of [c.projected_max, c.projected_min]) {
        const boundD = pathFor(series, pIdx[0], pIdx[pIdx.length - 1], x, y);
        if (boundD) s += `<path class="projection-bound" d="${boundD}"/>`;
      }
    }

    // Typical season line.
    const typicalD = pathFor(c.typical, 0, n - 1, x, y);
    if (typicalD) {
      s += `<path class="typical-line" d="${typicalD}"/>`;
    }

    // Today marker.
    const tx = x(tIdx);
    s += `<line class="today-line" x1="${tx.toFixed(1)}" x2="${tx.toFixed(1)}" y1="${T}" y2="${T + ph}"/>`;
    if (active) {
      s += `<text class="today-label" x="${tx.toFixed(1)}" y="${(T + ph - 8).toFixed(1)}" text-anchor="middle">Today</text>`;
    }

    // Projected median.
    const projD = pathFor(c.projected_median, tIdx, n - 1, x, y);
    if (projD) {
      s += `<path class="projected-line" d="${projD}"/>`;
    }

    // Observed line.
    const obsD = pathFor(c.observed, 0, tIdx, x, y);
    if (obsD) {
      s += `<path class="observed-line" d="${obsD}"/>`;
    }

    // Endpoint dot and value.
    const endVal = c.observed[tIdx];
    if (endVal != null) {
      const ex = x(tIdx);
      const ey = y(endVal);
      s += `<circle class="endpoint-dot" cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="5"/>`;
      const nearEnd = tIdx >= n - 14;
      const labelXEnd = nearEnd ? ex - 11 : ex + 11;
      const anchor = nearEnd ? 'end' : 'start';
      s += `<text class="endpoint-label" x="${labelXEnd.toFixed(1)}" y="${(ey - 11).toFixed(1)}" text-anchor="${anchor}">${fmtInt(endVal)} h</text>`;
    }

    s += '</svg>';
    host.innerHTML = s;

    const cnow = DATA.current;
    const aria = active
      ? `Cumulative chill hours from November 1 through March 31. Observed through today: ${fmtInt(cnow.chill_hours)} hours. Ten-season median for this date: ${fmtNum(cnow.typical_at_date)} hours. Projected season total: ${fmtInt(cnow.projected_total)} hours. The shaded fan and its dotted edges show the range across the ten past seasons.`
      : `Completed season chill hours: ${fmtInt(cnow.chill_hours)} hours against a ten-season median of ${fmtInt(cnow.typical_total)} hours.`;
    host.setAttribute('aria-label', aria);

    if (active) {
      $('chart-summary').textContent =
        `${fmtInt(cnow.chill_hours)} hours so far, ${fmtInt(cnow.projected_total)} projected by March 31. `
        + `The 10-season median is ${fmtInt(cnow.typical_total)} hours.`;
      $('chart-caption').textContent =
        `Observed through ${fmtClock(cnow.observed_through)} PT. The dotted line uses this season's total, the 16-day forecast and each past season's remaining daily chill; `
        + 'the shaded fan is the range across the 10 seasons.';
    } else {
      $('chart-summary').textContent =
        `Season complete: ${fmtInt(cnow.chill_hours)} hours, against a 10-season median of ${fmtInt(cnow.typical_total)} hours.`;
      $('chart-caption').textContent =
        'The completed season is shown in solid green against the median of the 10 past seasons at this weather point.';
    }
  }

  // ---------------------------------------------------------------------
  // Render: past 10 seasons
  // ---------------------------------------------------------------------

  function renderHistory() {
    const h = DATA.history;
    const max = Math.max(1, ...h.seasons.map((s) => s.total));
    $('history-bars').innerHTML = h.seasons.map((s) => {
      const height = Math.max(6, Math.round((s.total / max) * 66));
      const pct = Math.max(2, Math.round((s.total / max) * 100));
      const peak = s.total === h.max_total ? ' hist-peak' : '';
      const short = s.label.replace(/^20/, '');
      return `<div class="hist-col${peak}" role="listitem" aria-label="${s.label}: ${fmtInt(s.total)} chill hours" title="${s.label}: ${fmtInt(s.total)} chill hours">`
        + `<span class="hist-value">${fmtInt(s.total)}</span>`
        + `<span class="hist-bar" style="--bar-h:${height}px; --bar-pct:${pct}%"></span>`
        + `<span class="hist-label">${short}</span></div>`;
    }).join('');
    $('history-note').textContent =
      `Median ${fmtInt(h.median_total)} h · range ${fmtInt(h.min_total)} to ${fmtInt(h.max_total)} h · ${h.label.replace(/-/g, '\u2011')}`;
  }

  // ---------------------------------------------------------------------
  // Render: frost watch
  // ---------------------------------------------------------------------

  function renderFrost() {
    const rows = DATA.forecast_daily;
    const today = DATA.season.today;
    if (!rows.length) return;

    let lowest = rows[0];
    for (const r of rows) {
      if (r.min < lowest.min) lowest = r;
    }
    const frostNights = rows.filter((r) => r.min <= FREEZE_F).length;
    const greenNights = rows.filter((r) => r.min <= GREEN_TISSUE_F).length;
    const dormantNights = rows.filter((r) => r.min <= DORMANT_BUD_F).length;

    const chipData = [
      { label: 'Lowest forecast low', value: `${fmtNum(lowest.min)}<small>&deg;F</small>`, sub: fmtLong(lowest.date) },
      { label: 'Frost nights', value: `${frostNights}<small>of ${rows.length}</small>`, sub: 'Lows at or below 32&deg;F' },
      { label: 'At or below 29.3&deg;F', value: `${greenNights}<small>${greenNights === 1 ? 'night' : 'nights'}</small>`, sub: 'Green-tissue threshold (about 29&deg;F)' },
      { label: 'At or below 14&deg;F', value: `${dormantNights}<small>${dormantNights === 1 ? 'night' : 'nights'}</small>`, sub: 'Dormant-bud threshold' },
    ];
    $('frost-chips').innerHTML = chipData.map((c) =>
      `<div class="chip"><p class="chip-label">${c.label}</p><p class="chip-value">${c.value}</p><p class="chip-sub">${c.sub}</p></div>`
    ).join('');

    let bannerClass = 'banner-calm';
    let title;
    let text;
    if (!DATA.season.active) {
      title = 'Chill season complete';
      text = `Final chill total: ${fmtInt(DATA.current.chill_hours)} hours. The forecast table and thresholds stay up for reference; the next chill season begins November 1.`;
    } else if (dormantNights > 0) {
      bannerClass = 'banner-alert';
      title = 'Dormant-bud cold in the forecast';
      text = `The forecast low reaches ${fmtNum(lowest.min)}°F on ${fmtLong(lowest.date)}, at or below the 14°F threshold where dormant buds can be damaged. Have frost protection ready and check for bud or wood damage after the cold passes.`;
    } else if (greenNights > 0) {
      bannerClass = 'banner-watch';
      title = 'Below the 29.3°F green-tissue threshold';
      text = `The forecast low reaches ${fmtNum(lowest.min)}°F on ${fmtLong(lowest.date)}, at or below 29.3°F (about 29°F) where buds, flowers and tender shoots can be damaged. Winter-dormant vines are not harmed at these lows. Protect any green tissue if buds have broken on the ranch.`;
    } else if (frostNights > 0) {
      title = 'Frost in the forecast, harmless while vines are dormant';
      text = `The lowest forecast low is ${fmtNum(lowest.min)}°F on ${fmtLong(lowest.date)}, with ${frostNights} ${frostNights === 1 ? 'night' : 'nights'} at or below 32°F. No night in the next ${rows.length} reaches the 29.3°F green-tissue threshold. Dormant buds are safe at these lows; the green-tissue line matters after budbreak.`;
    } else {
      title = `No frost in the next ${rows.length} nights`;
      text = `The lowest forecast low is ${fmtNum(lowest.min)}°F on ${fmtLong(lowest.date)}. Every night stays above 32°F and clear of the 29.3°F green-tissue threshold.`;
    }
    $('frost-banner').className = `frost-banner ${bannerClass}`;
    $('frost-banner').innerHTML =
      `<span class="banner-icon" aria-hidden="true">&#10052;</span>`
      + `<div><p class="banner-title">${title}</p><p class="banner-text">${text}</p></div>`;

    $('frost-rows').innerHTML = rows.map((r) => {
      const d = parseISO(r.date);
      const isToday = r.date === today;
      const dayLabel = isToday ? 'Today' : DOWS[d.getDay()];
      const tempClass = r.min <= DORMANT_BUD_F ? 'temp-danger'
        : r.min <= GREEN_TISSUE_F ? 'temp-watch'
          : r.min <= FREEZE_F ? 'temp-frost' : 'temp-normal';
      let flagClass = 'flag-none';
      let flagText = 'None';
      if (r.min <= DORMANT_BUD_F) {
        flagClass = 'flag-danger';
        flagText = 'Dormant-bud threshold';
      } else if (r.min <= GREEN_TISSUE_F) {
        flagClass = 'flag-watch';
        flagText = 'Green-tissue threshold';
      } else if (r.min <= FREEZE_F) {
        flagClass = 'flag-frost';
        flagText = 'Frost';
      }
      const rain = r.precip > 0 ? Number(r.precip).toFixed(2) : '0';
      const hours = r.freeze_hours > 0 ? String(r.freeze_hours) : '<span class="hours-zero">0</span>';
      return `<tr class="${isToday ? 'row-today' : ''}">`
        + `<th scope="row"><span class="day-cell"><span class="day-name">${dayLabel}</span><span class="day-date">${fmtShort(r.date)}</span></span></th>`
        + `<td class="num low ${tempClass}">${fmtNum(r.min)}&deg;</td>`
        + `<td class="num">${Math.round(r.max)}&deg;</td>`
        + `<td class="num">${rain}</td>`
        + `<td class="num">${hours}</td>`
        + `<td><span class="flag ${flagClass}">${flagText}</span></td>`
        + '</tr>';
    }).join('');
  }

  // ---------------------------------------------------------------------
  // Render: method and sources
  // ---------------------------------------------------------------------

  function renderMethod() {
    const parts = BANDS.map((key) => {
      const spec = DATA.targets[key];
      const band = state.targets[key];
      const custom = isCustom(key);
      const status = custom
        ? 'custom numbers active in this browser'
        : spec.provisional ? 'provisional band' : 'published band';
      return `${spec.label} (${spec.variety}), ${status}: ${fmtInt(band.low)} to ${fmtInt(band.high)} hours. ${spec.basis}`;
    });
    $('method-targets').textContent = parts.join(' ');

    const h = DATA.history;
    $('method-projection').textContent =
      `Each of the past ${h.years} seasons (${h.label.replace(/-/g, '\u2011')}) was measured at the same grid point from November 1 through March 31. `
      + 'This season\'s observed hours are combined with the 16-day forecast and each past season\'s remaining daily chill. '
      + 'The typical date is the median of those seasons; the range runs from the earliest to the latest. '
      + `Past season totals ranged from ${fmtInt(h.min_total)} to ${fmtInt(h.max_total)} hours, with a median of ${fmtInt(h.median_total)}.`;

    $('source-list').innerHTML = DATA.sources.map((src) =>
      `<li><a href="${src.url}" target="_blank" rel="noopener noreferrer">${src.title}<span class="sr-only"> (opens in new tab)</span></a> `
      + `<span class="source-meta">${src.journal}</span></li>`
    ).join('');
  }

  // ---------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------

  function renderAll() {
    renderSeason();
    renderStats();
    renderTargets();
    renderChart();
    renderHistory();
    renderFrost();
    renderMethod();
  }

  function showLoadError() {
    $('eyebrow-season').textContent = 'Data unavailable';
    $('updated-local').textContent = 'unavailable';
    $('observed-through').textContent = '–';
    const host = $('chill-chart');
    host.removeAttribute('role');
    host.removeAttribute('aria-label');
    const p = document.createElement('p');
    p.className = 'load-error';
    p.setAttribute('role', 'alert');
    p.textContent = 'Could not load the latest weather data. Reload the page in a moment.';
    host.replaceChildren(p);
    $('chart-caption').textContent = 'The data file docs/data.json could not be loaded.';
  }

  function bindTableRegion() {
    const wrap = document.querySelector('.table-wrap');
    if (!wrap) return;
    wrap.addEventListener('focus', () => {
      if (!wrap.matches(':focus-visible')) return;
      const masthead = document.querySelector('.masthead');
      const headerBottom = masthead ? masthead.getBoundingClientRect().bottom : 0;
      const topLimit = headerBottom + 12;
      const bottomLimit = window.innerHeight - 12;
      const rect = wrap.getBoundingClientRect();
      if (rect.top < topLimit || rect.bottom > bottomLimit) {
        window.scrollTo({ top: Math.max(0, window.scrollY + rect.top - topLimit), behavior: 'instant' });
      }
    });
  }

  function debounce(fn, ms) {
    let timer = null;
    return () => {
      clearTimeout(timer);
      timer = setTimeout(fn, ms);
    };
  }

  async function init() {
    bindTheme();
    bindForm();
    bindTableRegion();
    window.addEventListener('resize', debounce(() => {
      if (DATA) renderChart();
    }, 150));
    try {
      const res = await fetch('data.json', { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      DATA = await res.json();
    } catch (err) {
      showLoadError();
      return;
    }
    defaults = {};
    BANDS.forEach((key) => {
      defaults[key] = { low: DATA.targets[key].low, high: DATA.targets[key].high };
    });
    state.targets = loadTargets();
    syncForm();
    renderAll();
    document.body.classList.add('is-ready');
  }

  init();
})();
