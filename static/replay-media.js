/* Replay 2026 media: the original score, an MP4 writer, a ZIP writer and the
   WebCodecs export. Everything runs in this page; nothing is fetched or installed.
   Loaded by index.html before replay.js; the tests load it in Node. */
(function (root) {
"use strict";

/* ---------------------------------------------------------------- score */
const RATE = 48000;
const BEAT = 0.5;                       // 120 beats per minute
const CHORDS = [[38, [57, 62, 64, 65, 69]], [34, [57, 60, 62, 65, 69]],
                [41, [57, 60, 64, 65, 72]], [36, [55, 60, 62, 64, 67]]];
const MOTIF = [0, 2, 1, 4, 3, 2, 0, 1, 4, 2, 1, 3, 0, 2, 3, 1];
const TAU = 2 * Math.PI;

const hz = midi => 440 * Math.pow(2, (midi - 69) / 12);
/* Python's round(): halves go to the even neighbour. Bar counts depend on it. */
function pyRound(x) {
  const f = Math.floor(x), d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}
/* A small seeded generator, so every render of the same Replay sounds the same. */
function gaussian(seed) {
  let s = seed >>> 0, spare = null;
  const uniform = () => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return () => {
    if (spare !== null) { const v = spare; spare = null; return v; }
    let u = 0, v = 0;
    while (u <= 1e-12) u = uniform();
    v = uniform();
    const m = Math.sqrt(-2 * Math.log(u));
    spare = m * Math.sin(TAU * v);
    return m * Math.cos(TAU * v);
  };
}

/* Stereo score for `seconds`, with a tick on each of `tokenCues` (seconds).
   Returns {rate, left, right}. Mirrors the prototype's score.py note for note. */
function synthesize(seconds, tokenCues) {
  const n = pyRound(seconds * RATE);
  const L = new Float32Array(n), R = new Float32Array(n);
  const normal = gaussian(2026);
  const put = (when, mono, pan, gain) => {
    const start = pyRound(when * RATE);
    if (start >= n) return;
    const len = Math.min(mono.length, n - start);
    const gl = Math.sqrt((1 - pan) / 2) * gain, gr = Math.sqrt((1 + pan) / 2) * gain;
    for (let i = 0; i < len; i++) { const v = mono[i]; L[start + i] += v * gl; R[start + i] += v * gr; }
  };
  const plucks = new Map();
  const pluck = (note, length, decay) => {
    const key = note + "/" + length + "/" + decay;
    if (plucks.has(key)) return plucks.get(key);
    const len = pyRound(length * RATE), out = new Float32Array(len), w = TAU * hz(note) / RATE;
    for (let i = 0; i < len; i++) {
      const t = i / RATE, a = i * w;
      const signal = Math.sin(a + 0.23 * Math.sin(2 * a) * Math.exp(-9 * t)) + 0.16 * Math.sin(3 * a);
      out[i] = signal * (1 - Math.exp(-t * 145)) * Math.exp(-decay * t) * Math.min(1, (length - t) * 20);
    }
    plucks.set(key, out);
    return out;
  };
  const padLen = pyRound(2.2 * RATE);
  const kickLen = pyRound(0.27 * RATE), hatLen = pyRound(0.14 * RATE);
  const kick = new Float32Array(kickLen);
  for (let i = 0; i < kickLen; i++) {
    const t = i / RATE;
    kick[i] = Math.sin(TAU * (47 * t + 3.2 * (1 - Math.exp(-25 * t)))) * Math.exp(-17 * t);
  }
  const bars = pyRound(seconds / 2);
  for (let bar = 0; bar < bars; bar++) {
    const start = bar * 4 * BEAT;
    const [rootNote, chord] = CHORDS[bar % 4];
    const pans = [-0.72, 0.65, -0.36, 0.51];
    for (let k = 0; k < 4; k++) {
      const f = hz(chord[k] - 12), pad = new Float32Array(padLen);
      for (let i = 0; i < padLen; i++) {
        const t = i / RATE;
        const env = Math.max(0, Math.min(1, Math.min(t * 2, (2.2 - t) * 2)));
        pad[i] = (0.5 * Math.sin(TAU * f * t) + 0.3 * Math.sin(TAU * f * 1.003 * t)
                  + 0.15 * Math.sin(TAU * f * 2 * t)) * env;
      }
      put(start, pad, pans[k], 0.04);
    }
    for (let step = 0; step < 8; step++) {
      const when = start + step * BEAT / 2;
      let note = chord[MOTIF[(8 * bar + step) % MOTIF.length]];
      if (bar % 8 === 7 && (step === 4 || step === 6 || step === 7)) note += 12;
      const lead = pluck(note + 12, 0.64, 8.0);
      const strength = ([0, 3, 6].includes(step) ? 0.14 : 0.09) * (bar === 0 ? 0.75 : 1);
      const pan = step % 2 === 0 ? -0.22 : 0.24;
      put(when, lead, pan, strength);
      put(when + 0.375, lead, -pan * 2.8, strength * 0.33);
      put(when + 0.75, lead, pan * 2.4, strength * 0.12);
    }
    if (bar < 1) continue;
    for (let beat = 0; beat < 4; beat++) {
      const when = start + beat * BEAT;
      put(when, kick, 0, beat % 2 === 0 ? 0.39 : 0.34);
      const bass = rootNote + (beat === 3 && bar % 2 ? 12 : 0);
      put(when + 0.065, pluck(bass, 0.43, 4.5), 0, 0.21);
      const noise = new Float32Array(hatLen), hats = new Float32Array(hatLen);
      let previous = 0;
      for (let i = 0; i < hatLen; i++) {
        const white = normal();
        noise[i] = (white - previous) * 0.52;
        previous = white;
        hats[i] = noise[i] * Math.exp(-45 * i / RATE);
      }
      put(when + 0.25, hats, beat % 2 ? -0.36 : 0.4, 0.064);
      if (beat % 2) {
        const snare = new Float32Array(hatLen);
        for (let i = 0; i < hatLen; i++) {
          const t = i / RATE;
          snare[i] = noise[i] * Math.exp(-31 * t) + 0.31 * Math.sin(TAU * 174 * t) * Math.exp(-27 * t);
        }
        put(when + 0.006, snare, -0.06, 0.14);
      }
    }
  }
  (tokenCues || []).forEach((when, index) => {
    put(when, pluck(76 + Math.min(index, 12), 0.105, 31), index % 2 === 0 ? -0.10 : 0.10, 0.125);
  });
  // Taper only the outer edges: chapters share one continuous music bed.
  const fadeIn = Math.floor(RATE / 5), fadeOut = Math.min(n, pyRound(0.83 * RATE));
  for (let i = 0; i < fadeIn && i < n; i++) { const g = fadeIn > 1 ? i / (fadeIn - 1) : 1; L[i] *= g; R[i] *= g; }
  for (let i = 0; i < fadeOut; i++) {
    const g = fadeOut > 1 ? 1 - i / (fadeOut - 1) : 0, j = n - fadeOut + i;
    L[j] *= g; R[j] *= g;
  }
  let peak = 0;
  for (let i = 0; i < n; i++) {
    L[i] = Math.tanh(L[i] * 1.66); R[i] = Math.tanh(R[i] * 1.66);
    peak = Math.max(peak, Math.abs(L[i]), Math.abs(R[i]));
  }
  const gain = peak ? Math.min(0.86 / peak, 1.75) : 1;
  for (let i = 0; i < n; i++) { L[i] *= gain; R[i] *= gain; }
  return {rate: RATE, left: L, right: R};
}

/* One chapter's share of the continuous score, with the prototype's short fades. */
function excerpt(score, start, seconds) {
  const a = pyRound(start * score.rate), len = pyRound(seconds * score.rate);
  const L = score.left.slice(a, a + len), R = score.right.slice(a, a + len);
  const fin = pyRound(0.12 * score.rate), fout = pyRound(0.20 * score.rate);
  for (let i = 0; i < L.length; i++) {
    const g = Math.min(1, i / fin, (L.length - i) / fout);
    L[i] *= g; R[i] *= g;
  }
  return {rate: score.rate, left: L, right: R};
}

/* ---------------------------------------------------------------- MP4 */
const te = new TextEncoder();
function u8(...parts) {
  let size = 0;
  for (const p of parts) size += p.length;
  const out = new Uint8Array(size);
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}
const be16 = v => new Uint8Array([(v >>> 8) & 255, v & 255]);
const be32 = v => new Uint8Array([(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255]);
const fourcc = s => te.encode(s);
function box(type, ...payload) { const body = u8(...payload); return u8(be32(body.length + 8), fourcc(type), body); }
function full(type, version, flags, ...payload) {
  return box(type, new Uint8Array([version, (flags >>> 16) & 255, (flags >>> 8) & 255, flags & 255]), ...payload);
}
const zeros = n => new Uint8Array(n);
const MATRIX = u8(be32(0x00010000), be32(0), be32(0), be32(0), be32(0x00010000), be32(0), be32(0), be32(0), be32(0x40000000));

/* Descriptor length in the 4-byte form every player accepts. */
const descLen = n => new Uint8Array([0x80 | ((n >>> 21) & 127), 0x80 | ((n >>> 14) & 127), 0x80 | ((n >>> 7) & 127), n & 127]);
function descriptor(tag, ...payload) { const body = u8(...payload); return u8(new Uint8Array([tag]), descLen(body.length), body); }

function esds(asc, bitrate) {
  const decoderSpecific = descriptor(0x05, asc);
  const decoderConfig = descriptor(0x04, new Uint8Array([0x40, 0x15]), new Uint8Array([0, 0, 0]),
                                   be32(bitrate), be32(bitrate), decoderSpecific);
  const sl = descriptor(0x06, new Uint8Array([0x02]));
  return full("esds", 0, 0, descriptor(0x03, be16(1), new Uint8Array([0]), decoderConfig, sl));
}

/* Samples are kept in memory in decode order; `finish()` lays out ftyp, moov
   (before the media, so players can start at once) and mdat. */
class Mp4Writer {
  constructor({width, height, fps, video, audio}) {
    this.width = width; this.height = height; this.fps = fps;
    this.video = video;                   // {codec, description}
    this.audio = audio;                   // {codec:"mp4a.40.2"|"opus", description, rate, channels, bitrate} or null
    this.v = []; this.a = [];
  }
  addVideo(data, frame, key) { this.v.push({data, frame, key}); }
  addAudio(data, frames) { this.a.push({data, frames}); }

  _videoTrak(durationMs, offsets) {
    const v = this.v, timescale = this.fps * 1000, delta = 1000;
    // Presentation order may differ from decode order (B-frames): composition offsets.
    const shift = v.reduce((m, s, i) => Math.max(m, i - s.frame), 0);
    const ctts = v.map((s, i) => (s.frame + shift - i) * delta);
    const needCtts = ctts.some(x => x !== ctts[0]) || shift > 0;
    const sync = v.map((s, i) => s.key ? i + 1 : 0).filter(Boolean);
    const avc1 = box("avc1", zeros(6), be16(1), zeros(16), be16(this.width), be16(this.height),
                     be32(0x00480000), be32(0x00480000), be32(0), be16(1), zeros(32), be16(0x18), be16(0xffff),
                     box("avcC", this.video.description),
                     box("colr", fourcc("nclx"), be16(1), be16(1), be16(1), new Uint8Array([0])),
                     box("pasp", be32(1), be32(1)));
    const entries = [];
    if (needCtts) {
      let run = 1;
      for (let i = 1; i <= ctts.length; i++) {
        if (i < ctts.length && ctts[i] === ctts[i - 1]) { run++; continue; }
        entries.push(u8(be32(run), be32(ctts[i - 1])));
        run = 1;
      }
    }
    const stbl = box("stbl",
      full("stsd", 0, 0, be32(1), avc1),
      full("stts", 0, 0, be32(1), be32(v.length), be32(delta)),
      full("stss", 0, 0, be32(sync.length), ...sync.map(be32)),
      ...(needCtts ? [full("ctts", 0, 0, be32(entries.length), ...entries)] : []),
      full("stsc", 0, 0, be32(1), be32(1), be32(1), be32(1)),
      full("stsz", 0, 0, be32(0), be32(v.length), ...v.map(s => be32(s.data.length))),
      full("stco", 0, 0, be32(offsets.length), ...offsets.map(be32)));
    const mediaDuration = v.length * delta;
    const edts = shift ? box("edts", full("elst", 0, 0, be32(1), be32(durationMs), be32(shift * delta), be32(0x00010000))) : new Uint8Array(0);
    return box("trak",
      full("tkhd", 0, 3, be32(0), be32(0), be32(1), be32(0), be32(durationMs), zeros(8), be16(0), be16(0),
           be16(0), be16(0), MATRIX, be32(this.width << 16), be32(this.height << 16)),
      edts,
      box("mdia",
        full("mdhd", 0, 0, be32(0), be32(0), be32(timescale), be32(mediaDuration), be16(0x55c4), be16(0)),
        full("hdlr", 0, 0, be32(0), fourcc("vide"), zeros(12), te.encode("VideoHandler\0")),
        box("minf",
          full("vmhd", 0, 1, zeros(8)),
          box("dinf", full("dref", 0, 0, be32(1), full("url ", 0, 1))),
          stbl)));
  }

  _audioTrak(durationMs, offsets) {
    const a = this.a, au = this.audio, rate = au.rate;
    let entry, preSkip = 0;
    if (au.codec === "opus") {
      const head = au.description && au.description.length >= 19 ? au.description : null;
      preSkip = head ? head[10] | (head[11] << 8) : 312;
      entry = box("Opus", zeros(6), be16(1), zeros(8), be16(au.channels), be16(16), be32(0), be32(rate << 16),
                  box("dOps", new Uint8Array([0, au.channels]), be16(preSkip), be32(rate), be16(0), new Uint8Array([0])));
    } else {
      entry = box("mp4a", zeros(6), be16(1), zeros(8), be16(au.channels), be16(16), be32(0), be32(rate << 16),
                  esds(au.description, au.bitrate));
    }
    const runs = [];
    for (const s of a) {
      const last = runs[runs.length - 1];
      if (last && last.delta === s.frames) last.count++;
      else runs.push({count: 1, delta: s.frames});
    }
    const total = a.reduce((sum, s) => sum + s.frames, 0);
    // Encoders start with priming samples (2112 for Apple's AAC). The edit list skips
    // them and ends the track at the score's own length, so music stays on the beat.
    const delay = Math.max(0, Math.min(total, au.delay === undefined ? preSkip : au.delay));
    const length = Math.max(0, Math.min(total - delay, au.length || total));
    const shownMs = Math.round(length * 1000 / rate);
    return box("trak",
      full("tkhd", 0, 3, be32(0), be32(0), be32(2), be32(0), be32(shownMs), zeros(8), be16(0), be16(1),
           be16(0x0100), be16(0), MATRIX, be32(0), be32(0)),
      box("edts", full("elst", 0, 0, be32(1), be32(shownMs), be32(delay), be32(0x00010000))),
      box("mdia",
        full("mdhd", 0, 0, be32(0), be32(0), be32(rate), be32(total), be16(0x55c4), be16(0)),
        full("hdlr", 0, 0, be32(0), fourcc("soun"), zeros(12), te.encode("SoundHandler\0")),
        box("minf",
          full("smhd", 0, 0, be16(0), be16(0)),
          box("dinf", full("dref", 0, 0, be32(1), full("url ", 0, 1))),
          box("stbl",
            full("stsd", 0, 0, be32(1), entry),
            full("stts", 0, 0, be32(runs.length), ...runs.map(r => u8(be32(r.count), be32(r.delta)))),
            full("stsc", 0, 0, be32(1), be32(1), be32(1), be32(1)),
            full("stsz", 0, 0, be32(0), be32(a.length), ...a.map(s => be32(s.data.length))),
            full("stco", 0, 0, be32(offsets.length), ...offsets.map(be32)),
            // AAC frames overlap their neighbour: each needs the one before it decoded
            // first ("roll" -1). With this, AVFoundation trims the priming by the edit
            // list alone, as ffmpeg does, instead of trimming it twice.
            ...(au.codec === "opus" ? [] : [
              full("sgpd", 1, 0, fourcc("roll"), be32(2), be32(1), be16(0xffff)),
              full("sbgp", 0, 0, fourcc("roll"), be32(1), be32(a.length), be32(1))])))));
  }

  /* Interleave by time so a player never waits on one track. */
  _order() {
    const order = [];
    const vStep = 1 / this.fps, rate = this.audio ? this.audio.rate : 1;
    let i = 0, j = 0, aTime = 0;
    while (i < this.v.length || j < this.a.length) {
      const vt = i < this.v.length ? i * vStep : Infinity;
      const at = j < this.a.length ? aTime : Infinity;
      if (vt <= at) order.push(["v", i++]);
      else { order.push(["a", j]); aTime += this.a[j].frames / rate; j++; }
    }
    return order;
  }

  /* Returns the file as an array of Uint8Arrays (one Blob part each). */
  finish() {
    const durationMs = Math.round(this.v.length * 1000 / this.fps);
    const ftyp = box("ftyp", fourcc("isom"), be32(0x200), fourcc("isom"), fourcc("iso2"), fourcc("avc1"), fourcc("mp41"));
    const order = this._order();
    const build = (vOff, aOff) => box("moov",
      full("mvhd", 0, 0, be32(0), be32(0), be32(1000), be32(durationMs), be32(0x00010000), be16(0x0100), zeros(10),
           MATRIX, zeros(24), be32(this.audio ? 3 : 2)),
      this._videoTrak(durationMs, vOff),
      ...(this.audio && this.a.length ? [this._audioTrak(durationMs, aOff)] : []));
    const placeholder = build(this.v.map(() => 0), this.a.map(() => 0));
    let media = 0;
    for (const [kind, k] of order) media += (kind === "v" ? this.v[k] : this.a[k]).data.length;
    let at = ftyp.length + placeholder.length + 8;
    if (at + media > 0xffffffff) throw new Error("The video is too large to save.");
    const vOff = new Array(this.v.length), aOff = new Array(this.a.length);
    for (const [kind, k] of order) {
      if (kind === "v") { vOff[k] = at; at += this.v[k].data.length; }
      else { aOff[k] = at; at += this.a[k].data.length; }
    }
    const moov = build(vOff, aOff);
    if (moov.length !== placeholder.length) throw new Error("MP4 layout changed size");
    const parts = [ftyp, moov, u8(be32(media + 8), fourcc("mdat"))];
    for (const [kind, k] of order) parts.push((kind === "v" ? this.v[k] : this.a[k]).data);
    return parts;
  }
}

/* ---------------------------------------------------------------- ZIP */
const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();
function crc32(bytes) {
  let c = 0xFFFFFFFF;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}
const le16 = v => new Uint8Array([v & 255, (v >>> 8) & 255]);
const le32 = v => new Uint8Array([v & 255, (v >>> 8) & 255, (v >>> 16) & 255, (v >>> 24) & 255]);

/* Stored (already-compressed PNGs) ZIP with UTF-8 names. files: [{name, data}] */
function zip(files, when) {
  const d = when || new Date();
  const dosTime = (d.getHours() << 11) | (d.getMinutes() << 5) | Math.floor(d.getSeconds() / 2);
  const dosDate = ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
  const parts = [], central = [];
  let offset = 0;
  for (const f of files) {
    const name = te.encode(f.name), crc = crc32(f.data), size = f.data.length;
    const local = u8(le32(0x04034b50), le16(20), le16(0x0800), le16(0), le16(dosTime), le16(dosDate),
                     le32(crc), le32(size), le32(size), le16(name.length), le16(0), name);
    parts.push(local, f.data);
    central.push(u8(le32(0x02014b50), le16(20), le16(20), le16(0x0800), le16(0), le16(dosTime), le16(dosDate),
                    le32(crc), le32(size), le32(size), le16(name.length), le16(0), le16(0), le16(0), le16(0),
                    le32(0), le32(offset), name));
    offset += local.length + size;
  }
  const dir = u8(...central);
  parts.push(dir, u8(le32(0x06054b50), le16(0), le16(0), le16(files.length), le16(files.length),
                     le32(dir.length), le32(offset), le16(0)));
  return parts;
}

/* ---------------------------------------------------------------- export */
// 5 Mbps keeps the paper grain and type clean at 1080×1920 and 60 fps while the
// full minute stays small enough to send (about 35 MB).
const BITRATE = 5e6;
const VIDEO_CODECS = ["avc1.640033", "avc1.64002A", "avc1.4D402A", "avc1.42E02A", "avc1.42002A"];

async function pickVideoConfig(width, height, fps, bitrate) {
  if (typeof VideoEncoder === "undefined") return null;
  for (const codec of VIDEO_CODECS) {
    const config = {codec, width, height, framerate: fps, bitrate, bitrateMode: "variable",
                    latencyMode: "quality", avc: {format: "avc"}};
    try {
      const r = await VideoEncoder.isConfigSupported(config);
      if (r.supported) return r.config || config;
    } catch (e) { /* try the next profile */ }
  }
  return null;
}

async function pickAudioConfig() {
  if (typeof AudioEncoder === "undefined") return null;
  for (const codec of ["mp4a.40.2", "opus"]) {
    const config = {codec, sampleRate: RATE, numberOfChannels: 2, bitrate: 192000};
    try {
      const r = await AudioEncoder.isConfigSupported(config);
      if (r.supported) return config;
    } catch (e) { /* next */ }
  }
  return null;
}

/* AudioEncoder's description is the AudioSpecificConfig in Chrome, but Safari hands
   over Apple's whole "magic cookie", an MPEG-4 ES descriptor. Take the
   DecoderSpecificInfo (tag 5) out of it so esds holds just the config. */
function audioSpecificConfig(d) {
  if (!d || !d.length || (d[0] !== 0x03 && d[0] !== 0x04)) return d;
  const find = (start, end) => {
    let i = start;
    while (i < end) {
      const tag = d[i++];
      let len = 0, k = 0, more = true;
      while (more && i < end && k++ < 4) { more = (d[i] & 0x80) !== 0; len = (len << 7) | (d[i++] & 0x7f); }
      const body = i, stop = Math.min(end, i + len);
      if (tag === 0x05) return d.subarray(body, stop);
      let inner = -1;
      if (tag === 0x03) {
        const flags = d[body + 2];
        inner = body + 3;
        if (flags & 0x80) inner += 2;
        if (flags & 0x40) inner += 1 + d[inner];
        if (flags & 0x20) inner += 2;
      } else if (tag === 0x04) {
        inner = body + 13;
      }
      if (inner >= 0) { const found = find(inner, stop); if (found) return found; }
      i = stop;
    }
    return null;
  };
  const asc = find(0, d.length);
  return asc && asc.length >= 2 ? asc.slice() : d;
}

/* How many priming samples this browser's AAC encoder puts first: encode a click,
   decode it, see where it lands. Apple's encoder (Safari, Chrome on macOS) uses 2112,
   the fallback when the round trip isn't possible. */
const AAC_PRIMING = 2112;
async function measureAudioDelay(config) {
  if (typeof AudioDecoder === "undefined" || typeof AudioEncoder === "undefined") return null;
  try {
    const n = Math.round(config.sampleRate / 2), at = 4800, pcm = new Float32Array(n * 2);
    for (let i = 0; i < 64; i++) pcm[at + i] = pcm[n + at + i] = 0.8 * Math.sin(i / 64 * Math.PI);
    const chunks = [];
    let described = null, failed = false;
    const enc = new AudioEncoder({
      output: (c, m) => {
        const data = new Uint8Array(c.byteLength);
        c.copyTo(data);
        chunks.push({type: c.type, timestamp: c.timestamp, duration: c.duration, data});
        if (m && m.decoderConfig && !described) described = m.decoderConfig;
      },
      error: () => { failed = true; },
    });
    enc.configure(config);
    const clip = new AudioData({format: "f32-planar", sampleRate: config.sampleRate, numberOfFrames: n,
                                numberOfChannels: 2, timestamp: 0, data: pcm});
    enc.encode(clip);
    clip.close();
    await enc.flush();
    enc.close();
    if (failed || !described || !chunks.length) return null;
    const heard = [];
    const dec = new AudioDecoder({
      output: d => {
        const f = new Float32Array(d.numberOfFrames);
        d.copyTo(f, {planeIndex: 0, format: "f32-planar"});
        heard.push(f);
        d.close();
      },
      error: () => { failed = true; },
    });
    dec.configure(described);
    for (const c of chunks) dec.decode(new EncodedAudioChunk(c));
    await dec.flush();
    dec.close();
    if (failed) return null;
    let peak = 0, index = -1, offset = 0;
    for (const f of heard) {
      for (let i = 0; i < f.length; i++) if (Math.abs(f[i]) > peak) { peak = Math.abs(f[i]); index = offset + i; }
      offset += f.length;
    }
    const delay = index - (at + 32);
    return peak > 0.2 && delay >= 0 && delay <= 8192 ? delay : null;
  } catch (e) {
    return null;
  }
}

const bytesOf = d => ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength).slice()
                                           : new Uint8Array(d).slice();

/* Can this browser save Replay videos? */
async function canExport() {
  return Boolean(await pickVideoConfig(1080, 1920, 60, BITRATE));
}

/* Encode `frames` frames drawn by draw(canvas, frameIndex) plus `audio` into an MP4.
   onProgress(fraction). `audioConfig` is pickAudioConfig()'s answer when the caller
   already asked (undefined: ask here). Returns {parts, sound, soundError}: the MP4 as
   an array of Uint8Array parts, whether it carries the soundtrack, and why not when
   the audio encoder failed (the video is still worth keeping). Both encoders are
   closed however it ends: done, cancelled or failed. */
async function encodeMp4({canvas, frames, fps, draw, audio, audioConfig, onProgress, signal, bitrate}) {
  const width = canvas.width, height = canvas.height;
  const vConfig = await pickVideoConfig(width, height, fps, bitrate || BITRATE);
  if (!vConfig) throw new Error("This browser can't encode H.264 video. Use Chrome, Edge or Safari.");
  const aConfig = !audio ? null : audioConfig === undefined ? await pickAudioConfig() : audioConfig;
  let failure = null, audioFailure = null, vDescription = null, aDescription = null;
  const v = [], a = [];
  let venc = null, aenc = null;
  const close = enc => { try { if (enc && enc.state !== "closed") enc.close(); } catch (e) { /* already gone */ } };
  try {
    venc = new VideoEncoder({
      output: (chunk, meta) => {
        if (meta && meta.decoderConfig && meta.decoderConfig.description && !vDescription)
          vDescription = bytesOf(meta.decoderConfig.description);
        const data = new Uint8Array(chunk.byteLength);
        chunk.copyTo(data);
        v.push({data, frame: Math.round(chunk.timestamp * fps / 1e6), key: chunk.type === "key"});
      },
      error: e => { failure = failure || e; },
    });
    venc.configure(vConfig);
    if (aConfig) {
      try {
        aenc = new AudioEncoder({
          output: (chunk, meta) => {
            if (meta && meta.decoderConfig && meta.decoderConfig.description && !aDescription)
              aDescription = bytesOf(meta.decoderConfig.description);
            const data = new Uint8Array(chunk.byteLength);
            chunk.copyTo(data);
            a.push({data, duration: chunk.duration, timestamp: chunk.timestamp});
          },
          error: e => { audioFailure = audioFailure || e; },
        });
        aenc.configure(aConfig);
        const block = 4800, total = audio.left.length;
        for (let at = 0; at < total && !audioFailure; at += block) {
          const count = Math.min(block, total - at), planar = new Float32Array(count * 2);
          planar.set(audio.left.subarray(at, at + count), 0);
          planar.set(audio.right.subarray(at, at + count), count);
          const data = new AudioData({format: "f32-planar", sampleRate: audio.rate, numberOfFrames: count,
                                      numberOfChannels: 2, timestamp: Math.round(at * 1e6 / audio.rate), data: planar});
          try { aenc.encode(data); } finally { data.close(); }
        }
      } catch (e) {
        audioFailure = audioFailure || e;
      }
    }
    const gop = fps * 2;
    for (let i = 0; i < frames; i++) {
      if (signal && signal.aborted) throw new DOMException("Cancelled", "AbortError");
      if (failure) throw failure;
      draw(canvas, i);
      const frame = new VideoFrame(canvas, {timestamp: Math.round(i * 1e6 / fps), duration: Math.round(1e6 / fps)});
      try { venc.encode(frame, {keyFrame: i % gop === 0}); } finally { frame.close(); }
      while (venc.encodeQueueSize > 6) await new Promise(r => setTimeout(r, 4));
      if (i % 6 === 5) {
        if (onProgress) onProgress((i + 1) / frames);
        await new Promise(r => setTimeout(r, 0));
      }
    }
    if (signal && signal.aborted) throw new DOMException("Cancelled", "AbortError");
    await venc.flush();
    if (aenc && !audioFailure) {
      try { await aenc.flush(); } catch (e) { audioFailure = audioFailure || e; }
    }
  } finally {
    close(venc);
    close(aenc);
  }
  if (failure) throw failure;
  if (!vDescription) throw new Error("The video encoder gave no stream description.");
  const sound = Boolean(aenc && !audioFailure && a.length);
  const opus = aConfig && aConfig.codec === "opus";
  let delay;
  if (sound && !opus) {
    const measured = await measureAudioDelay(aConfig);
    delay = measured === null ? AAC_PRIMING : measured;
  }
  const writer = new Mp4Writer({width, height, fps, video: {codec: vConfig.codec, description: vDescription},
    audio: sound ? {codec: opus ? "opus" : "mp4a.40.2",
                    description: opus ? aDescription : audioSpecificConfig(aDescription) || new Uint8Array([0x11, 0x90]),
                    rate: RATE, channels: 2, bitrate: aConfig.bitrate,
                    delay, length: audio.left.length} : null});
  v.forEach(s => writer.addVideo(s.data, s.frame, s.key));
  const frameSize = opus ? 960 : 1024;
  a.forEach(s => writer.addAudio(s.data, s.duration ? Math.round(s.duration * RATE / 1e6) : frameSize));
  if (onProgress) onProgress(1);
  return {parts: writer.finish(), sound,
          soundError: audioFailure ? String(audioFailure.message || audioFailure.name || "audio encoder error") : null};
}

const api = {RATE, pyRound, synthesize, excerpt, Mp4Writer, crc32, zip, canExport, encodeMp4,
             pickVideoConfig, pickAudioConfig, measureAudioDelay, audioSpecificConfig, AAC_PRIMING};
root.ReplayMedia = api;
if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
