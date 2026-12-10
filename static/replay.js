/* Replay 2026: the player, share cards and downloads. The facts come from
   /api/replay (replay.py); replay-scenes.js draws them; replay-media.js makes the
   score, the MP4 and the ZIP. Nothing leaves this machine unless the person asks
   for the open-source check. */
(function () {
"use strict";
const Sc = window.ReplayScenes, Md = window.ReplayMedia;
const $ = id => document.getElementById(id);
const FPS = 60, NAME_KEY = "aiu.replay.name";
const NATIVE = new URLSearchParams(location.search).get("nativeApp") === "1";
// `?replay=1` (the editor extension's Replay button) opens the player once, read before
// the dashboard rewrites its address.
const OPEN_ASKED = new URLSearchParams(location.search).get("replay") === "1";

const R = {
  data: null, profile: null, tl: null, score: null, scoreFor: "",
  t: 0, playing: false, started: false, muted: false, current: -1,
  audio: null, gain: null, source: null, clockStart: 0, raf: 0,
  name: "", busy: null, slides: new Map(), cards: new Map(), viewed: null, galleryScroll: 0,
  loading: null, loadedOn: "",
};

function readName() {
  try { const v = localStorage.getItem(NAME_KEY); if (v !== null) return v; } catch (e) { /* private mode */ }
  return null;
}
function cleanName(v) {
  return Array.from(String(v || "")).filter(c => c >= " " && c !== "\u007f").join("").replace(/\s+/g, " ").trim().slice(0, 30);
}
const opts = () => ({name: R.name, capturedAt: R.profile && R.profile.through});
const fmtClock = s => { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const pad2 = n => String(n).padStart(2, "0");
const localDay = d => d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
const wait = ms => new Promise(r => setTimeout(r, ms));
const frames2 = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
const reducedMotion = () => Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

/* ------------------------------------------------------------ open / close */
async function open(fromHistory) {
  const shell = $("replayShell");
  if (!shell.open) shell.showModal();
  if (!fromHistory) history.pushState(Object.assign({}, history.state || {}, {replay: true, replayShare: null}), "");
  document.documentElement.classList.add("replay-open");
  resize();
  // Every opening reads the ledger again, so the film always reaches the day it's watched.
  await load();
  resize();
  paint();
}
function close() {
  pause();
  const shell = $("replayShell");
  if ($("replayShare").open) $("replayShare").close();
  if (shell.open) shell.close();
  document.documentElement.classList.remove("replay-open");
  const btn = $("replayBtn");
  if (btn) btn.focus({preventScroll: true});
}
function onPop() {
  const st = history.state || {};
  if (st.replay) {
    if (!$("replayShell").open) open(true);
    showShare(st.replayShare || null);
  } else if ($("replayShell").open) close();
}

function load() {
  if (!R.loading) R.loading = makeReplay().finally(() => { R.loading = null; });
  return R.loading;
}

/* The first Replay of a visit is made in view: the logs are read, the year fills in
   day by day, then the chapters are written. Later openings only show the screen if
   reading takes a moment. */
async function makeReplay() {
  const mode = R.profile ? "update" : "first", reduced = reducedMotion();
  let shown = false;
  const show = () => { if (!shown && $("replayShell").open) { shown = true; making.show(mode); } };
  const timer = mode === "first" ? (show(), 0) : setTimeout(show, 280);
  const began = performance.now();
  let body;
  try {
    const res = await fetch("/api/replay", {cache: "no-store"});
    body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || "HTTP " + res.status);
    if (!body.profile) throw new Error("the dashboard sent no Replay");
  } catch (e) {
    clearTimeout(timer);
    if (mode === "update") {
      await making.hide(true);
      setStatus("Replay couldn't update: " + e.message);
      return;
    }
    show();
    making.fail("Replay couldn't load: " + e.message);
    return;
  }
  clearTimeout(timer);
  R.loadedOn = localDay(new Date());
  const changed = !R.data || JSON.stringify(R.data.profile) !== JSON.stringify(body.profile);
  R.data = body;
  const stored = readName();
  R.name = cleanName(stored !== null ? stored : body.name_hint);
  const film = mode === "first" && !reduced;
  if (shown) {
    if (film) await wait(Math.max(0, 520 - (performance.now() - began)));
    await making.found(body.profile, film);
    making.step("write");
    await frames2();          // let "Writing your chapters" show before the score is made
  }
  if (changed) setProfile(body.profile);
  else renderIntro();
  if (shown) await making.done(mode, reduced);
  if (mode === "first" && (document.activeElement === $("replayShell") || document.activeElement === document.body)
      && !$("replayOverlay").hidden && $("replayLayout").hidden === false) {
    $("replayPlayBig").focus({preventScroll: true});
  }
}

/* ------------------------------------------------------------ making the Replay */
const MONTH_TAGS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const YEAR_COLS = 27;
/* Every date of the year as a dot: two half-year bands of week columns, Monday on top. */
function yearCells(year) {
  const out = [], day = new Date(year, 0, 1), offset = (day.getDay() + 6) % 7;
  for (let i = 0; day.getFullYear() === year; i++, day.setDate(day.getDate() + 1)) {
    const week = Math.floor((i + offset) / 7), band = week >= YEAR_COLS ? 1 : 0;
    // A month is named over its first Monday's column, so July opens the second band.
    const row = (i + offset) % 7;
    out.push({key: localDay(day), i, band, col: week - band * YEAR_COLS, row,
              month: row === 0 && day.getDate() <= 7 ? day.getMonth() : -1});
  }
  return out;
}
const making = (() => {
  const M = {raf: 0, cells: null, year: 0, active: null, through: "", end: 0, sweepStart: 0, sweepMs: 1150,
             sweeping: false, shownCount: -1, devices: 1, failed: false};
  const el = () => $("replayMaking");
  const shell = () => $("replayShell");
  const say = text => { $("replayMakingSay").textContent = text; };
  function lock(on) {
    const root = shell();
    if (on) root.dataset.making = "true"; else delete root.dataset.making;
    $("replayFilm").toggleAttribute("aria-busy", on);
    for (const node of root.querySelectorAll(".rp-toolbar, .rp-side, .rp-name")) {
      node.inert = on || (root.dataset.rendering === "true" && node.classList.contains("rp-toolbar"));
    }
  }
  function step(name) {
    const order = ["read", "gather", "write"], at = order.indexOf(name);
    for (const li of $("replayMakingSteps").children) {
      const i = order.indexOf(li.dataset.step);
      li.dataset.state = name === "done" || i < at ? "done" : i === at ? "active" : "";
    }
  }
  function count(n) {
    if (n === M.shownCount) return;
    M.shownCount = n;
    const box = $("replayMakingCount");
    box.firstElementChild.textContent = n < 0 ? "" : n.toLocaleString("en-US");
    box.lastElementChild.textContent = n < 0 ? "" : (n === 1 ? "active day" : "active days")
      + (M.devices > 1 ? ` · ${M.devices} devices` : "");
  }
  function show(mode) {
    const year = (R.profile && R.profile.year) || 2026;
    if (!M.cells || M.year !== year) { M.cells = yearCells(year); M.year = year; }
    M.active = null; M.sweeping = false; M.shownCount = -2; M.failed = false;
    const box = el();
    box.classList.remove("is-leaving");
    box.hidden = false;
    $("replayMakingTitle").textContent = mode === "update" ? "Updating your Replay" : "Making your Replay";
    $("replayMakingError").hidden = true;
    $("replayMakingRetry").hidden = true;
    $("replayMakingSteps").hidden = false;
    $("replayMakingSteps").children[1].lastElementChild.textContent = "Gathering your " + year;
    count(-1);
    step("read");
    lock(true);
    say(mode === "update" ? "Updating your Replay with your latest activity." : "Making your Replay from this device's logs.");
    if (!M.raf) M.raf = requestAnimationFrame(frame);
  }
  function found(p, animate) {
    const dates = (p && p.dates) || [];
    M.active = new Set(dates);
    M.devices = (p && p.devices) || 1;
    M.through = (p && p.through) || localDay(new Date());
    const last = M.cells.filter(c => c.key <= M.through);
    M.end = last.length ? last[last.length - 1].i : 0;
    M.sweepStart = performance.now();
    M.sweeping = animate;
    $("replayMakingSteps").children[1].lastElementChild.textContent = M.devices > 1
      ? `Gathering ${M.year} from ${M.devices} devices` : `Gathering your ${M.year}`;
    step("gather");
    if (!animate) { count(dates.length); return Promise.resolve(); }
    return wait(M.sweepMs + 80).then(() => { M.sweeping = false; count(dates.length); });
  }
  async function done(mode, reduced) {
    step("done");
    const p = R.profile, empty = !p || p.empty;
    $("replayMakingTitle").textContent = empty ? "Nothing to replay yet"
      : mode === "update" ? "Your Replay is up to date" : "Your Replay is ready";
    say(empty ? "There's no activity to replay yet." : `Your Replay is ready: ${p.dates.length.toLocaleString("en-US")} active ${p.dates.length === 1 ? "day" : "days"}, ${Sc.coverage(p)}.`);
    if (!empty) await wait(mode === "first" ? (reduced ? 900 : 620) : 320);
    await hide(reduced || empty);
  }
  async function hide(instant) {
    const box = el();
    if (!box.hidden && !instant && !reducedMotion()) {
      box.classList.add("is-leaving");
      await wait(430);
    }
    box.hidden = true;
    box.classList.remove("is-leaving");
    lock(false);
    if (M.raf) cancelAnimationFrame(M.raf);
    M.raf = 0;
  }
  function fail(message) {
    M.failed = true;
    $("replayMakingTitle").textContent = "Replay couldn't load";
    $("replayMakingSteps").hidden = true;
    count(-1);
    const err = $("replayMakingError");
    const reason = message.replace(/^Replay couldn't load: /, "").trim();
    err.textContent = reason.charAt(0).toUpperCase() + reason.slice(1) + (/[.!?]$/.test(reason) ? "" : ".")
      + " Your usage is safe; nothing was changed.";
    err.hidden = false;
    $("replayMakingRetry").hidden = false;
    $("replayMakingRetry").focus({preventScroll: true});
    say(message);
  }
  const easeInOut = q => q < .5 ? 4 * q * q * q : 1 - Math.pow(-2 * q + 2, 3) / 2;
  function frame(now) {
    M.raf = 0;
    const box = el();
    if (box.hidden || !shell().open) return;
    draw(now);
    M.raf = requestAnimationFrame(frame);
  }
  function draw(now) {
    const cv = $("replayMakingYear"), w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h || !M.cells) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    }
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const cell = w / YEAR_COLS, label = cell * 1.3, gap = cell * 1.0, r = cell * .3;
    const top = band => band * (label + 7 * cell + gap) + label;
    ctx.font = `400 ${Math.max(7, cell * .58)}px Menlo, "Cascadia Mono", Consolas, monospace`;
    ctx.fillStyle = "#7f9993";
    ctx.textBaseline = "alphabetic";
    for (const c of M.cells) if (c.month >= 0) ctx.fillText(MONTH_TAGS[c.month], c.col * cell + cell * .14, top(c.band) - cell * .42);
    const reduced = reducedMotion(), t = now / 1000;
    let reach = -1;
    if (M.active) {
      if (!M.sweeping) reach = Infinity;
      else {
        const q = Math.min(1, (now - M.sweepStart) / M.sweepMs);
        reach = q >= 1 ? Infinity : easeInOut(q) * M.end;
      }
    }
    // Waiting: a soft light runs through the year, left to right, band by band.
    const span = YEAR_COLS * 2 + 14, wave = reduced || M.failed ? -99 : (t * 19) % span - 7;
    let lit = 0;
    for (const c of M.cells) {
      const x = c.col * cell + cell / 2, y = top(c.band) + c.row * cell + cell / 2;
      ctx.beginPath();
      if (c.i <= reach) {
        if (c.key > M.through) {
          ctx.arc(x, y, r * .34, 0, 6.2832);
          ctx.fillStyle = "#294245";
          ctx.fill();
        } else if (M.active.has(c.key)) {
          lit++;
          const head = Number.isFinite(reach) ? Math.max(0, 1 - (reach - c.i) / 9) : 0;
          ctx.arc(x, y, r * (1 + head * .35), 0, 6.2832);
          ctx.fillStyle = head > 0 ? mixHex("#a8ecce", "#ffffff", head * .7) : "#a8ecce";
          ctx.fill();
        } else {
          ctx.arc(x, y, r * .78, 0, 6.2832);
          ctx.lineWidth = Math.max(1, cell * .09);
          ctx.strokeStyle = "#48615e";
          ctx.stroke();
        }
        continue;
      }
      const pos = c.col + c.band * YEAR_COLS + c.row * .4;
      const b = reduced ? 0 : Math.exp(-((pos - wave) ** 2) / 9);
      ctx.arc(x, y, r * (.5 + .42 * b), 0, 6.2832);
      ctx.fillStyle = mixHex("#2c4649", "#a8ecce", b * .85);
      ctx.fill();
    }
    if (M.active && M.sweeping) count(lit);
  }
  return {show, found, step, done, hide, fail};
})();
function mixHex(a, b, q) {
  const x = [1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16)), y = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16));
  return "rgb(" + x.map((v, i) => Math.round(v + (y[i] - v) * q)).join(",") + ")";
}

