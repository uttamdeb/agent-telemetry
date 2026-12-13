/* Replay 2026 scenes: the Desk Cut drawn on a 1080×1920 canvas, frame by frame.
   draw(ctx, scene, t, profile, opts) paints one frame at t seconds into the scene.
   Every value comes from the profile /api/replay returns; nothing here is sample data.
   Loaded before replay.js; the tests load it in Node with a stub canvas. */
(function (root) {
"use strict";

const W = 1080, H = 1920;
const INK = "#132925", NIGHT = "#101F24", WHITE = "#FFF4DF", PAPER = "#F8EDDA", MINT = "#A8ECCE",
      MINT_INK = "#176D59", MUTED = "#A1B8B0", GRAY_INK = "#A0AAB1", OUTLINE = "#48615E", TAPE = "#E4C697",
      RED = "#AD4238", ORANGE = "#FFD7A0", DARK_STROKE = "#0C191D";
const LEDGE_Y = 1527;
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August",
                     "September", "October", "November", "December"];
// The score's accents were measured in 30 fps units; the export runs at 60.
const TIMING_FPS = 30;
const WEEK_BEATS = [14, 29, 44, 59, 74, 89, 104];
const WEEK_STICKER_BEAT = 134;
const DAY_MINUTES = 24 * 60;

/* ------------------------------------------------------------ fonts */
const FAMILY = {
  big: '"Avenir Next Condensed", "Bahnschrift", "Arial Narrow", "Roboto Condensed", "Helvetica Neue", Arial, sans-serif',
  bold: '"Avenir Next", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
  black: '"Avenir Next", "Segoe UI Black", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
  ink: '"Bradley Hand", "Segoe Print", "Ink Free", "Comic Sans MS", cursive',
  mono: 'Menlo, "Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace',
};
const WEIGHT = {big: 800, bold: 700, black: 800, ink: 700, mono: 400};
const fontOf = (kind, size) => `${WEIGHT[kind]} ${Math.max(1, Math.round(size))}px ${FAMILY[kind]}`;
function setFont(ctx, kind, size) {
  ctx.font = fontOf(kind, size);
  if ("fontStretch" in ctx) ctx.fontStretch = kind === "big" ? "condensed" : "normal";
}

/* ------------------------------------------------------------ helpers */
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const progress = (t, a, b) => clamp((t - a) / (b - a), 0, 1);
const ease = (t, a, b) => 1 - Math.pow(1 - progress(t, a, b), 3);
const swell = (t, a, b) => { const u = progress(t, a, b); return u * u * (3 - 2 * u); };
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const mix = (a, b, q) => {
  const x = rgb(a), y = rgb(b);
  return "rgb(" + x.map((v, i) => Math.round(v + (y[i] - v) * q)).join(",") + ")";
};
const lerp = (a, b, q) => a + (b - a) * q;
const comma = n => Math.round(n).toLocaleString("en-US");
const dayOf = s => new Date(s + "T12:00:00");
const weekday = d => (d.getDay() + 6) % 7;
const coverDate = s => { const d = dayOf(s.slice(0, 10)); return MONTHS[d.getMonth()] + " " + d.getDate(); };
/* The film covers the year up to the day it is watched (p.through), even when that day was quiet. */
const lastDay = p => { const last = p.dates[p.dates.length - 1]; return p.through && p.through > last ? p.through : last; };
const coverage = p => coverDate(p.dates[0]) + " – " + coverDate(lastDay(p)) + ", " + (p.year || 2026);
const addDays = (s, n) => { const d = dayOf(s); d.setDate(d.getDate() + n); return iso(d); };
const iso = d => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");

function compact(value) {
  for (const [div, suffix] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]]) {
    if (value >= div) return (value / div).toFixed(1).replace(/0$/, "").replace(/\.$/, "") + suffix;
  }
  return comma(value);
}
function hours(seconds) {
  const minutes = Math.floor(Math.floor(seconds) / 60), hh = Math.floor(minutes / 60), mm = minutes % 60;
  return hh ? `${hh.toLocaleString("en-US")}h ${String(mm).padStart(2, "0")}m` : `${mm}m`;
}
const splitActiveTime = s => { const m = Math.floor(Math.floor(s) / 60); return [Math.floor(m / DAY_MINUTES), m % DAY_MINUTES]; };

/* Same English-text estimate as the prototype: 3 words per 4 tokens. */
function tokenComparison(tokens) {
  const quarters = tokens * 3;
  for (const [size, unit, detail] of [[100000, "novel", "English text · 100,000 words per novel"],
                                      [300, "page", "English text · 300 words per page"],
                                      [1, "word", "Approximate English word count"]]) {
    const divisor = size * 4;
    if (quarters >= divisor || size === 1) {
      const amount = Math.floor((quarters + Math.floor(divisor / 2)) / divisor);
      const precision = Math.pow(10, Math.max(0, String(amount).length - 3));
      const rounded = Math.floor((amount + Math.floor(precision / 2)) / precision) * precision;
      return [`About ${comma(rounded)} ${rounded === 1 ? unit : unit + "s"}`, detail];
    }
  }
}

/* A project's name as recorded, with what tells two same-named projects apart. */
function projectName(p, id) {
  const e = (p.projects || {})[id];
  return e ? e.label : "";
}
/* A name inside a sentence or a small label: at most `max` columns, counting CJK and
   other wide characters as two. Cuts between whole characters (grapheme clusters, so
   Bengali conjuncts and emoji stay intact) and ends in "…". */
const WIDE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\uFF00-\uFF60\uFFE0-\uFFE6]/u;
function shortName(name, max) {
  const text = String(name || "");
  const parts = typeof Intl !== "undefined" && Intl.Segmenter
    ? Array.from(new Intl.Segmenter(undefined, {granularity: "grapheme"}).segment(text), x => x.segment)
    : Array.from(text);
  const cols = g => (WIDE.test(g) ? 2 : 1);
  if (parts.reduce((n, g) => n + cols(g), 0) <= max) return text;
  let out = "", used = 0;
  for (const g of parts) {
    if (used + cols(g) > max - 1) break;
    out += g; used += cols(g);
  }
  return out.trimEnd() + "…";
}
function projectDetail(p, id) {
  const e = (p.projects || {})[id];
  return e && e.detail ? e.detail : "";
}

/* ------------------------------------------------------------ text */
const metrics = (ctx, text) => ctx.measureText(text);
/* PIL's "t" anchor is the top of the text's own ink, not the em box. */
const ascent = (ctx, label) => ctx.measureText(label).actualBoundingBoxAscent || 0;
/* PIL-style text: anchor l/m/r + t (ascender top) or s (baseline). `fit` shrinks it. */
function txt(ctx, x, y, label, size, color, kind = "bold", anchor = "lt", fit = null, alpha = 1) {
  label = String(label);
  setFont(ctx, kind, size);
  let width = metrics(ctx, label).width;
  if (fit && width > fit) { size = Math.floor(size * fit / width); setFont(ctx, kind, size); width = metrics(ctx, label).width; }
  ctx.textAlign = anchor[0] === "l" ? "left" : anchor[0] === "r" ? "right" : "center";
  ctx.textBaseline = "alphabetic";
  const baseline = anchor[1] === "s" ? y : y + ascent(ctx, label);
  ctx.fillStyle = color;
  const prev = ctx.globalAlpha;
  if (alpha !== 1) ctx.globalAlpha = prev * alpha;
  ctx.fillText(label, x, baseline);
  ctx.globalAlpha = prev;
  return size;
}
const note = (ctx, x, y, label, size, color, fit) => txt(ctx, x, y, label, size, color, "ink", "lt", fit);
const mono = (ctx, x, y, label, size, color, anchor = "lt") => txt(ctx, x, y, label, size, color, "mono", anchor);

/* Long or mixed-script names: shrink to `min`, then wrap onto two lines, then end
   the second line with an ellipsis. Returns the lines and the size to draw them at. */
function fitLines(ctx, label, size, kind, width, minSize) {
  setFont(ctx, kind, size);
  const full = metrics(ctx, label).width;
  if (full <= width) return {size, lines: [label]};
  const shrunk = Math.floor(size * width / full);
  if (shrunk >= minSize) return {size: shrunk, lines: [label]};
  let s = Math.max(minSize, Math.floor(size * 0.62));
  for (; s >= Math.floor(minSize * 0.7); s -= 2) {
    setFont(ctx, kind, s);
    const lines = wrap(ctx, label, width, 2);
    if (lines) return {size: s, lines};
  }
  setFont(ctx, kind, s);
  const lines = wrap(ctx, label, width, 2, true);
  return {size: s, lines};
}
function wrap(ctx, label, width, maxLines, ellipsize = false) {
  const chars = Array.from(label);
  const lines = [];
  let start = 0;
  while (start < chars.length && lines.length < maxLines) {
    let end = start + 1;
    while (end <= chars.length && metrics(ctx, chars.slice(start, end).join("")).width <= width) end++;
    end--;
    if (end <= start) end = start + 1;
    if (end < chars.length) {
      // prefer a break after a space, dash, dot, slash or underscore
      for (let k = end; k > start + Math.floor((end - start) / 2); k--) {
        if (/[\s\-_./·]/.test(chars[k - 1])) { end = k; break; }
      }
    }
    lines.push(chars.slice(start, end).join("").trim());
    start = end;
  }
  if (start < chars.length) {
    if (!ellipsize) return null;
    let last = Array.from(lines[lines.length - 1]);
    while (last.length && metrics(ctx, last.join("") + "…").width > width) last.pop();
    lines[lines.length - 1] = last.join("").trimEnd() + "…";
  }
  return lines;
}
function drawLines(ctx, x, y, fitted, kind, color, lineHeight = 1.06, alpha = 1) {
  fitted.lines.forEach((line, i) => txt(ctx, x, y + i * fitted.size * lineHeight, line, fitted.size, color, kind, "lt", null, alpha));
}

