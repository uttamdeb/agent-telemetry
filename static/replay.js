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

const R = {
  data: null, profile: null, tl: null, score: null, scoreFor: "",
  t: 0, playing: false, started: false, muted: false, current: -1,
  audio: null, gain: null, source: null, clockStart: 0, raf: 0,
  name: "", busy: null, slides: new Map(), cards: new Map(), viewed: null, galleryScroll: 0,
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

/* ------------------------------------------------------------ open / close */
async function open(fromHistory) {
  const shell = $("replayShell");
  if (!shell.open) shell.showModal();
  if (!fromHistory) history.pushState(Object.assign({}, history.state || {}, {replay: true, replayShare: null}), "");
  document.documentElement.classList.add("replay-open");
  if (!R.data) await load();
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

async function load() {
  setStatus("Preparing your Replay…");
  try {
    const res = await fetch("/api/replay", {cache: "no-store"});
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "HTTP " + res.status);
    R.data = body;
  } catch (e) {
    setStatus("Replay couldn't load: " + e.message);
    return;
  }
  setStatus("");
  const stored = readName();
  R.name = cleanName(stored !== null ? stored : R.data.name_hint);
  setProfile(R.data.profile);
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
  const note = Sc.coverageNote(p);
  $("replayTokenNote").hidden = !note;
  $("replayTokenNote").textContent = note ? "Token totals: " + note : "";
  renderOffer();
}

function renderOffer() {
  const box = $("replayOffer"), info = (R.data && R.data.open_source) || {};
  box.replaceChildren();
  const checked = Boolean(info.checked_at);
  if (!info.candidates && !checked) { box.hidden = true; return; }
  box.hidden = false;
  const text = document.createElement("p");
  const action = document.createElement("button");
  action.type = "button";
  action.className = "rp-link";
  if (!checked) {
    text.textContent = `${info.candidates} of your 2026 projects ${info.candidates === 1 ? "is a GitHub repository" : "are GitHub repositories"}. Check which are public to add “You built in the open”.`;
    action.textContent = "Check GitHub…";
    action.onclick = checkOpenSource;
  } else {
    const n = ((R.profile.open_source || {}).repositories || []).length;
    text.textContent = n ? `${n} public, licensed ${n === 1 ? "repository" : "repositories"} found on GitHub.`
                         : "None of your GitHub projects is public with a license, so that chapter is skipped.";
    action.textContent = "Check again…";
    action.onclick = checkOpenSource;
  }
  box.append(text, action);
}

async function checkOpenSource() {
  const info = (R.data && R.data.open_source) || {};
  const ok = await askConfirm({
    title: "Check your repositories on GitHub?",
    body: `<p>AgentTelemetry will ask GitHub about the ${esc(info.candidates || 0)} repositories your 2026 projects push to. GitHub receives their names (owner/repository) and this computer's address; nothing else leaves this machine.</p><p>Public repositories with a license become the “You built in the open” chapter.</p>`,
    ok: "Check GitHub",
  });
  if (!ok) return;
  setStatus("Asking GitHub…");
  try {
    const res = await fetch("/api/replay/open-source", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action: "check"})});
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "HTTP " + res.status);
    R.data = null;
    await load();
    setStatus(body.partial ? "GitHub stopped answering partway; the rest can be checked later." : "");
    paint();
  } catch (e) {
    setStatus(e.message);
  }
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
  Array.from($("replaySegments").children).forEach((seg, i) => {
    const ch = R.tl.chapters[i], f = Math.max(0, Math.min(1, (R.t - ch.start) / ch.seconds));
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
  const label = whole ? "the full Replay" : `“${first.title}”`;
  try {
    if (!(await Md.canExport())) throw new Error("This browser can't make MP4 video. Open the dashboard in Chrome, Edge or Safari to save it.");
    // Ask about sound first: without an audio encoder there is no soundtrack to make.
    const audioConfig = await Md.pickAudioConfig();
    setStatus(`Rendering ${label}…`, 0, true);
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
        const t = i / FPS + (whole ? 0 : first.start);
        const k = chapterAt(Math.min(t, R.tl.seconds - 0.0001)), c = R.tl.chapters[k];
        Sc.draw(ctx, c.key, t - c.start, R.profile, o);
      },
      onProgress: f => setStatus(`Rendering ${label}… ${Math.floor(f * 100)}%`, f, true),
    });
    setStatus("Saving…", 1, false);
    const saved = await save(name, new Blob(parts, {type: "video/mp4"}));
    setStatus(sound ? saved : saved + (soundError
      ? " It has no sound: the soundtrack couldn't be encoded (" + soundError + ")."
      : " It has no sound: this browser can't encode audio. Chrome, Edge or Safari can."));
  } catch (e) {
    setStatus(e.name === "AbortError" ? "Cancelled." : "Couldn't save the video: " + e.message);
  } finally {
    R.busy = null;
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
  $("replayShareBackLabel").textContent = card ? "Back to cards" : "Back to replay";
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
function saveSlide(c) { shareSave(async () => save(chapterFile(c, "png", "Recaps"), (await slideBlob(c)).blob)); }
function saveCard(layout, label) { shareSave(async () => save(`AgentTelemetry Recaps 2026 - ${label}.png`, (await cardBlob(layout)).blob)); }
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
    return save("AgentTelemetry Recaps 2026 - Slides.zip", new Blob(Md.zip(files), {type: "application/zip"}));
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
  document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
  if ((history.state || {}).replay) open(true).then(() => showShare(history.state.replayShare || null));
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
else wire();

window.ATReplay = {open, close, state: R, exportVideo, setProfile};
})();