function setProfile(p) {
  R.profile = p;
  R.slides.clear();
  const empty = !p || p.empty || !(p.chapters || []).length;
  $("replayLayout").hidden = empty;
  $("replayEmpty").hidden = !empty;
  if (empty) {
    $("replayEmpty").innerHTML = "";
    const h = document.createElement("h2");
    h.textContent = "Nothing to replay yet";
    const para = document.createElement("p");
    para.textContent = "There's no " + ((p && p.year) || 2026) + " activity in this dashboard yet. Use your coding agents, and your Replay builds itself here.";
    $("replayEmpty").append(h, para);
    return;
  }
  R.tl = Sc.timeline(p);
  R.t = Math.min(R.t, R.tl.seconds - 0.001);
  R.current = -1;
  R.started = false;
  renderIntro();
  renderChapters();
  sync(true);
  ensureScore();
}

/* ------------------------------------------------------------ the page */
function renderIntro() {
  const p = R.profile;
  $("replayTitle").textContent = R.name ? `${R.name}’s Replay` : "Your Replay";
  $("replayNameLabel").textContent = R.name ? "Change the name on the greeting" : "Add your name to the greeting";
  $("replayCoverage").textContent = Sc.coverage(p);
  $("replayScope").textContent = `${p.devices} ${p.devices === 1 ? "device" : "devices"} · ${R.tl.chapters.length} chapters · ${R.tl.seconds} seconds`;
  const made = R.data && R.data.generated_at ? new Date(R.data.generated_at * 1000) : null;
  $("replayFresh").textContent = made ? "Up to date as of " + made.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}) : "";
  const when = s => new Date(s * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"});
  const devices = Sc.devicesNote(p, when, Date.now() / 1000);
  $("replayDevices").textContent = devices.line;
  $("replayDevicesWarn").textContent = devices.warn;
  renderOpenSource();
}