function fadeText(ctx, t, delay, x, y, text, size, fg = WHITE, bg = NIGHT, kind = "bold", fit = null) {
  const q = ease(t, delay, delay + 0.5);
  if (q) txt(ctx, x, y + 26 * (1 - q), text, size, mix(bg, fg, q), kind, "lt", fit);
}

/* ------------------------------------------------------------ shapes */
function poly(ctx, pts, fill, stroke, width) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.closePath();
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width || 1; ctx.lineJoin = "miter"; ctx.stroke(); }
}
function rr(ctx, x0, y0, x1, y1, fill, radius = 24, outline = null, width = 1) {
  ctx.beginPath();
  const w = x1 - x0, h = y1 - y0, r = Math.max(0, Math.min(radius, w / 2, h / 2));
  if (ctx.roundRect) ctx.roundRect(x0, y0, w, h, r);
  else {
    ctx.moveTo(x0 + r, y0); ctx.arcTo(x1, y0, x1, y1, r); ctx.arcTo(x1, y1, x0, y1, r);
    ctx.arcTo(x0, y1, x0, y0, r); ctx.arcTo(x0, y0, x1, y0, r); ctx.closePath();
  }
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (outline) { ctx.strokeStyle = outline; ctx.lineWidth = width; ctx.stroke(); }
}
function stationery(ctx, x, y, w, h, color = PAPER, offset = 8) {
  const pts = [[x + 3, y + 7], [x + w * .27, y + 3], [x + w * .55, y + 7], [x + w - 3, y], [x + w, y + h * .45],
               [x + w - 6, y + h], [x + w * .62, y + h - 6], [x + w * .32, y + h + 2], [x, y + h - 4]];
  poly(ctx, pts.map(([a, b]) => [a + offset, b + offset + 3]), DARK_STROKE);
  poly(ctx, pts, color);
}
function tape(ctx, x, y, w = 127, h = 44) {
  poly(ctx, [[x, y + 7], [x + w - 5, y], [x + w, y + h - 8], [x + w - 10, y + h], [x + 2, y + h + 4]], TAPE);
}
function star(ctx, x, y, r, color, angle = 0, points = 4) {
  const pts = [];
  for (let i = 0; i < points * 2; i++) {
    const k = i % 2 === 0 ? 1 : .33;
    pts.push([x + Math.cos(angle + i * Math.PI / points) * r * k, y + Math.sin(angle + i * Math.PI / points) * r * k]);
  }
  poly(ctx, pts, color);
}
function tapeLine(ctx, x, y, color, width = 3) {
  ctx.beginPath();
  [[x, y + 12], [x + 13, y + 12], [x + 20, y + 1], [x + 27, y + 23], [x + 33, y + 12], [x + 44, y + 12]]
    .forEach(([a, b], i) => i ? ctx.lineTo(a, b) : ctx.moveTo(a, b));
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = "round"; ctx.lineCap = "round"; ctx.stroke();
  ctx.beginPath(); ctx.arc(x + 52, y + 12, 3, 0, Math.PI * 2); ctx.fillStyle = color; ctx.fill();
}
function dot(ctx, x, y, r, fill, stroke) {
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); }
}