/* The open-source chapter is offered up front, beside the film: Sc.openSourceOffer says
   whether to offer the GitHub check, or what the last one found. */
function renderOpenSource(note) {
  const offer = Sc.openSourceOffer(R.data && R.data.open_source, R.profile), box = $("replayOpenSource");
  box.hidden = !offer;
  if (note !== undefined) $("replayOpenNote").textContent = note;
  if (!offer) return;
  box.dataset.state = offer.state;
  $("replayOpenEyebrow").textContent = offer.eyebrow;
  $("replayOpenTitle").textContent = offer.title;
  $("replayOpenText").textContent = offer.text;
  for (const [id, label] of [["replayOpenWatch", offer.watch], ["replayOpenCheck", offer.check], ["replayOpenForget", offer.forget]]) {
    $(id).hidden = !label;
    $(id).textContent = label || "";
  }
  // Once something was found or checked, checking again is the quiet choice.
  $("replayOpenCheck").classList.toggle("quiet", offer.state !== "offer");
}
function openSourceBusy(text) {
  for (const id of ["replayOpenWatch", "replayOpenCheck", "replayOpenForget"]) $(id).disabled = Boolean(text);
  $("replayOpenNote").textContent = text || "";
}
function watchOpenSource() {
  const i = R.tl ? R.tl.chapters.findIndex(c => c.key === "open_source") : -1;
  if (i >= 0) go(i);
}

async function checkOpenSource() {
  const info = (R.data && R.data.open_source) || {};
  const ok = await askConfirm({
    title: "Check your repositories on GitHub?",
    body: `<p>AgentTelemetry will ask GitHub about the ${esc(info.candidates || 0)} repositories your 2026 projects push to. GitHub receives their names (owner/repository) and this computer's address; nothing else leaves this machine.</p><p>Public repositories with a license become the “You built in the open” chapter.</p>`,
    ok: "Check repositories",
  });
  if (!ok) return;
  await openSourceAction("check", "Asking GitHub…", body =>
    body.partial ? "GitHub stopped answering partway. You can check again." : "");
}
/* Forgetting deletes the saved answers; the chapter leaves the film and the offer returns. */
function forgetOpenSource() {
  return openSourceAction("forget", "Forgetting…", () => "");
}
async function openSourceAction(action, busy, done) {
  openSourceBusy(busy);
  let note = "";
  try {
    const res = await fetch("/api/replay/open-source", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action})});
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || "HTTP " + res.status);
    await load();
    paint();
    note = done(body);
  } catch (e) {
    note = e.message;
  }
  openSourceBusy("");
  renderOpenSource(note);
  const next = ["replayOpenWatch", "replayOpenCheck"].map($).find(b => !b.hidden);
  if (next) next.focus({preventScroll: true});
}

function renderChapters() {
  const items = [], segments = [];
  R.tl.chapters.forEach((c, i) => {
    const li = document.createElement("li");
    const play = document.createElement("button");
    play.type = "button"; play.className = "rp-chapter";
    const idx = document.createElement("span"); idx.className = "rp-idx"; idx.textContent = pad2(i + 1);
    const name = document.createElement("span"); name.className = "rp-ctitle"; name.textContent = c.title;
    const dur = document.createElement("span"); dur.className = "rp-dur"; dur.textContent = fmtClock(c.seconds);
    play.append(idx, name, dur);
    play.addEventListener("click", () => go(i));
    const dl = document.createElement("button");
    dl.type = "button"; dl.className = "rp-dl";
    dl.setAttribute("aria-label", `Save ${c.title} as MP4`);
    dl.title = "Save chapter video";
    dl.innerHTML = '<svg class="ic sm" aria-hidden="true"><use href="#i-download"/></svg>';
    dl.addEventListener("click", () => exportVideo(i));
    li.append(play, dl);
    items.push(li);
    const seg = document.createElement("button");
    seg.type = "button"; seg.className = "rp-seg";
    seg.setAttribute("aria-label", "Go to " + c.title);
    seg.append(document.createElement("span"));
    seg.addEventListener("click", () => go(i));
    segments.push(seg);
  });
  $("replayChapters").replaceChildren(...items);
  $("replaySegments").replaceChildren(...segments);
  $("replayChapterCount").textContent = `All ${R.tl.chapters.length} chapters`;
}

function chapterAt(t) {
  const list = R.tl.chapters;
  let index = 0;
  for (let i = 0; i < list.length; i++) if (t + 0.0005 >= list[i].start) index = i;
  return index;
}

function sync(force) {
  if (!R.tl) return;
  const index = chapterAt(R.t), c = R.tl.chapters[index];
  if (index !== R.current || force) {
    R.current = index;
    $("replayChapterNum").textContent = pad2(index + 1) + " / " + pad2(R.tl.chapters.length);
    $("replayChapterName").textContent = c.title;
    $("replaySaveClip").setAttribute("aria-label", `Save ${c.title} as MP4`);
    $("replayNow").textContent = c.title + ". " + Sc.narration(c.key, R.profile, opts());
    Array.from($("replayChapters").children).forEach((li, i) => {
      li.classList.toggle("current", i === index);
      const b = li.querySelector(".rp-chapter");
      if (i === index) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
    });
  }
  const ended = R.t >= R.tl.seconds - 0.001 && !R.playing && R.started;
  $("replayFilm").dataset.playing = String(R.playing);
  $("replayOverlay").hidden = R.playing || (R.started && !ended);
  $("replayPlayCaption").textContent = ended ? "Watch again" : R.started ? "Resume" : R.muted ? "Play muted" : "Play with sound";
  $("replayPrev").disabled = index === 0;
  $("replayNext").disabled = index === R.tl.chapters.length - 1;
  $("replayToggle").setAttribute("aria-label", R.playing ? "Pause" : "Play");
  $("replayToggle").querySelector("use").setAttribute("href", R.playing ? "#i-pause" : "#i-play");
  $("replaySound").querySelector("use").setAttribute("href", R.muted ? "#i-mute" : "#i-sound");
  $("replaySound").setAttribute("aria-label", R.muted ? "Unmute music" : "Mute music");
  $("replayClock").textContent = fmtClock(R.t) + " / " + fmtClock(R.tl.seconds);
  fillSegments(R.t);
}
function fillSegments(t) {
  Array.from($("replaySegments").children).forEach((seg, i) => {
    const ch = R.tl.chapters[i], f = Math.max(0, Math.min(1, (t - ch.start) / ch.seconds));
    seg.firstElementChild.style.width = Math.round(f * 1000) / 10 + "%";
  });
}