/* ------------------------------------------------------------ the desk */
const backgrounds = {};
/* The lamp-lit desk with a fixed grain, built once per page (same seed every time). */
function litDesk(warm) {
  const key = warm ? "warm" : "cold";
  if (backgrounds[key]) return backgrounds[key];
  const canvas = makeCanvas(W, H), ctx = canvas.getContext("2d");
  const img = ctx.createImageData(W, H), data = img.data;
  const base = rgb("#0B181C"), lit = rgb(warm ? "#29362D" : "#1D3837"), cx = warm ? 752 : 578;
  let s = 172;
  const rand = () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
  for (let y = 0; y < H; y++) {
    const dy = (y - 680) / H;
    for (let x = 0; x < W; x++) {
      const dx = (x - cx) / W;
      const focus = clamp(1 - (dx * dx + dy * dy) * 2.3, 0, 1);
      const grain = (rand() + rand() + rand() - 1.5) * 1.8;    // ~N(0, .9)
      const i = (y * W + x) * 4;
      data[i] = clamp(base[0] + (lit[0] - base[0]) * focus + grain, 0, 255);
      data[i + 1] = clamp(base[1] + (lit[1] - base[1]) * focus + grain, 0, 255);
      data[i + 2] = clamp(base[2] + (lit[2] - base[2]) * focus + grain, 0, 255);
      data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return (backgrounds[key] = canvas);
}
let canvasFactory = (w, h) => {
  if (typeof OffscreenCanvas !== "undefined") return new OffscreenCanvas(w, h);
  const c = document.createElement("canvas"); c.width = w; c.height = h; return c;
};
const makeCanvas = (w, h) => canvasFactory(w, h);

function wordmark(ctx, p) {
  tapeLine(ctx, 86, 170, MINT);
  mono(ctx, 153, 172, "AGENTTELEMETRY", 23, MINT);
  mono(ctx, 992, 172, "REPLAY " + (p.year || 2026), 23, MUTED, "rt");
}

function cellsBetween(first, last) {
  const start = dayOf(first), end = dayOf(last), offset = weekday(start), out = [];
  const days = Math.round((end - start) / 864e5);
  for (let i = 0; i <= days; i++) out.push([addDays(first, i), Math.floor((i + offset) / 7), (i + offset) % 7]);
  return out;
}
/* One cell per date through the year so far; hollow cells are days with nothing recorded. */
function strip(ctx, t, p, mode = "all", highlight = [], reveal = [.18, 1.44]) {
  const q = ease(t, reveal[0], reveal[1]);
  if (q <= 0) return;
  const x0 = 84, y = LEDGE_Y, width = Math.max(42, 908 * q);
  const [substrate, hollow, focus] = mode === "quiet" ? ["#293E40", "#395356", "#536867"]
    : mode === "bento" ? ["#E0E7D8", "#98AAA2", MINT_INK] : ["#213A3E", OUTLINE, MINT];
  stationery(ctx, x0, y, width, 188, substrate, 5);
  const dates = p.dates, cells = cellsBetween(dates[0], lastDay(p));
  const selected = new Set(highlight);
  if (cells.length < 36 && dates.length <= 5) {
    dates.forEach((day, i) => {
      const x = 115 + i * Math.min(156, 807 / dates.length);
      if (x + 50 >= x0 + width) return;
      rr(ctx, x, y + 36, x + 58, y + 93, focus, 7);
      mono(ctx, x, y + 107, coverDate(day), 20, mode !== "bento" ? WHITE : INK);
    });
    return;
  }
  const active = new Set(dates);
  const stepX = Math.min(24, 852 / (cells[cells.length - 1][1] + 1));
  const radius = Math.min(7, stepX * .33);
  for (const [key, col, row] of cells) {
    const x = 114 + col * stepX, cy = y + 25 + row * 22;
    if (x + radius >= x0 + width) continue;
    if (!active.has(key)) { dot(ctx, x, cy, radius, null, hollow); continue; }
    const fill = mode === "cold" || (mode === "highlight" && !selected.has(key)) ? hollow : focus;
    dot(ctx, x, cy, radius, fill);
  }
}

/* ------------------------------------------------------------ scenes */
function intro(ctx, t, p, o) {
  const name = !o.sharing && o.name ? o.name : "";
  fadeText(ctx, t, .16, 89, 397, name ? `Hey, ${name}.` : "Hey, there.", 141, WHITE, NIGHT, "black", 908);
  fadeText(ctx, t, .48, 93, 596, "Your year with AI Agents", 65, MINT, NIGHT, "ink", 890);
  const a = ease(t, .61, 1.36);
  if (a) {
    const y = 1034 + (1 - a) * 87;
    stationery(ctx, 92, y, 766, 253);
    tape(ctx, 649, y - 21, 155, 52);
    txt(ctx, 123, y + 38, "REPLAY " + (p.year || 2026), 99, INK, "big", "lt", 681);
    note(ctx, 124, y + 161, coverage(p), 48, INK, 690);
  }
  strip(ctx, t, p, "cold", [], [.12, 1.33]);
}

function rhythmCaption(r) { return `${comma(r.count)} ${r.weekday} ${r.band}`; }

function days(ctx, t, p) {
  fadeText(ctx, t, .10, 89, 321, "A rhythm took shape.", 108, WHITE, NIGHT, "black", 905);
  const q = swell(t, .58, 2.04);
  if (q) txt(ctx, 80, 540 + 40 * (1 - q), comma(Math.round(q * p.dates.length)), 355, MINT, "big", "lt", 903);
  fadeText(ctx, t, .76, 94, 943, p.dates.length === 1 ? "active day" : "active days", 64, WHITE, NIGHT, "bold", 901);
  fadeText(ctx, t, 1.08, 94, 1064, p.devices === 1 ? "On one device" : `Across ${p.devices} devices`, 31, MUTED, NIGHT, "mono", 888);
  if (p.rhythm) {
    const h = ease(t, 1.34, 2.01);
    if (h) {
      const y = 1199 + 44 * (1 - h);
      stationery(ctx, 90, y, 900, 133);
      note(ctx, 121, y + 38, rhythmCaption(p.rhythm), 66, INK, 832);
    }
  }
  strip(ctx, t, p, "all", [], [.24, 2.04]);
}

function project(ctx, t, p) {
  fadeText(ctx, t, .13, 89, 309, "One familiar tab.", 120, WHITE, NIGHT, "black", 910);
  const stat = p.project, label = projectName(p, stat.id), detail = projectDetail(p, stat.id);
  const q = ease(t, .44, 1.02);
  if (q) {
    const y = 738 + 130 * (1 - q), lift = ease(t, .78, 1.34);
    stationery(ctx, 116, y - 122 * lift, 558, 154, TAPE);
    if (lift > .74) mono(ctx, 147, y - 83, "MOST REVISITED PROJECT", 23, INK);
    stationery(ctx, 87, y, 906, 428);
    tape(ctx, 816, y - 14, 122, 59);
    const r = ease(t, 1.02, 1.52);
    if (r) {
      const fitted = fitLines(ctx, label, 126, "big", 827, 64);
      const top = fitted.lines.length > 1 ? 880 : 920;
      drawLines(ctx, 122, top + 26 * (1 - r), fitted, "big", mix(PAPER, INK, r));
      if (detail) txt(ctx, 125, 1102 + 26 * (1 - r), detail, 30, mix(PAPER, INK, r), "mono", "lt", 820);
    }
  }
  fadeText(ctx, t, 1.48, 94, 1289, `${comma(stat.days)} active days`, 77, MINT, NIGHT, "ink");
  strip(ctx, t, p, "highlight", stat.dates || [], [.61, 2.15]);
}

// The reference's axis (hundreds) for busy weeks; a quiet week gets tens, so its bars
// still have height.
function graphScale(week) {
  const top = Math.max(...week.days.map(d => d.prompts));
  return top >= 100 ? Math.ceil(top / 100) * 100 : Math.max(10, Math.ceil(top / 10) * 10);
}
const gridSpacing = scale => scale >= 100 ? Math.max(50, Math.ceil(scale / 400) * 100) : scale / 2;
function weekPoints(week, frame) {
  return week.days.map((day, i) => {
    const beat = WEEK_BEATS[i], rise = swell(frame, beat - 8, beat);
    const startSplit = WEEK_BEATS[6] + i * 2, split = swell(frame, startSplit, startSplit + 14);
    return {prompts: Math.round(day.prompts * rise), featured: Math.min(Math.round(day.prompts * rise), Math.round(day.featured * split))};
  });
}
function weeklyChart(ctx, frame, week, points) {
  const x0 = 150, x1 = 992, y0 = 852, y1 = 1266, scale = graphScale(week), span = y1 - y0, step = (x1 - x0) / 7;
  rr(ctx, 82, 785, 997, 1381, "#203539", 21, "#4B6862", 2);
  mono(ctx, 105, 804, "PROMPTS PER DAY", 24, WHITE);
  const spacing = gridSpacing(scale);
  const marks = [];
  for (let v = 0; v < scale; v += spacing) marks.push(v);
  marks.push(scale);
  for (const val of marks) {
    const y = y1 - span * val / scale;
    if (y < y0) break;
    mono(ctx, 137, y - 9, String(val), 19, MUTED, "rt");
    ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1 - 20, y);
    ctx.strokeStyle = val === 0 ? "#59716E" : "#355456"; ctx.lineWidth = 2; ctx.stroke();
  }
  week.days.forEach((data, i) => {
    const point = points[i], beat = WEEK_BEATS[i];
    const x = x0 + step * (i + .5) - 4, bar = step * .51;
    const total = Math.round(span * point.prompts / scale), featured = Math.round(span * point.featured / scale);
    if (total) {
      ctx.fillStyle = GRAY_INK; ctx.fillRect(x - bar / 2, y1 - total, bar, total);
      if (featured) { ctx.fillStyle = MINT; ctx.fillRect(x - bar / 2, y1 - featured, bar, featured); }
    }
    if (frame >= beat) {
      const blip = data.prompts > 0 && data.prompts < 10 && frame < beat + 7;
      mono(ctx, x, y1 - total - 35, comma(data.prompts), 27, blip ? ORANGE : WHITE, "mt");
    }
    const d = dayOf(data.date);
    mono(ctx, x, 1290, DAY_NAMES[weekday(d)], 22, WHITE, "mt");
    mono(ctx, x, 1327, String(d.getDate()), 19, MUTED, "mt");
  });
}
function sticker(ctx, total, caption, frame) {
  const since = frame - WEEK_STICKER_BEAT;
  const scale = 1 + .14 * (1 - ease(since, 0, 4)) - .023 * (swell(since, 0, 4) - swell(since, 4, 7));
  const tilt = 8 - 11 * ease(since, 0, 7);
  ctx.save();
  ctx.translate(789, 625);
  ctx.rotate(-tilt * Math.PI / 180);
  ctx.scale(scale, scale);
  ctx.translate(-208, -118);
  stationery(ctx, 13, 26, 383, 193, PAPER, 6);
  if (since >= 2) tape(ctx, 284, 10, 84, 28);
  rr(ctx, 333, 47, 371, 74, MINT, 5, MINT_INK, 1);
  txt(ctx, 35, 52, comma(total), 102, INK, "big", "lt", 283);
  const fitted = fitLines(ctx, caption, 34, "ink", 332, 24);
  drawLines(ctx, 38, fitted.lines.length > 1 ? 150 : 161, fitted, "ink", INK, 1.0);
  ctx.restore();
}
function inkReveal(ctx, label, x, y, size, color, fraction) {
  setFont(ctx, "ink", size);
  const fitted = fitLines(ctx, label, size, "ink", 900, 26);
  const width = Math.max(...fitted.lines.map(l => { setFont(ctx, "ink", fitted.size); return metrics(ctx, l).width; }));
  if (fraction <= 0) return;
  ctx.save();
  ctx.beginPath(); ctx.rect(x - 4, y - 10, (width + 8) * fraction, fitted.size * 2.4 + 20); ctx.clip();
  drawLines(ctx, x, y + 4, fitted, "ink", color, 1.1);
  ctx.restore();
}
function publicProject(p, id) {
  const os = p.open_source;
  return Boolean(os && (os.repositories || []).some(r => (r.projects || []).includes(id)));
}
function week(ctx, t, p, o, bg) {
  const w = p.week, frame = Math.round(t * TIMING_FPS * 1e6) / 1e6;
  fadeText(ctx, t, .05, 84, 287, "Then came that week.", 100, WHITE, NIGHT, "black", 916);
  fadeText(ctx, t, .17, 92, 445, coverDate(w.first) + " – " + coverDate(w.last), 57, MINT, NIGHT, "ink");
  const points = weekPoints(w, frame), tally = points.reduce((s, x) => s + x.prompts, 0);
  if (tally) txt(ctx, 87, 545, comma(tally), 161, WHITE, "big", "lt", 448);
  fadeText(ctx, t, .25, 91, 711, "prompts", 43, MUTED);
  weeklyChart(ctx, frame, w, points);
  const featured = shortName(projectName(p, w.project), 28);
  const showProject = !o.sharing || publicProject(p, w.project);
  const legend = showProject ? featured : "Busiest project";
  if (frame >= WEEK_BEATS[6]) {
    if (w.project_prompts) {
      const q = swell(frame, WEEK_BEATS[6], WEEK_BEATS[6] + 17);
      rr(ctx, 90, 1412, 106, 1428, mix(bg, MINT, q), 4);
      txt(ctx, 119, 1403, legend, 30, mix(bg, WHITE, q), "bold", "lt", 455);
      rr(ctx, 643, 1412, 659, 1428, mix(bg, GRAY_INK, q), 4);
      txt(ctx, 672, 1403, "Other prompts", 29, mix(bg, WHITE, q), "bold", "lt", 311);
    } else {
      rr(ctx, 90, 1412, 106, 1428, GRAY_INK, 4);
      txt(ctx, 119, 1403, "All prompts", 30, WHITE, "bold", "lt", 455);
    }
  }
  if (frame >= WEEK_STICKER_BEAT && w.project_prompts) {
    sticker(ctx, w.project_prompts, showProject ? `in the ${shortName(featured, 20)} project` : "in your busiest project", frame);
  }
  strip(ctx, t, p, "highlight", Array.from({length: 7}, (_, i) => addDays(w.first, i)), [.1, 1.04]);
  if (frame > 164 && w.project_prompts) {
    const half = 2 * w.project_prompts > w.prompts;
    const label = !showProject ? (half ? "More than half went into one project." : "One project led the week.")
      : half ? `More than half went into ${featured} itself.` : `${featured} led that week by prompts.`;
    inkReveal(ctx, label, 93, 1756, 40, ORANGE, progress(frame, 164, 194));
  }
}

function openSource(ctx, t, p) {
  const activity = p.open_source, all = activity.repositories, repos = all.slice(0, 12);
  fadeText(ctx, t, .10, 85, 325, "You built in the open.", 111, WHITE, NIGHT, "black", 912);
  const scope = activity.devices > 1 ? ` across ${activity.devices} devices` : "";
  fadeText(ctx, t, .33, 91, 496, `${all.length} open-source ${all.length === 1 ? "repo" : "repos"}${scope}`, 53, MINT, NIGHT, "ink", 893);
  const columns = repos.length === 1 ? 1 : repos.length <= 8 ? 2 : 3;
  const rows = Math.ceil(repos.length / columns), gap = 23;
  const tileWidth = Math.floor((905 - (columns - 1) * gap) / columns);
  const area = all.length > repos.length ? 766 : 813;
  const height = Math.min(215, Math.floor((area - (rows - 1) * gap) / rows));
  const colors = [PAPER, "#CDEBDA", "#E4D4EF", "#F3D8C0"];
  repos.forEach((repo, i) => {
    const arrival = ease(t, .55 + .17 * i, 1.06 + .17 * i);
    if (arrival <= 0) return;
    const row = Math.floor(i / columns), column = i % columns;
    const x = 86 + column * (tileWidth + gap), y = 640 + row * (height + gap) + 58 * (1 - arrival);
    const width = column === 0 && i === repos.length - 1 ? 905 : tileWidth;
    stationery(ctx, x, y, width, height, colors[i % colors.length]);
    if (i === 0) tape(ctx, x + width - 125, y - 15, 87, 34);
    txt(ctx, x + 23, y + height * .22, repo.label, Math.min(74, height * .39), INK, "big", "lt", width - 46);
    txt(ctx, x + 25, y + height * .70, repo.slug, Math.min(27, height * .16), INK, "mono", "lt", width - 50);
  });
  const remaining = all.length - repos.length;
  if (remaining) fadeText(ctx, t, 2.72, 90, 1440, `+ ${remaining} more`, 45, MINT, NIGHT, "ink");
  strip(ctx, t, p, "highlight", activity.dates, [1.33, 2.32]);
}

function streak(ctx, t, p) {
  const s = p.streak;
  fadeText(ctx, t, .09, 84, 332, "You kept going.", 123, WHITE, NIGHT, "black", 913);
  const q = swell(t, .43, 1.96);
  if (q) txt(ctx, 80, 563 + 48 * (1 - q), comma(Math.round(s.days * q)), 391, MINT, "big", "lt", 911);
  fadeText(ctx, t, .92, 94, 1003, "days in a row", 74, WHITE);
  fadeText(ctx, t, 1.18, 95, 1162, coverDate(s.first) + " – " + coverDate(s.last), 61, MINT, NIGHT, "ink");
  const lit = Array.from({length: Math.round(s.days * q)}, (_, i) => addDays(s.first, i));
  strip(ctx, t, p, "highlight", lit, [.28, 1.60]);
  const w = p.week;
  if (w && s.first <= w.first && w.last <= s.last) {
    fadeText(ctx, t, 1.52, 94, 1342, `That ${MONTH_NAMES[dayOf(w.first).getMonth()]} week was part of the run.`, 48, MUTED, NIGHT, "ink", 903);
  }
}

/* ---- the token counter (token_counter.py) */
const TC = {START: 14, THOUSAND: 29, CLIMB: 44, APPROACH: 74, EXACT: 104, FOLD: 149, COMPACT: 164, BASELINE: 943, WIDTH: 848};
const TOKEN_CUES = [15, 30, 45, 53, 60, 64, 68, 72, 75, 105];
function pyRound(x) { const f = Math.floor(x), d = x - f; return d > .5 ? f + 1 : d < .5 ? f : (f % 2 ? f + 1 : f); }
function countBeats(total) {
  const first = Math.min(100, Math.max(1, Math.floor(total / 6)));
  const second = Math.min(1000, Math.max(first, Math.floor(total / 3)));
  const order = Math.pow(10, String(Math.max(1, Math.floor(total / 4))).length - 1);
  const approach = Math.max(second, pyRound(total / (4 * order)) * order);
  const logSpan = Math.log(approach / second);
  const finalStart = logSpan ? TC.APPROACH : TC.CLIMB;
  const linear = logSpan ? Math.min(1, 2 * (total - approach) / (approach * logSpan)) : 0;
  const beats = [[TC.START, first], [TC.THOUSAND, second]];
  for (let frame = TC.CLIMB; frame <= TC.EXACT; frame += 5) {
    let value;
    if (frame === TC.EXACT) value = total;
    else if (frame < finalStart) {
      const q = progress(frame, TC.CLIMB, TC.APPROACH);
      value = pyRound(second * Math.exp(logSpan * (linear * q + (1 - linear) * swell(q, 0, 1))));
    } else {
      const q = progress(frame, finalStart, TC.EXACT);
      value = approach + pyRound((total - approach) * (1 - (1 - q) * (1 - q)));
    }
    beats.push([frame, value]);
  }
  return beats.map(([f, v]) => [f, comma(v)]);
}
function layoutDigits(ctx, label, size) {
  setFont(ctx, "big", size);
  const digit = Math.max(...Array.from("0123456789", c => metrics(ctx, c).width));
  const adv = Array.from(label, c => /\d/.test(c) ? digit : metrics(ctx, c).width);
  const width = adv.reduce((a, b) => a + b, 0);
  let x = (W - width) / 2;
  const cells = Array.from(label, (c, i) => { const cell = [c, x + adv[i] / 2, adv[i]]; x += adv[i]; return cell; });
  return {cells, width};
}
const fitSize = (ctx, label, preferred) => Math.min(preferred, Math.floor(preferred * TC.WIDTH / layoutDigits(ctx, label, preferred).width));
function glyph(ctx, c, x, baseline, size, ink, opacity = 1) {
  if (opacity <= 0 || c === " ") return;
  setFont(ctx, "big", size);
  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic"; ctx.fillStyle = ink;
  const prev = ctx.globalAlpha;
  ctx.globalAlpha = prev * Math.min(1, opacity);
  ctx.fillText(c, x, baseline);
  ctx.globalAlpha = prev;
}
function digitBand(ctx, size) {
  setFont(ctx, "big", size);
  const m = metrics(ctx, "0123456789,");
  const top = -m.actualBoundingBoxAscent - 3;
  return {top, height: m.actualBoundingBoxDescent - top + 3};
}
function rollingLine(ctx, before, after, q, size, ink) {
  const next = layoutDigits(ctx, after, size), old = layoutDigits(ctx, before, size);
  const shift = (lerp(old.width, next.width, q) - next.width) / 2;
  const band = digitBand(ctx, size), travel = band.height + 4;
  const prev = before.padStart(after.length);
  ctx.save();
  ctx.beginPath(); ctx.rect(0, TC.BASELINE + band.top, W, band.height); ctx.clip();
  next.cells.forEach(([c, x], i) => {
    x += shift;
    const was = prev[i];
    if (was === c) glyph(ctx, c, x, TC.BASELINE, size, ink);
    else {
      glyph(ctx, was, x, TC.BASELINE - travel * q, size, ink);
      glyph(ctx, c, x, TC.BASELINE + travel * (1 - q), size, ink);
    }
  });
  ctx.restore();
}
function stillLine(ctx, label, size, ink) {
  layoutDigits(ctx, label, size).cells.forEach(([c, x]) => glyph(ctx, c, x, TC.BASELINE, size, ink));
}
function foldNumber(ctx, exact, shortened, exactSize, compactSize, q, ink) {
  const original = layoutDigits(ctx, exact, exactSize).cells, destination = layoutDigits(ctx, shortened, compactSize).cells;
  let shared = 0;
  for (let i = 0; i < Math.min(original.length, destination.length); i++) {
    const a = original[i][0], b = destination[i][0];
    if (a !== b && !(a === "," && b === ".")) break;
    shared++;
  }
  // The tail of the exact number folds shut toward the hinge as the short form arrives.
  const tail = original.slice(shared);
  if (tail.length && shared < destination.length) {
    const left = Math.floor(tail[0][1] - tail[0][2] / 2) - 3;
    const right = Math.ceil(tail[tail.length - 1][1] + tail[tail.length - 1][2] / 2) + 3;
    const hinge = destination[shared][1] - destination[shared][2] / 2;
    const squeeze = Math.max(1 / (right - left), Math.pow(1 - q, 1.7));
    ctx.save();
    ctx.translate(lerp(left, hinge, q), 0);
    ctx.scale(squeeze, 1);
    tail.forEach(([c, x]) => glyph(ctx, c, x - left, TC.BASELINE, exactSize, ink, 1 - q));
    ctx.restore();
  }
  const size = Math.round(lerp(exactSize, compactSize, q));
  for (let i = 0; i < shared; i++) {
    const [a, x] = original[i], [b, dx] = destination[i], at = lerp(x, dx, q);
    if (a === b) glyph(ctx, b, at, TC.BASELINE, size, ink);
    else {
      glyph(ctx, a, at, TC.BASELINE - 11 * q, size, ink, 1 - 2 * q);
      glyph(ctx, b, at, TC.BASELINE, size, ink, 2 * q - 1);
    }
  }
  const reveal = swell(q, .4, 1);
  destination.slice(shared).forEach(([c, x]) => glyph(ctx, c, x + 48 * (1 - reveal), TC.BASELINE, compactSize, ink, reveal));
}
function drawCounter(ctx, frame, total, ink) {
  if (frame < TC.START || total <= 0) return;
  const exact = comma(total), shortened = compact(total), exactSize = fitSize(ctx, exact, 224);
  if (frame < TC.EXACT) {
    const beats = countBeats(total);
    let index = beats.findIndex(b => b[0] > frame);
    if (index < 0) index = beats.length;
    const current = beats[index - 1][1], [upcoming, next] = beats[Math.min(index, beats.length - 1)];
    const m = swell(frame, upcoming - 4, upcoming);
    if (current !== next && m) rollingLine(ctx, current, next, m, exactSize, ink);
    else stillLine(ctx, current, exactSize, ink);
  } else if (frame <= TC.FOLD || shortened === exact) {
    stillLine(ctx, exact, exactSize, ink);
  } else {
    const compactSize = fitSize(ctx, shortened, 239);
    if (frame < TC.COMPACT) foldNumber(ctx, exact, shortened, exactSize, compactSize, swell(frame, TC.FOLD, TC.COMPACT), ink);
    else stillLine(ctx, shortened, compactSize, ink);
  }
}
/* How sure the token total is: a floor when a tool didn't record every token and
   the rest was measured, an estimate when some came from text length. When both, the
   film and the cards just say "tokens" (with estimates in it, it is no longer a floor)
   and the ink note names the tools. */
function tokenBasis(p) {
  const c = p.token_coverage || {};
  if (c.complete !== false) return {floor: false, estimated: false};
  return {floor: (c.missing_tools || []).length > 0, estimated: (c.estimated_tools || []).length > 0};
}
function tokenLabel(p) {
  const {floor, estimated} = tokenBasis(p);
  return floor && estimated ? "tokens" : floor ? "tokens, at least"
    : estimated ? "tokens, estimated" : "tokens";
}
/* Which devices are in the film, and any whose usage stops short: a paired device that
   didn't answer just now is in up to its last copy, and one that never shared isn't in.
   `when(seconds)` formats a time; `now` is in seconds. */
const STALE_AFTER = 15 * 60;
function devicesNote(p, when, now) {
  const list = (p && p.device_list) || [];
  const others = list.filter(d => !d.local);
  if (!others.length) return {line: "", warn: ""};
  const names = list.filter(d => d.included).map(d => d.name);
  const line = names.length > 1 ? "From " + names.slice(0, -1).join(", ") + " and " + names[names.length - 1] : "";
  const warn = [];
  for (const d of others) {
    if (d.status === "off") warn.push(`${d.name} doesn’t share its usage with your other devices, so it isn’t in this Replay.`);
    else if (!d.synced && d.status === "update") warn.push(`${d.name} didn’t answer, so it isn’t in this Replay. It may need the latest AgentTelemetry.`);
    else if (!d.synced) warn.push(`${d.name} hasn’t shared its usage yet, so it isn’t in this Replay.`);
    else if (d.unreachable || now - d.synced > STALE_AFTER) {
      const through = d.last_day ? `its usage is in through ${coverDate(d.last_day)}, from` : "it’s in as of";
      warn.push(`${d.name} didn’t answer just now; ${through} its last copy (${when(d.synced)}).`);
    }
  }
  return {line, warn: warn.join(" ")};
}

/* Why the open-source chapter may be missing: GitHub couldn't be asked to the end. One short
   line for the info panel; "ok" (and anything unknown) says nothing. */
const OPEN_SOURCE_NOTES = {
  rate_limited: "Couldn’t ask GitHub which projects are open source (too many requests from this network). Replay will try again in an hour.",
  unreachable: "Couldn’t reach GitHub to check which projects are open source. Replay will try again in a few minutes.",
  checking: "Still checking GitHub for open-source projects. Open Replay again in a moment.",
};
function openSourceNote(status) {
  return Object.prototype.hasOwnProperty.call(OPEN_SOURCE_NOTES, status) ? OPEN_SOURCE_NOTES[status] : "";
}

function coverageNote(p) {
  const c = p.token_coverage || {};
  if (c.complete !== false) return "";
  const missing = c.missing_tools || [], estimated = c.estimated_tools || [];
  const list = names => names.length > 2 ? names.slice(0, -1).join(", ") + " and " + names[names.length - 1] : names.join(" and ");
  const guessed = `${list(estimated)} tokens are estimated from text length`;
  if (missing.length && estimated.length) return `${list(missing)} didn't record every token, and ${guessed}.`;
  if (missing.length) return `${list(missing)} didn't record every token, so this is a floor.`;
  return `An estimate: ${guessed}.`;
}
function tokens(ctx, t, p) {
  const frame = Math.round(t * TIMING_FPS * 1e6) / 1e6;
  fadeText(ctx, t, .12, 90, 353, "It all adds up.", 124, WHITE, NIGHT, "black", 905);
  drawCounter(ctx, frame, p.tokens, MINT);
  if (frame >= TC.EXACT) {
    txt(ctx, W / 2, 1047, tokenLabel(p), 71, WHITE, "black", "mt", 905);
    if (p.cache_reads) txt(ctx, W / 2, 1150, "includes cache reads", 34, MUTED, "bold", "mt");
  }
  const comparison = ease(t, 3.96, 4.65);
  if (comparison) {
    const [title, detail] = tokenComparison(p.tokens);
    const y = 1240 + 64 * (1 - comparison);
    stationery(ctx, 86, y, 907, 235);
    tape(ctx, 813, y - 16, 109, 44);
    txt(ctx, 122, y + 47, title, 104, INK, "big", "lt", 825);
    note(ctx, 126, y + 162, detail, 43, MINT_INK, 825);
  }
  strip(ctx, Math.min(t, 2.1), p, "quiet", [], [.38, 1.32]);
  const text = coverageNote(p);
  if (text) inkReveal(ctx, text, 93, 1756, 38, ORANGE, progress(t, 4.4, 5.2));
}

function timeTiles(ctx, totalMinutes, shownMinutes) {
  const blocks = Math.ceil(totalMinutes / DAY_MINUTES), columns = Math.min(7, blocks), rows = Math.ceil(blocks / columns);
  const gap = 9, width = 425, height = 410;
  const size = Math.min(58, Math.floor((width - gap * (columns - 1)) / columns), Math.floor((height - gap * (rows - 1)) / rows));
  const x0 = 116 + (width - columns * size - (columns - 1) * gap) / 2, y0 = 1015 + (height - rows * size - (rows - 1) * gap) / 2;
  for (let i = 0; i < blocks; i++) {
    const row = Math.floor(i / columns), column = i % columns;
    const x = x0 + column * (size + gap), y = y0 + row * (size + gap);
    rr(ctx, x, y, x + size - 1, y + size - 1, "#294345", 8, "#608275", 2);
    const filled = Math.round(size * clamp(shownMinutes / DAY_MINUTES - i, 0, 1));
    if (filled) rr(ctx, x, y, x + filled - 1, y + size - 1, MINT, Math.min(8, Math.floor(filled / 2)));
  }
}
function activeTime(ctx, t, p) {
  const seconds = p.active_seconds, [daysN, remainder] = splitActiveTime(seconds), total = daysN * DAY_MINUTES + remainder;
  fadeText(ctx, t, .12, 86, 323, "Time with your agents.", 111, WHITE, NIGHT, "black", 912);
  const arrival = ease(t, .43, 1.14);
  if (arrival) {
    const y = 567 + 78 * (1 - arrival);
    stationery(ctx, 86, y, 904, 305);
    tape(ctx, 792, y - 16, 131, 50);
    mono(ctx, 119, y + 48, "Estimated active time", 30, INK);
    txt(ctx, 114, y + 112, hours(seconds), 156, INK, "big", "lt", 836);
  }
  const open = ease(t, 1.36, 1.85);
  if (open) stationery(ctx, 86, 957 + 46 * (1 - open), 904, 512, "#213B3E");
  if (t >= 1.85) {
    const showTiles = Math.ceil(total / DAY_MINUTES) <= 56, x = showTiles ? 580 : 120;
    if (showTiles) timeTiles(ctx, total, total * swell(t, 1.92, 3.60));
    const reveal = showTiles ? 3.44 : 2.05, board = "#213B3E";
    fadeText(ctx, t, reveal, x, 1039, "Equivalent to", 36, MUTED, board, "mono", 370);
    fadeText(ctx, t, reveal + .10, x - 4, 1120, `${comma(daysN)} ${daysN === 1 ? "day" : "days"}`,
             showTiles ? 125 : 183, MINT, board, "big", showTiles ? 383 : 804);
    if (remainder) fadeText(ctx, t, reveal + .18, x, 1281, "+ " + hours(remainder * 60), 60, WHITE, board, "big", 379);
  }
  const weeks = Math.floor(total / (7 * DAY_MINUTES)), part = total % (7 * DAY_MINUTES);
  if (weeks >= 2) fadeText(ctx, t, 3.79, 92, 1580, part ? `That's over ${comma(weeks)} weeks.` : `That's ${comma(weeks)} weeks.`, 56, ORANGE, NIGHT, "ink", 891);
}

function bubble(ctx, x, y, width, height, color, right) {
  const edge = right ? x + width : x, inset = right ? -1 : 1;
  const tail = [[edge + 34 * inset, y + height - 34], [edge + 107 * inset, y + height - 21], [edge + 25 * inset, y + height + 34]];
  poly(ctx, tail.map(([a, b]) => [a + 8, b + 10]), DARK_STROKE);
  stationery(ctx, x, y, width, height, color);
  poly(ctx, tail, color);
}
function typingDots(ctx, t, x, y, arrival) {
  const disappear = 1 - swell(t, arrival - .05, arrival + .16);
  for (let i = 0; i < 3; i++) {
    const opacity = swell(t, arrival - .30 + .06 * i, arrival - .18 + .06 * i) * disappear;
    if (opacity) dot(ctx, x + 25 * i + 6, y + 6, 6, mix(NIGHT, MINT, opacity));
  }
}
function courtesy(ctx, t, p) {
  const c = p.courtesy;
  fadeText(ctx, t, .13, 86, 322, c.please ? "You asked nicely." : "You said thanks.", 119, WHITE, NIGHT, "black", 910);
  const visible = [["“Please”", c.please, "#CDE8D6"], ["“Thank you”", c.thank_you, PAPER]].filter(v => v[1]);
  const pair = visible.length === 2;
  visible.forEach(([phrase, value, tone], i) => {
    const delay = .56 + .92 * i, right = i === 1, baseX = right ? 224 : 86;
    const baseY = pair ? 690 + 359 * i : 816, width = pair ? 768 : 906, height = pair ? 282 : 332;
    typingDots(ctx, t, baseX + (right ? width - 118 : 46), baseY - 72, delay);
    const arrival = ease(t, delay, delay + .47);
    if (arrival) {
      const x = baseX + (right ? 52 : -52) * (1 - arrival), y = baseY + 49 * (1 - arrival);
      bubble(ctx, x, y, width, height, tone, right);
      txt(ctx, x + 38, y + 53, phrase, 87, INK, "black", "lt", width - 77);
      fadeText(ctx, t, delay + .22, x + 42, y + 173, `in ${comma(value)} ${value === 1 ? "prompt" : "prompts"}`, 62, MINT_INK, tone, "ink", width - 84);
    }
  });
  if (c.thank_you) {
    const sparkle = ease(t, pair ? 2.05 : 1.15, pair ? 2.35 : 1.48);
    if (sparkle) {
      const y = pair ? 981 : 740;
      star(ctx, 964, y, 35 * sparkle, ORANGE, .2);
      star(ctx, 913, y - 31, 15 * sparkle, ORANGE, .35);
    }
  }
  fadeText(ctx, t, pair ? 1.97 : 1.37, 90, 1434, `From ${comma(c.prompts)} readable prompts on ${c.scope}.`, 35, WHITE, NIGHT, "bold", 903);
  strip(ctx, t, p, "quiet", [], [1.32, 2.24]);
}

function postcardStats(p) {
  const values = [["ACTIVE DAYS", comma(p.dates.length)]];
  if (p.prompts) values.push(["PROMPTS", comma(p.prompts)]);
  if (values.length === 1 && p.streak.days < 3 && p.tools.length) values.push(["GO-TO TOOL", p.tools[0].label]);
  if (p.tokens) values.push(["TOKENS", compact(p.tokens)]);
  if (p.active_seconds >= 60) values.push(["EST. ACTIVE TIME", hours(p.active_seconds)]);
  return values;
}
function tokenDetail(p) {
  const {floor, estimated} = tokenBasis(p);
  const bits = [];
  if (floor && !estimated) bits.push("At least");
  else if (estimated && !floor) bits.push("Estimated");
  if (p.cache_reads) bits.push(bits.length ? "includes cache reads" : "Includes cache reads");
  return bits.join(" · ");
}
function postcardStat(ctx, x, y, width, height, label, value, color, detail) {
  stationery(ctx, x, y, width, height, color);
  mono(ctx, x + 26, y + 31, label, 25, INK);
  txt(ctx, x + 23, y + (height < 300 ? 73 : 111), value, height < 300 ? 135 : 153, INK, "big", "lt", width - 52);
  if (detail) detailLine(ctx, x + 26, y + height - 45, detail, 25, INK, width - 52);
}
function bento(ctx, t, p, o) {
  const name = !o.sharing && o.name ? o.name : "";
  fadeText(ctx, t, .10, 86, 329, name ? `${name}’s ${p.year || 2026}.` : `My ${p.year || 2026}.`, 132, WHITE, NIGHT, "black", 908);
  fadeText(ctx, t, .27, 93, 502, coverage(p), 53, MINT, NIGHT, "ink", 896);
  const values = postcardStats(p), longest = p.streak.days >= 3 ? `${p.streak.days} days` : null;
  const colors = {"ACTIVE DAYS": MINT, "PROMPTS": "#EABAD7", "TOKENS": "#D8CAF2", "EST. ACTIVE TIME": "#F7E1AD", "GO-TO TOOL": "#D8CAF2"};
  const rowCount = Math.ceil(values.length / 2), fullGrid = rowCount > 1 || longest;
  const [top, height] = fullGrid ? [616, 243] : [736, 359], gap = 26;
  values.forEach(([label, value], i) => {
    const delay = .46 + i * .13, arrival = ease(t, delay, delay + .42);
    if (!arrival) return;
    const row = Math.floor(i / 2), column = i % 2;
    const x = 86 + column * 466, y = top + row * (height + gap) + 48 * (1 - arrival);
    const width = i % 2 === 0 && i === values.length - 1 ? 906 : 440;
    postcardStat(ctx, x, y, width, height, label, value, colors[label], label === "TOKENS" ? tokenDetail(p) : "");
    if (label === "PROMPTS") {
      const stamp = ease(t, delay + .26, delay + .54);
      if (stamp) star(ctx, x + width - 46, y + 47, 20 * stamp, RED, .25);
    }
  });
  if (longest) {
    const arrival = ease(t, 1.05, 1.49);
    if (arrival) {
      const y = top + rowCount * (height + gap) + 36 * (1 - arrival);
      stationery(ctx, 86, y, 906, 214, "#2E5050");
      mono(ctx, 113, y + 31, "LONGEST STREAK", 25, WHITE);
      txt(ctx, 111, y + 79, longest, 98, MINT, "big", "lt", 435);
      txt(ctx, 956, y + 120, coverDate(p.streak.first) + " – " + coverDate(p.streak.last), 44, WHITE, "ink", "rt", 365);
    }
  }
  fadeText(ctx, t, 1.43, 94, 1452, "Snapshot · as of " + coverDate(o.capturedAt || p.through), 24, MUTED, NIGHT, "mono", 900);
  strip(ctx, t, p, "bento", [], [1.32, 2.02]);
}

function tool(ctx, t, p) {
  fadeText(ctx, t, .18, 89, 338, "Your go-to tool.", 122, WHITE, NIGHT, "black", 899);
  const q = ease(t, .42, .99);
  if (q) {
    const y = 754 + 90 * (1 - q), a = p.tools[0];
    stationery(ctx, 87, y, 905, 476, MINT);
    fadeText(ctx, t, .63, 122, 873, a.label, 171, INK, MINT, "big", 840);
    fadeText(ctx, t, 1.12, 123, 1126, `${comma(a.days)} active ${a.days === 1 ? "day" : "days"}`, 65, INK, MINT, "ink", 842);
  }
  strip(ctx, t, p, "all", [], [.6, 1.15]);
}

/* ---- the favorite model: the one that answered with the most tokens */
/* Its share of every token: never "100%" while another model (or a device that doesn't
   name its models) had some, never "0%" for one that did. */
function shareText(share) {
  if (!(share > 0)) return "0%";
  if (share >= 1) return "100%";
  if (share < 0.01) return "under 1%";
  return Math.min(99, Math.round(share * 100)) + "%";
}
function buddyNote(m) {
  const others = (m.others || []).filter(o => o && o.name);
  if (!others.length) return m.count > 1 || !(m.share >= 1) ? "" : "The only model you worked with all year.";
  const named = others.map(o => `${shortName(o.name, 26)} (${shareText(o.share)})`);
  return "Then " + (named.length > 1 ? named.join(" and ") : named[0]) + ".";
}
function buddy(ctx, t, p) {
  const m = p.model;
  fadeText(ctx, t, .12, 88, 318, "Your favorite buddy.", 112, WHITE, NIGHT, "black", 905);
  const q = ease(t, .44, 1.02);
  if (q) {
    const y = 738 + 130 * (1 - q), lift = ease(t, .78, 1.34);
    stationery(ctx, 116, y - 122 * lift, 468, 154, TAPE);
    if (lift > .74) mono(ctx, 147, y - 83, "MOST USED MODEL", 23, INK);
    stationery(ctx, 87, y, 906, 428, "#D8CAF2");
    tape(ctx, 816, y - 14, 122, 59);
    const r = ease(t, 1.02, 1.52);
    if (r) {
      const fitted = fitLines(ctx, m.name, 126, "big", 827, 64);
      drawLines(ctx, 122, (fitted.lines.length > 1 ? 880 : 920) + 26 * (1 - r), fitted, "big", mix("#D8CAF2", INK, r));
      if (m.maker) txt(ctx, 125, 1102 + 26 * (1 - r), "Made by " + m.maker, 30, mix("#D8CAF2", INK, r), "mono", "lt", 820);
    }
  }
  const whole = m.share >= 1 ? "All of your tokens" : `${shareText(m.share)} of your tokens`;
  fadeText(ctx, t, 1.48, 94, 1262, whole, 77, MINT, NIGHT, "ink", 890);
  fadeText(ctx, t, 1.70, 96, 1398, `${compact(m.tokens)} tokens · ${comma(m.days)} active ${m.days === 1 ? "day" : "days"}`,
           31, MUTED, NIGHT, "mono", 888);
  strip(ctx, t, p, "highlight", m.dates || [], [.61, 2.15]);
  const text = buddyNote(m);
  if (text) inkReveal(ctx, text, 93, 1756, 40, ORANGE, progress(t, 2.4, 3.2));
}

const SCENES = {
  welcome:     {draw: intro,      title: "Roll the tape",          slug: "roll-the-tape",        seconds: 5},
  days:        {draw: days,       title: "A rhythm took shape",    slug: "active-days",          seconds: 6},
  project:     {draw: project,    title: "One familiar tab",       slug: "your-project",         seconds: 6},
  week:        {draw: week,       title: "Then came that week",    slug: "standout-week",        seconds: 9},
  open_source: {draw: openSource, title: "You built in the open",  slug: "open-source",          seconds: 6},
  streak:      {draw: streak,     title: "You kept going",         slug: "longest-streak",       seconds: 6},
  tokens:      {draw: tokens,     title: "It all adds up",         slug: "tokens",               seconds: 6},
  model:       {draw: buddy,      title: "Your favorite buddy",    slug: "favorite-model",       seconds: 5},
  active_time: {draw: activeTime, title: "Time with your agents",  slug: "active-time",          seconds: 6},
  courtesy:    {draw: courtesy,   title: "Please and thank you",   slug: "please-and-thank-you", seconds: 4},
  tool:        {draw: tool,       title: "Your go-to tool",        slug: "go-to-tool",           seconds: 4},
  bento:       {draw: bento,      title: "A postcard from 2026",   slug: "year-in-review",       seconds: 6},
};

/* One frame. o: {name, sharing, capturedAt} */
function draw(ctx, scene, t, p, o = {}) {
  ctx.save();
  ctx.setTransform(ctx.__scale || 1, 0, 0, ctx.__scale || 1, 0, 0);
  if (scene === "week") {
    const q = swell(t, .23, 1.24);
    ctx.drawImage(litDesk(false), 0, 0);
    if (q) { ctx.globalAlpha = q; ctx.drawImage(litDesk(true), 0, 0); ctx.globalAlpha = 1; }
  } else ctx.drawImage(litDesk(false), 0, 0);
  SCENES[scene].draw(ctx, t, p, o, NIGHT);
  wordmark(ctx, p);
  ctx.restore();
}

/* The chapters in order with their start times, and the token-counter ticks. */
function timeline(p) {
  let at = 0;
  const chapters = (p.chapters || []).filter(k => SCENES[k]).map((key, i) => {
    const s = SCENES[key], c = {key, index: i, title: s.title, slug: s.slug, seconds: s.seconds, start: at};
    at += s.seconds;
    return c;
  });
  const tok = chapters.find(c => c.key === "tokens");
  const cues = tok ? TOKEN_CUES.map(f => tok.start + f / TIMING_FPS) : [];
  return {chapters, seconds: at, cues};
}

/* What each chapter says, for screen readers and the chapter list. */
function narration(key, p, o = {}) {
  const {floor, estimated} = tokenBasis(p);
  if (key === "welcome") return `Replay ${p.year || 2026}. Recorded activity from ${coverage(p)}.`;
  if (key === "days") {
    const n = p.dates.length, devices = p.devices > 1 ? `across ${p.devices} devices` : "on one device";
    const local = p.rhythm ? ` That included ${rhythmCaption(p.rhythm).toLowerCase()} ${p.rhythm.where || "on this device"}.` : "";
    return `${comma(n)} active ${n === 1 ? "day" : "days"} ${devices}.${local}`;
  }
  if (key === "project") return `${projectName(p, p.project.id)} was most revisited, with activity on ${comma(p.project.days)} days.`;
  if (key === "week") {
    const w = p.week;
    let s = `Your busiest complete week had ${comma(w.prompts)} prompts from ${w.first} through ${w.last}.`;
    if (w.project_prompts) s += ` ${comma(w.project_prompts)} were in ${projectName(p, w.project)}.`;
    return s + ` The daily counts from Monday to Sunday were ${w.days.map(d => comma(d.prompts)).join(", ")}.`;
  }
  if (key === "open_source") {
    const a = p.open_source;
    return `Your open-source work${a.devices > 1 ? ` across ${a.devices} devices` : ""} included ${a.repositories.map(r => `${r.label} (${r.slug})`).join(", ")}.`;
  }
  if (key === "streak") return `${comma(p.streak.days)} consecutive active days from ${p.streak.first} through ${p.streak.last}.`;
  if (key === "courtesy") {
    const x = p.courtesy, parts = [];
    if (x.please) parts.push(`“please” appeared in ${comma(x.please)} ${x.please === 1 ? "prompt" : "prompts"}`);
    if (x.thank_you) parts.push(`“thank you” or “thanks” appeared in ${comma(x.thank_you)} ${x.thank_you === 1 ? "prompt" : "prompts"}`);
    return parts.join(". ") + `. From ${comma(x.prompts)} readable prompts on ${x.scope}.`;
  }
  if (key === "tokens") {
    const short = compact(p.tokens), [title, detail] = tokenComparison(p.tokens);
    const folding = short !== comma(p.tokens) ? ` The total folds into ${short}.` : "";
    const note2 = coverageNote(p);
    const basis = floor && estimated ? "" : floor ? "at least " : estimated ? "an estimated " : "";
    return `The counter climbs to ${basis}${comma(p.tokens)} tokens${p.cache_reads ? ", including cache reads" : ""}.${folding} ${title} at English text length. ${detail}.${note2 ? " " + note2 : ""}`;
  }
  if (key === "active_time") {
    const [d, rest] = splitActiveTime(p.active_seconds);
    let span = `${comma(d)} ${d === 1 ? "day" : "days"}`;
    if (rest) span += " and " + hours(rest * 60);
    return `${hours(p.active_seconds)} of estimated active time, equivalent to ${span}.`;
  }
  if (key === "tool") return `${p.tools[0].label} appeared on ${comma(p.tools[0].days)} active days.`;
  if (key === "model") {
    const m = p.model, by = m.maker ? ` by ${m.maker}` : "";
    const share = m.share >= 1 ? "all of your tokens" : `${shareText(m.share)} of your tokens`;
    const rest = (m.others || []).filter(o => o && o.name).map(o => `${o.name} (${shareText(o.share)})`);
    const then = rest.length ? ` Then ${rest.join(" and ")}.` : m.count > 1 || !(m.share >= 1) ? "" : " It was the only model you worked with.";
    return `Your most used model was ${m.name}${by}, with ${share}: ${comma(m.tokens)} tokens on ${comma(m.days)} active ${m.days === 1 ? "day" : "days"}.${then}`;
  }
  const stats = [`${comma(p.dates.length)} active days`];
  if (p.prompts) stats.push(`${comma(p.prompts)} prompts`);
  if (p.tokens) stats.push(`${floor ? "at least " : ""}${compact(p.tokens)} tokens${p.cache_reads ? ", including cache reads" : ""}`);
  if (p.active_seconds >= 60) stats.push(`${hours(p.active_seconds)} estimated active time`);
  if (p.streak.days >= 3) stats.push(`${p.streak.days} days in your longest streak`);
  if (stats.length === 1 && p.tools.length) stats.push(`${p.tools[0].label} was your go-to tool`);
  return `Your ${p.year || 2026} snapshot, ${coverage(p)}. ${stats.join(". ")}.`;
}

/* ------------------------------------------------------------ share images */
/* A share-safe still of a chapter: the film's artwork framed on the desk, with room
   around it for phone-story overlays and a small AgentTelemetry · Replay mark. */
function drawSlide(ctx, scene, p, o, film) {
  const seconds = SCENES[scene].seconds;
  const fctx = film.getContext("2d");
  draw(fctx, scene, seconds - 0.33, p, Object.assign({}, o, {sharing: true}));
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(litDesk(false), 0, 0);
  const width = 884, srcY = 246, srcH = 1832 - 246, height = Math.round(srcH * width / W);
  const x = Math.floor((W - width) / 2), y = 234;
  ctx.save();
  rr(ctx, x, y, x + width - 1, y + height - 1, null, 24);
  ctx.clip();
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(film, 0, srcY, W, srcH, x, y, width, height);
  ctx.restore();
  rr(ctx, x, y, x + width - 1, y + height - 1, null, 24, "#3B5856", 2);
  tapeLine(ctx, x + 3, 1616, MINT);
  mono(ctx, x + 68, 1617, "AGENTTELEMETRY · REPLAY " + (p.year || 2026), 22, MINT);
  ctx.restore();
}

/* Summary cards: designed on their own, not frames of the film. */
const CARD = {INK: "#162A27", CREAM: "#F7EDDB", MINT: "#A1E7C7", PEACH: "#F3B493", LILAC: "#D8C4E9", GOLD: "#F4D580", ORANGE: "#BE5239"};
const LAYOUTS = {
  portrait: {size: [1080, 1920], title: [75, 254, 162, 900], hero: [76, 625, 923, 486], stats: [76, 1182, 923, 287], mark: [82, 1520], date: [1000, 1543], accent: [915, 250, 53]},
  square:   {size: [1080, 1080], title: [63, 97, 103, 900],  hero: [64, 338, 949, 295], stats: [64, 692, 949, 193],  mark: [70, 963],  date: [1014, 981], accent: [903, 164, 42]},
  wide:     {size: [1200, 630],  title: [48, 144, 103, 456], hero: [535, 77, 614, 258], stats: [535, 376, 614, 164], mark: [51, 473],  date: [497, 553], accent: [421, 102, 32]},
};
const paperGrain = {};
function paperBackground(w, h) {
  const key = w + "x" + h;
  if (paperGrain[key]) return paperGrain[key];
  const canvas = makeCanvas(w, h), ctx = canvas.getContext("2d"), img = ctx.createImageData(w, h), base = rgb(CARD.CREAM);
  let s = 2026;
  const rand = () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
  for (let i = 0; i < w * h; i++) {
    const g = (rand() + rand() + rand() - 1.5) * 2.5;      // ~N(0, 1.25)
    img.data[i * 4] = clamp(base[0] + g, 0, 255); img.data[i * 4 + 1] = clamp(base[1] + g, 0, 255);
    img.data[i * 4 + 2] = clamp(base[2] + g, 0, 255); img.data[i * 4 + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  return (paperGrain[key] = canvas);
}
function cardPaper(ctx, x, y, w, h, color) {
  const pts = [[x + 4, y + 8], [x + w * .24, y + 4], [x + w * .56, y + 8], [x + w - 6, y], [x + w, y + h * .34],
               [x + w - 4, y + h], [x + w * .73, y + h - 5], [x + w * .42, y + h + 2], [x, y + h - 3]];
  poly(ctx, pts.map(([a, b]) => [a + 9, b + 10]), CARD.INK);
  poly(ctx, pts, color, CARD.INK, 4);
}
function cardTape(ctx, x, y, w, h, color) {
  poly(ctx, [[x, y + 13], [x + w - 4, y], [x + w, y + h - 8], [x + w - 7, y + h], [x + 6, y + h + 5], [x + 10, y + h - 2]], color, CARD.INK, 2);
}
function shareStats(p) {
  const days = ["Active days", comma(p.dates.length), CARD.LILAC, ""];
  const primary = p.prompts ? ["Prompts", comma(p.prompts), CARD.MINT, ""] : days;
  const supporting = p.prompts ? [days] : [];
  if (p.streak.days >= 3) supporting.push(["Longest streak", `${comma(p.streak.days)} days`, CARD.PEACH, coverDate(p.streak.first) + " – " + coverDate(p.streak.last)]);
  if (p.tokens) supporting.push(["Tokens", compact(p.tokens), CARD.GOLD, tokenDetail(p)]);
  if (!supporting.length && p.tools.length) supporting.push(["Go-to tool", p.tools[0].label, CARD.PEACH, ""]);
  return [primary, supporting];
}
/* A "first · second · third" note in a small box: drop trailing parts until what is
   left reads at nearly full size, rather than shrinking every part to a speck. The
   first part (how sure a total is) always stays. */
function detailLine(ctx, x, y, detail, size, color, fit) {
  let parts = String(detail).split(" · ");
  setFont(ctx, "bold", size);
  while (parts.length > 1 && metrics(ctx, parts.join(" · ")).width > fit / 0.85) parts = parts.slice(0, -1);
  txt(ctx, x, y, parts.join(" · "), size, color, "bold", "lt", fit);
}
function statTile(ctx, x, y, width, height, stat, large) {
  const [label, value, color, detail] = stat;
  cardPaper(ctx, x, y, width, height, color);
  const pad = large ? 37 : 22;
  txt(ctx, x + pad, y + (large ? 36 : 25), label.toUpperCase(), large ? 27 : 22, CARD.INK, "mono", "lt", width - 2 * pad);
  txt(ctx, x + pad - 4, y + height * (large ? .34 : .39), value, Math.min(Math.round(height * (large ? .60 : .54)), 260), CARD.INK, "big", "lt", width - 2 * pad);
  if (detail) detailLine(ctx, x + pad, y + height - 34, detail, 21, CARD.INK, width - 2 * pad);
}
function drawCard(ctx, p, layoutName) {
  const L = LAYOUTS[layoutName];
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(paperBackground(L.size[0], L.size[1]), 0, 0);
  let [x, y, size, width] = L.title;
  txt(ctx, x, y, `My ${p.year || 2026}`, size, CARD.INK, "black", "lt", width);
  txt(ctx, x + 4, y + Math.floor(size * 1.12), "with agents.", Math.round(size * .76), CARD.INK, "black", "lt", width);
  const [ax, ay, radius] = L.accent;
  star(ctx, ax, ay, radius, CARD.ORANGE, .23);
  star(ctx, ax - radius, ay + Math.round(radius * 1.42), Math.round(radius * .38), CARD.ORANGE);
  const [primary, supporting] = shareStats(p);
  [x, y, width] = L.hero;
  statTile(ctx, x, y, width, L.hero[3], primary, true);
  cardTape(ctx, x + width - 131, y - 19, 101, 39, CARD.GOLD);
  const [sx, sy, sw, sh] = L.stats, gap = 22;
  if (supporting.length) {
    const tw = Math.floor((sw - (supporting.length - 1) * gap) / supporting.length);
    supporting.forEach((stat, i) => statTile(ctx, sx + i * (tw + gap), sy + (i % 2 ? -10 : 0), tw, sh, stat, false));
  }
  const [mx, my] = L.mark;
  tapeLine(ctx, mx, my + 5, CARD.INK);
  txt(ctx, mx + 66, my, "AgentTelemetry", 25, CARD.INK, "black");
  mono(ctx, mx + 67, my + 41, "REPLAY " + (p.year || 2026), 18, CARD.INK);
  mono(ctx, L.date[0], L.date[1], coverage(p), 21, CARD.INK, "rt");
  ctx.restore();
}

const api = {W, H, SCENES, LAYOUTS, draw, drawSlide, drawCard, timeline, narration, countBeats, tokenComparison,
             compact, hours, coverage, coverDate, fitLines, wrap, coverageNote, shareText, buddyNote, devicesNote, openSourceNote, tokenDetail, tokenLabel, tokenBasis, postcardStats,
             TOKEN_CUES, TIMING_FPS, fontOf, shortName, graphScale,
             setCanvasFactory: f => { canvasFactory = f; }};
root.ReplayScenes = api;
if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