/* ------------------------------------------------------------ drawing */
function resize() {
  const canvas = $("replayCanvas"), rect = canvas.getBoundingClientRect();
  if (!rect.width) return;
  const w = Math.min(Sc.W, Math.round(rect.width * (window.devicePixelRatio || 1)));
  if (canvas.width !== w) {
    canvas.width = w;
    canvas.height = Math.round(w * Sc.H / Sc.W);
  }
  paint();
}
function paint() {
  if (!R.tl || !R.tl.chapters.length) return;
  const canvas = $("replayCanvas"), ctx = canvas.getContext("2d");
  ctx.__scale = canvas.width / Sc.W;
  const index = chapterAt(R.t), c = R.tl.chapters[index];
  // Before the first play the film shows the opening chapter settled, as a poster.
  const t = R.started ? Math.min(c.seconds, R.t - c.start) : Math.max(0, c.seconds - 0.4);
  Sc.draw(ctx, c.key, t, R.profile, opts());
}
function frame() {
  R.raf = 0;
  if (!R.playing) return;
  const now = R.audio ? R.audio.currentTime : performance.now() / 1000;
  R.t = Math.min(R.tl.seconds, now - R.clockStart);
  if (R.t >= R.tl.seconds) {
    R.t = R.tl.seconds - 0.001;
    pause();
    sync();
    paint();
    return;
  }
  paint();
  sync();
  R.raf = requestAnimationFrame(frame);
}

/* ------------------------------------------------------------ sound */
function ensureScore() {
  const key = R.tl.seconds + ":" + R.tl.cues.join(",");
  if (R.scoreFor === key && R.score) return R.score;
  R.score = Md.synthesize(R.tl.seconds, R.tl.cues);
  R.scoreFor = key;
  R.buffer = null;
  return R.score;
}
function audioContext() {
  if (R.audio) return R.audio;
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  try {
    R.audio = new Ctx({sampleRate: Md.RATE});
  } catch (e) {
    try { R.audio = new Ctx(); } catch (e2) { return null; }
  }
  R.gain = R.audio.createGain();
  R.gain.gain.value = R.muted ? 0 : 0.82;
  R.gain.connect(R.audio.destination);
  return R.audio;
}
function startSound() {
  const ac = audioContext();
  if (!ac) { R.clockStart = performance.now() / 1000 - R.t; return; }
  const score = ensureScore();
  if (!R.buffer) {
    R.buffer = ac.createBuffer(2, score.left.length, score.rate);
    R.buffer.getChannelData(0).set(score.left);
    R.buffer.getChannelData(1).set(score.right);
  }
  if (ac.state === "suspended") ac.resume();
  stopSound();
  const src = ac.createBufferSource();
  src.buffer = R.buffer;
  src.connect(R.gain);
  src.start(0, Math.max(0, R.t));
  R.source = src;
  R.clockStart = ac.currentTime - R.t;
}
function stopSound() {
  if (R.source) { try { R.source.stop(); } catch (e) { /* already stopped */ } R.source.disconnect(); R.source = null; }
}

/* ------------------------------------------------------------ transport */
function play() {
  if (R.busy) return;       // the film shows the frames being saved
  if (!R.tl) return;
  if (R.t >= R.tl.seconds - 0.01) R.t = 0;
  R.started = true;
  R.playing = true;
  startSound();
  sync();
  if (!R.raf) R.raf = requestAnimationFrame(frame);
}
function pause() {
  if (!R.playing) return;
  if (R.audio) R.t = Math.min(R.tl.seconds - 0.001, R.audio.currentTime - R.clockStart);
  R.playing = false;
  stopSound();
  if (R.raf) cancelAnimationFrame(R.raf);
  R.raf = 0;
  sync();
}
function toggle() { R.playing ? pause() : play(); }
function go(i) {
  if (!R.tl || i < 0 || i >= R.tl.chapters.length) return;
  R.t = R.tl.chapters[i].start;
  R.current = -1;
  if (R.playing) startSound(); else play();
  sync();
  paint();
}
function sound() {
  R.muted = !R.muted;
  if (R.gain) R.gain.gain.value = R.muted ? 0 : 0.82;
  sync();
}

/* ------------------------------------------------------------ status */
function setStatus(text, fraction, cancellable) {
  const box = $("replayStatus");
  box.hidden = !text;
  $("replayStatusText").textContent = text || "";
  $("replayBar").hidden = fraction === undefined || fraction === null;
  if (fraction !== undefined && fraction !== null) $("replayBarFill").style.width = Math.round(fraction * 1000) / 10 + "%";
  $("replayCancel").hidden = !cancellable;
}

/* ------------------------------------------------------------ saving */
function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(reader.error || new Error("Couldn't read the file."));
    reader.readAsDataURL(blob);
  });
}
/* Browsers download the file; the native apps' web views can't, so the dashboard
   writes it into Downloads instead. */
async function save(name, blob) {
  if (NATIVE) {
    const data = await blobToBase64(blob);
    const res = await fetch("/api/replay/save", {method: "POST", headers: {"Content-Type": "application/json"},
                                                 body: JSON.stringify({name, data})});
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || "HTTP " + res.status);
    return `Saved to Downloads as “${body.name}”.`;
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  return `Saved “${name}”.`;
}

const chapterFile = (c, ext, kind) => `AgentTelemetry ${kind} 2026 - ${pad2(c.index + 1)} ${c.title}.${ext}`;

/* While a video is made, the film plays the frames as they're rendered, with progress on top. */
function renderView(on, title) {
  const shell = $("replayShell");
  if (on) shell.dataset.rendering = "true"; else delete shell.dataset.rendering;
  $("replayRender").hidden = !on;
  shell.querySelector(".rp-toolbar").inert = on;
  $("replaySaveClip").disabled = on;
  $("replaySaveAll").disabled = on;
  if (on) {
    $("replayRenderTitle").textContent = title;
    $("replayRenderPct").textContent = "0%";
    $("replayRenderFill").style.width = "0%";
    $("replayRenderChapter").textContent = "";
    $("replayRenderCancel").hidden = false;
  }
}

/* index: a chapter, or undefined for the full Replay. */
async function exportVideo(index) {
  if (R.busy) { setStatus("One save at a time: wait for the current one to finish."); return; }
  pause();
  const whole = index === undefined, chapters = whole ? R.tl.chapters : [R.tl.chapters[index]];
  const first = chapters[0], seconds = chapters.reduce((s, c) => s + c.seconds, 0);
  const name = whole ? "AgentTelemetry Replay 2026.mp4" : chapterFile(first, "mp4", "Replay");
  const controller = new AbortController();
  R.busy = controller;
  $("replayCancel").onclick = () => controller.abort();
  $("replayRenderCancel").onclick = () => controller.abort();
  const label = whole ? "the full Replay" : `“${first.title}”`;
  const film = $("replayCanvas"), filmCtx = film.getContext("2d");
  const offset = whole ? 0 : first.start;
  let shownChapter = -1;
  try {
    if (!(await Md.canExport())) throw new Error("This browser can't make MP4 video. Open the dashboard in Chrome, Edge or Safari to save it.");
    // Ask about sound first: without an audio encoder there is no soundtrack to make.
    const audioConfig = await Md.pickAudioConfig();
    setStatus("");
    renderView(true, whole ? "Saving your Replay" : `Saving “${first.title}”`);
    let audio = null;
    if (audioConfig) {
      const score = ensureScore();
      audio = whole ? score : Md.excerpt(score, first.start, first.seconds);
    }
    const canvas = document.createElement("canvas");
    canvas.width = Sc.W; canvas.height = Sc.H;
    const ctx = canvas.getContext("2d", {alpha: false});
    const frames = Math.round(seconds * FPS), o = opts();
    const {parts, sound, soundError} = await Md.encodeMp4({
      canvas, frames, fps: FPS, audio, audioConfig, signal: controller.signal,
      draw: (cv, i) => {
        const t = i / FPS + offset;
        const k = chapterAt(Math.min(t, R.tl.seconds - 0.0001)), c = R.tl.chapters[k];
        Sc.draw(ctx, c.key, t - c.start, R.profile, o);
        if (i % 3 === 0) filmCtx.drawImage(canvas, 0, 0, film.width, film.height);
        if (k !== shownChapter) {
          shownChapter = k;
          $("replayRenderChapter").textContent = whole
            ? `Chapter ${k + 1} of ${R.tl.chapters.length} · ${c.title}` : `Chapter ${k + 1} · ${c.title}`;
        }
      },
      onProgress: f => {
        const pct = Math.floor(f * 100) + "%";
        $("replayRenderPct").textContent = pct;
        $("replayRenderFill").style.width = Math.round(f * 1000) / 10 + "%";
        fillSegments(offset + f * seconds);
      },
    });
    $("replayRenderTitle").textContent = NATIVE ? "Saving to Downloads…" : "Saving…";
    $("replayRenderPct").textContent = "100%";
    $("replayRenderFill").style.width = "100%";
    $("replayRenderCancel").hidden = true;
    const saved = await save(name, new Blob(parts, {type: "video/mp4"}));
    setStatus(sound ? saved : saved + (soundError
      ? " It has no sound: the soundtrack couldn't be encoded (" + soundError + ")."
      : " It has no sound: this browser can't encode audio. Chrome, Edge or Safari can."));
  } catch (e) {
    setStatus(e.name === "AbortError" ? "Cancelled." : "Couldn't save the video: " + e.message);
  } finally {
    R.busy = null;
    renderView(false);
    sync();
    paint();
  }
}

/* ------------------------------------------------------------ share cards */
function canvasBlob(canvas) {
  return new Promise((resolve, reject) => canvas.toBlob(b => b ? resolve(b) : reject(new Error("Couldn't draw the image.")), "image/png"));
}
async function slideBlob(c) {
  if (R.slides.has(c.key)) return R.slides.get(c.key);
  const canvas = document.createElement("canvas"), film = document.createElement("canvas");
  canvas.width = film.width = Sc.W; canvas.height = film.height = Sc.H;
  Sc.drawSlide(canvas.getContext("2d"), c.key, R.profile, opts(), film);
  const blob = await canvasBlob(canvas);
  const entry = {blob, url: URL.createObjectURL(blob)};
  R.slides.set(c.key, entry);
  return entry;
}
async function cardBlob(layout) {
  if (R.cards.has(layout)) return R.cards.get(layout);
  const [w, h] = Sc.LAYOUTS[layout].size, canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  Sc.drawCard(canvas.getContext("2d"), R.profile, layout);
  const blob = await canvasBlob(canvas);
  const entry = {blob, url: URL.createObjectURL(blob)};
  R.cards.set(layout, entry);
  return entry;
}
const CARD_NAMES = [["portrait", "Portrait"], ["square", "Square"], ["wide", "Landscape"]];

function openShare() {
  pause();
  history.pushState(Object.assign({}, history.state || {}, {replay: true, replayShare: {image: null}}), "");
  showShare({image: null});
}
function navigateCard(image) {
  history.pushState(Object.assign({}, history.state || {}, {replay: true, replayShare: {image}}), "");
  showShare({image});
}
async function renderGallery() {
  const grid = $("replayShareGrid");
  if (grid.dataset.for === R.scoreFor + R.name && grid.children.length) return;
  grid.dataset.for = R.scoreFor + R.name;
  const items = R.tl.chapters.map(c => {
    const li = document.createElement("li");
    li.className = "rp-card";
    const view = document.createElement("button");
    view.type = "button"; view.className = "rp-card-view";
    view.setAttribute("aria-label", `View ${c.title} share card`);
    view.dataset.image = "slide:" + c.key;
    const img = document.createElement("img");
    img.alt = ""; img.decoding = "async";
    img.addEventListener("load", () => { view.dataset.ready = ""; }, {once: true});
    view.append(img);
    view.addEventListener("click", () => navigateCard("slide:" + c.key));
    const cap = document.createElement("span");
    cap.className = "rp-card-cap";
    const title = document.createElement("span"); title.textContent = c.title;
    const dl = document.createElement("button");
    dl.type = "button"; dl.className = "rp-fmt"; dl.textContent = "PNG";
    dl.setAttribute("aria-label", `Download ${c.title} PNG`);
    dl.addEventListener("click", () => saveSlide(c));
    cap.append(title, dl);
    li.append(view, cap);
    return {li, img, c};
  });
  grid.replaceChildren(...items.map(x => x.li));
  const sizes = CARD_NAMES.map(([layout, label]) => {
    const opt = document.createElement("div");
    opt.className = "rp-size";
    const view = document.createElement("button");
    view.type = "button"; view.textContent = label;
    view.dataset.image = "card:" + layout;
    view.addEventListener("click", () => navigateCard("card:" + layout));
    const dl = document.createElement("button");
    dl.type = "button"; dl.className = "rp-fmt"; dl.textContent = "PNG";
    dl.setAttribute("aria-label", `Download ${label} summary card PNG`);
    dl.addEventListener("click", () => saveCard(layout, label));
    opt.append(view, dl);
    return opt;
  });
  $("replayShareSizes").replaceChildren(...sizes);
  $("replaySlidePack").textContent = `Download all ${items.length} (ZIP)`;
  for (const x of items) {
    if (!$("replayShare").open) break;
    const entry = await slideBlob(x.c);
    x.img.src = entry.url;
    await new Promise(r => setTimeout(r, 0));
  }
}
async function showShare(view) {
  const dlg = $("replayShare");
  if (!view) {
    if (dlg.open) { dlg.close(); $("replayShareOpen").focus({preventScroll: true}); }
    R.viewed = null;
    return;
  }
  if (!R.tl) return;
  const card = typeof view.image === "string" ? view.image : null;
  const returnTo = R.viewed;
  if (card && !R.viewed) R.galleryScroll = dlg.scrollTop;
  R.viewed = card;
  dlg.dataset.view = card ? "card" : "gallery";
  $("replayGallery").hidden = Boolean(card);
  $("replayShareDetail").hidden = !card;
  $("replaySlidePack").hidden = Boolean(card);
  $("replayCardSave").hidden = !card;
  $("replayShareBackLabel").textContent = card ? "Back to cards" : "Back to Replay";
  if (!dlg.open) dlg.showModal();
  if (card) {
    const [kind, key] = card.split(":");
    const ch = R.tl.chapters.find(c => c.key === key);
    const layout = CARD_NAMES.find(x => x[0] === key);
    $("replayShareHeading").textContent = kind === "slide" && ch ? ch.title : (layout ? layout[1] + " summary" : "Share card");
    const entry = kind === "slide" && ch ? await slideBlob(ch) : layout ? await cardBlob(key) : null;
    if (entry) {
      $("replayShareImage").src = entry.url;
      $("replayShareImage").alt = $("replayShareHeading").textContent + " share card";
    }
    $("replayCardSave").onclick = () => kind === "slide" && ch ? saveSlide(ch) : layout && saveCard(key, layout[1]);
    dlg.scrollTop = 0;
    $("replayShareBack").focus({preventScroll: true});
  } else {
    $("replayShareHeading").textContent = "Share cards";
    renderGallery();
    if (returnTo) {
      dlg.scrollTop = R.galleryScroll;
      const back = dlg.querySelector(`[data-image="${returnTo}"]`);
      if (back) back.focus({preventScroll: true});
    } else {
      dlg.scrollTop = 0;
      $("replayShareBack").focus({preventScroll: true});
    }
  }
}
async function shareSave(task) {
  try { shareMsg(await task()); } catch (e) { shareMsg("Couldn't save: " + e.message); }
}
function shareMsg(text) {
  let el = $("replayShareMsg");
  if (!el) {
    el = document.createElement("p");
    el.id = "replayShareMsg"; el.className = "rp-share-msg"; el.setAttribute("role", "status");
    $("replayShare").append(el);
  }
  el.textContent = text;
  setStatus(text);
}
function saveSlide(c) { shareSave(async () => save(chapterFile(c, "png", "Replay"), (await slideBlob(c)).blob)); }
function saveCard(layout, label) { shareSave(async () => save(`AgentTelemetry Replay 2026 - ${label}.png`, (await cardBlob(layout)).blob)); }
function savePack() {
  shareSave(async () => {
    const files = [];
    for (const c of R.tl.chapters) {
      shareMsg(`Preparing ${c.title}…`);
      const entry = await slideBlob(c);
      files.push({name: `${pad2(c.index + 1)}-${c.slug}.png`, data: new Uint8Array(await entry.blob.arrayBuffer())});
    }
    for (const [layout, label] of CARD_NAMES) {
      const entry = await cardBlob(layout);
      files.push({name: `summary-${label.toLowerCase()}.png`, data: new Uint8Array(await entry.blob.arrayBuffer())});
    }
    return save("AgentTelemetry Replay 2026 - Slides.zip", new Blob(Md.zip(files), {type: "application/zip"}));
  });
}

/* ------------------------------------------------------------ name */
function editName() {
  $("replayNameEdit").hidden = true;
  $("replayNameForm").hidden = false;
  $("replayNameInput").value = R.name;
  $("replayNameInput").focus();
}
function saveName(e) {
  e.preventDefault();
  R.name = cleanName($("replayNameInput").value);
  try { localStorage.setItem(NAME_KEY, R.name); } catch (err) { /* private mode */ }
  $("replayNameForm").hidden = true;
  $("replayNameEdit").hidden = false;
  R.slides.clear();
  renderIntro();
  sync(true);
  paint();
  $("replayNameEdit").focus();
}

/* ------------------------------------------------------------ wiring */
function wire() {
  if (!$("replayShell") || !Sc || !Md) return;
  $("replayBtn").addEventListener("click", () => open(false));
  $("replayExit").addEventListener("click", () => history.back());
  $("replayShell").addEventListener("cancel", e => {
    e.preventDefault();
    if ($("replayNameForm").hidden === false) { $("replayNameForm").hidden = true; $("replayNameEdit").hidden = false; return; }
    history.back();
  });
  $("replayShare").addEventListener("cancel", e => { e.preventDefault(); history.back(); });
  $("replayShareBack").addEventListener("click", () => history.back());
  $("replayShareOpen").addEventListener("click", openShare);
  $("replayOpenCheck").addEventListener("click", checkOpenSource);
  $("replayOpenWatch").addEventListener("click", watchOpenSource);
  $("replayOpenForget").addEventListener("click", forgetOpenSource);
  $("replaySlidePack").addEventListener("click", savePack);
  $("replayPlayBig").addEventListener("click", () => (R.t >= R.tl.seconds - 0.01 ? go(0) : toggle()));
  $("replayToggle").addEventListener("click", toggle);
  $("replayPrev").addEventListener("click", () => go(R.current - 1));
  $("replayNext").addEventListener("click", () => go(R.current + 1));
  $("replayTapBack").addEventListener("click", () => go(R.current - 1));
  $("replayTapNext").addEventListener("click", () => go(R.current + 1));
  $("replaySound").addEventListener("click", sound);
  $("replaySaveClip").addEventListener("click", () => exportVideo(Math.max(0, R.current)));
  $("replaySaveAll").addEventListener("click", () => exportVideo(undefined));
  $("replayNameEdit").addEventListener("click", editName);
  $("replayNameForm").addEventListener("submit", saveName);
  const film = $("replayFilm");
  $("replayFull").hidden = !film.requestFullscreen;
  $("replayFull").addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else if (film.requestFullscreen) film.requestFullscreen().catch(() => {});
  });
  document.addEventListener("fullscreenchange", () => setTimeout(resize, 50));
  window.addEventListener("resize", () => { if ($("replayShell").open) resize(); });
  window.addEventListener("popstate", onPop);
  $("replayShell").addEventListener("keydown", e => {
    if ($("replayShare").open || e.altKey || e.ctrlKey || e.metaKey) return;
    if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); go(R.current + (e.key === "ArrowLeft" ? -1 : 1)); }
    else if (e.code === "Space" && !e.target.closest("button")) { e.preventDefault(); toggle(); }
    else if (e.key === "m" || e.key === "M") sound();
  });
  $("replayMakingRetry").addEventListener("click", () => load().then(() => { resize(); paint(); }));
  // Left open overnight, the film moves on to the new day when its tab comes back.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { pause(); return; }
    if ($("replayShell").open && !R.busy && R.loadedOn && R.loadedOn !== localDay(new Date())) load().then(paint);
  });
  if ((history.state || {}).replay) open(true).then(() => showShare(history.state.replayShare || null));
  else if (OPEN_ASKED) {
    // Taken off the address, so a reload or Back to the dashboard doesn't open it again.
    const url = new URL(location.href);
    if (url.searchParams.has("replay")) {
      url.searchParams.delete("replay");
      history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    }
    open(false);
  }
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
else wire();

window.ATReplay = {open, close, state: R, exportVideo, setProfile};
})();
