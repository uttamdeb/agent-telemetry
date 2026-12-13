/* Replay 2026: chapter timing, wording, drawing every scene for rich, sparse and
   long-name profiles, and the MP4/ZIP containers the browser writes. No runtime deps. */
const assert = require('assert'), path = require('path');
const Sc = require(path.join(__dirname, '..', 'static', 'replay-scenes.js'));
const Md = require(path.join(__dirname, '..', 'static', 'replay-media.js'));

/* ------------------------------------------------------------ a recording 2D context */
function fakeCanvas(w, h) {
  const texts = [];
  let font = '10px sans-serif';
  const size = () => Number((/(\d+(?:\.\d+)?)px/.exec(font) || [0, 10])[1]);
  const target = {
    width: w, height: h, texts,
    measureText: t => ({width: String(t).length * size() * 0.55, actualBoundingBoxAscent: size() * 0.72,
                        actualBoundingBoxDescent: size() * 0.2, fontBoundingBoxAscent: size() * 0.8,
                        fontBoundingBoxDescent: size() * 0.25, actualBoundingBoxLeft: 0, actualBoundingBoxRight: 0}),
    createImageData: (a, b) => ({width: a, height: b, data: new Uint8ClampedArray(a * b * 4)}),
    getImageData: (x, y, a, b) => ({width: a, height: b, data: new Uint8ClampedArray(a * b * 4)}),
    createLinearGradient: () => ({addColorStop() {}}),
    createRadialGradient: () => ({addColorStop() {}}),
    createPattern: () => ({}),
    fillText: (t, x, y) => { texts.push(String(t)); assert(Number.isFinite(x) && Number.isFinite(y), `text "${t}" at ${x},${y}`); },
    strokeText: t => texts.push(String(t)),
  };
  const ctx = new Proxy(target, {
    get(o, k) {
      if (k === 'canvas') return canvas;
      if (k === 'font') return font;
      if (k in o) return o[k];
      return typeof k === 'string' && /^[a-z]/.test(k) && !['fillStyle', 'strokeStyle', 'globalAlpha', 'lineWidth',
        'textAlign', 'textBaseline', 'fontStretch', 'letterSpacing', 'lineCap', 'lineJoin', 'filter', '__scale',
        'shadowColor', 'shadowBlur', 'shadowOffsetX', 'shadowOffsetY', 'globalCompositeOperation',
        'imageSmoothingEnabled', 'imageSmoothingQuality'].includes(k) ? () => {} : o[k];
    },
    set(o, k, v) { if (k === 'font') font = v; else o[k] = v; return true; },
  });
  const canvas = {width: w, height: h, getContext: () => ctx};
  return canvas;
}
Sc.setCanvasFactory(fakeCanvas);

/* ------------------------------------------------------------ profiles */
const days = (from, n) => Array.from({length: n}, (_, i) => {
  const d = new Date(Date.UTC(2026, 0, 1) + (from + i) * 864e5);
  return d.toISOString().slice(0, 10);
});
function rich() {
  const dates = days(76, 205);
  return {
    year: 2026, empty: false, through: '2026-12-09', dates, devices: 2, device_names: ['Studio Mac', 'Desk PC'],
    tools: [{id: 'codex', label: 'Codex', days: 169}, {id: 'claude', label: 'Claude Code', days: 149}],
    streak: {days: 41, first: '2026-10-24', last: '2026-12-03'}, prompts: 9511, tokens: 41644202494,
    cache_reads: 39768533483, active_seconds: 3173444,
    token_coverage: {complete: false, missing_tools: ['Cursor'], missing_days: 4, estimated_tools: ['Copilot'], days_with_tokens: 204},
    projects: {pa: {label: 'tenten-ai-service', detail: ''}, pb: {label: 'agent-telemetry', detail: 'Studio Mac'}},
    project: {id: 'pa', days: 109, dates: dates.slice(40, 149)},
    week: {first: '2026-10-26', last: '2026-11-01', prompts: 1200, project: 'pb', project_prompts: 503,
           days: days(298, 7).map((date, i) => ({date, prompts: [130, 116, 5, 289, 139, 289, 232][i], featured: [60, 50, 0, 160, 110, 100, 23][i]}))},
    rhythm: {count: 31, weekday: 'Monday', band: 'afternoons'},
    courtesy: {prompts: 6268, please: 255, thank_you: 30, scope: 'this Mac'},
    open_source: {repositories: [{slug: 'me/agent-telemetry', label: 'agent-telemetry', license: 'MIT', active_days: 71, projects: ['pb']}],
                  dates: dates.slice(-71), devices: 2},
    chapters: ['welcome', 'days', 'project', 'week', 'open_source', 'streak', 'tokens', 'active_time', 'courtesy', 'bento'],
  };
}
function sparse() {
  return {year: 2026, empty: false, through: '2026-12-09', dates: ['2026-12-02'], devices: 1, device_names: ['Laptop'],
    tools: [{id: 'cursor', label: 'Cursor', days: 1}], streak: {days: 1, first: '2026-12-02', last: '2026-12-02'},
    prompts: 2, tokens: 0, cache_reads: 0, active_seconds: 0,
    token_coverage: {complete: false, missing_tools: ['Cursor'], missing_days: 1, estimated_tools: [], days_with_tokens: 0},
    projects: {}, project: null, week: null, rhythm: null, courtesy: null, open_source: null,
    chapters: ['welcome', 'days', 'tool', 'bento']};
}
const LONG = 'প্রকল্প-সার্ভার 日本語のプロジェクト api-gateway-for-the-entire-платформа';
function longNames() {
  const p = rich();
  p.projects = {pa: {label: LONG, detail: 'Studio Mac'}, pb: {label: 'مشروع-البيانات data-pipeline-v2', detail: 'Desk PC'}};
  p.week.days.forEach((d, i) => { d.prompts = [4, 8, 6, 3, 4, 5, 6][i]; d.featured = Math.min(d.prompts, 3); });
  p.week.prompts = 36; p.week.project_prompts = 20;
  return p;
}

/* The favorite model, after the tokens chapter. */
function withBuddy(name = 'Claude Opus 5.5', maker = 'Anthropic') {
  const p = rich();
  p.model = {name, maker, tokens: 14727958984, share: 0.3277, days: 62, dates: p.dates.slice(-62), count: 27,
             others: [{name: 'Claude Sonnet 5.5', tokens: 7841917423, share: 0.1745}, {name: 'GPT-6 Luna', tokens: 2640132698, share: 0.0587}]};
  p.chapters = ['welcome', 'days', 'project', 'week', 'open_source', 'streak', 'tokens', 'model', 'active_time', 'courtesy', 'bento'];
  return p;
}

/* ------------------------------------------------------------ timing */
{
  const tl = Sc.timeline(rich());
  assert.strictEqual(tl.seconds, 60, 'the reference cut is a minute');
  assert.deepStrictEqual(tl.chapters.map(c => c.start), [0, 5, 11, 17, 26, 32, 38, 44, 50, 54]);
  // Token ticks land on the counter's beats inside the tokens chapter (38 s in).
  assert.deepStrictEqual(tl.cues.map(x => +x.toFixed(4)), [38.5, 39, 39.5, 39.7667, 40, 40.1333, 40.2667, 40.4, 40.5, 41.5]);
  assert.deepStrictEqual(Sc.timeline(sparse()).chapters.map(c => c.key), ['welcome', 'days', 'tool', 'bento']);
  assert.strictEqual(Sc.timeline(sparse()).cues.length, 0);
  assert.strictEqual(Sc.timeline({chapters: []}).seconds, 0);
  const buddy = Sc.timeline(withBuddy());
  assert.strictEqual(buddy.seconds, 65, 'the favorite model adds five seconds');
  const model = buddy.chapters.find(c => c.key === 'model');
  assert.deepStrictEqual([model.start, model.title, model.slug], [44, 'Your favorite buddy', 'favorite-model']);
  assert.deepStrictEqual(buddy.cues, tl.cues, 'it comes after the token counter, whose ticks stay put');
  // A page from before this chapter skips a key it doesn't know, so an older page still plays.
  assert(Sc.timeline(Object.assign(rich(), {chapters: ['welcome', 'not-yet', 'bento']})).chapters.every(c => c.key !== 'not-yet'));
}

/* ------------------------------------------------------------ the favorite model */
{
  assert.strictEqual(Sc.shareText(0.3277), '33%');
  assert.strictEqual(Sc.shareText(0.996), '99%', 'never 100% while another model had some');
  assert.strictEqual(Sc.shareText(1), '100%');
  assert.strictEqual(Sc.shareText(0.004), 'under 1%', 'never 0% for a model that answered');
  assert.strictEqual(Sc.buddyNote(withBuddy().model), 'Then Claude Sonnet 5.5 (17%) and GPT-6 Luna (6%).');
  const only = Object.assign(withBuddy().model, {share: 1, count: 1, others: []});
  assert.strictEqual(Sc.buddyNote(only), 'The only model you worked with all year.');
  // One named model, but a device that names none (an older copy) had tokens too: unsaid.
  const partly = Object.assign(withBuddy().model, {share: 0.25, count: 1, others: []});
  assert.strictEqual(Sc.buddyNote(partly), '');
  assert(/with 25% of your tokens: [^.]*days\.$/.test(Sc.narration('model', Object.assign(withBuddy(), {model: partly}))));
  assert.strictEqual(Sc.shareText(100000 / 100001), '99%', 'a share arrives unrounded');
  assert.strictEqual(Sc.shareText(1 / 100001), 'under 1%');
  const one = Object.assign(withBuddy().model, {others: [withBuddy().model.others[0]], count: 2});
  assert.strictEqual(Sc.buddyNote(one), 'Then Claude Sonnet 5.5 (17%).');
  assert.strictEqual(Sc.narration('model', withBuddy()),
    'Your most used model was Claude Opus 5.5 by Anthropic, with 33% of your tokens: 14,727,958,984 tokens on 62 active days. Then Claude Sonnet 5.5 (17%) and GPT-6 Luna (6%).');
  const unknownMaker = withBuddy('GLM 5.3', '');
  assert(/^Your most used model was GLM 5\.3, with/.test(Sc.narration('model', unknownMaker)), 'no maker, none said');
  const solo = withBuddy(); Object.assign(solo.model, {share: 1, count: 1, others: [], days: 1});
  assert(/with all of your tokens: .* on 1 active day\. It was the only model you worked with\.$/.test(Sc.narration('model', solo)));
  for (const p of [withBuddy(), unknownMaker, solo]) {
    const canvas = fakeCanvas(Sc.W, Sc.H), ctx = canvas.getContext('2d');
    ctx.__scale = 1;
    Sc.draw(ctx, 'model', 4.99, p, {});
    const said = ctx.texts.join(' | ');
    assert(said.includes('Your favorite buddy.') && said.includes('MOST USED MODEL'), said);
    assert(said.includes(p.model.name.split(' ')[0]), 'the model is named');
    assert.strictEqual(said.includes('Made by'), Boolean(p.model.maker), 'its maker only when known');
    assert(said.includes(p.model.share >= 1 ? 'All of your tokens' : '33% of your tokens'), said);
    assert(said.includes(p.model.days === 1 ? '1 active day' : '62 active days'), said);
  }
}

/* ------------------------------------------------------------ wording */
{
  assert.strictEqual(Sc.compact(41644202494), '41.6B');
  assert.strictEqual(Sc.compact(999), '999');
  assert.deepStrictEqual(Sc.tokenComparison(41644202494), ['About 312,000 novels', 'English text · 100,000 words per novel']);
  assert.strictEqual(Sc.shortName('agent-telemetry', 20), 'agent-telemetry');
  assert.strictEqual(Sc.shortName('日本語のプロジェクト名前です', 20), '日本語のプロジェク…');
  assert(!/�/.test(Sc.shortName('👩🏽‍💻👩🏽‍💻👩🏽‍💻👩🏽‍💻👩🏽‍💻', 3)), 'never splits a grapheme');
  assert.strictEqual(Sc.graphScale({days: [{prompts: 8}]}), 10);
  assert.strictEqual(Sc.graphScale({days: [{prompts: 289}]}), 300);
  const beats = Sc.countBeats(41644202494);
  assert.strictEqual(String(beats[beats.length - 1][1]).replace(/,/g, ''), '41644202494', 'the counter ends on the exact total');
  for (const p of [rich(), sparse(), longNames()]) {
    for (const c of Sc.timeline(p).chapters) {
      const said = Sc.narration(c.key, p, {name: 'Uttam'});
      assert(said && !/undefined|NaN|null|\[object/.test(said), `${c.key}: ${said}`);
    }
  }
  // A floor only when what is there was measured; estimated rows make it an estimate.
  const cover = (missing, estimated) => Object.assign(rich(), {token_coverage: {complete: !missing.length && !estimated.length,
    missing_tools: missing, missing_days: missing.length, estimated_tools: estimated, days_with_tokens: 200}});
  const floorOnly = cover(['Cursor'], []), estOnly = cover([], ['Copilot']), both = cover(['Cursor'], ['Copilot']), full = cover([], []);
  assert.strictEqual(Sc.tokenLabel(floorOnly), 'tokens, at least');
  assert.strictEqual(Sc.tokenLabel(estOnly), 'tokens, estimated');
  assert.strictEqual(Sc.tokenLabel(both), 'tokens', 'never "partial estimate": the ink note names the tools');
  assert.strictEqual(Sc.tokenLabel(full), 'tokens');
  assert(/so this is a floor/.test(Sc.coverageNote(floorOnly)));
  assert(/estimated from text length/.test(Sc.coverageNote(estOnly)) && !/floor/.test(Sc.coverageNote(estOnly)));
  assert(/didn't record every token, and Copilot tokens are estimated/.test(Sc.coverageNote(both)) && !/floor/.test(Sc.coverageNote(both)));
  assert.strictEqual(Sc.coverageNote(full), '');
  assert(/^At least/.test(Sc.tokenDetail(floorOnly)) && /^Estimated/.test(Sc.tokenDetail(estOnly)));
  assert.strictEqual(Sc.tokenDetail(both), 'Includes cache reads', 'both: only the cache-read note');
  assert.strictEqual(Sc.tokenDetail(Object.assign(both, {cache_reads: 0})), '');
  both.cache_reads = rich().cache_reads;
  assert(/climbs to at least /.test(Sc.narration('tokens', floorOnly)) && /climbs to an estimated /.test(Sc.narration('tokens', estOnly))
         && !/at least|estimate/.test(Sc.narration('tokens', both).split('.')[0]) && !/at least|estimate/.test(Sc.narration('tokens', full).split('.')[0]));
  assert(/didn't record every token, and Copilot tokens are estimated/.test(Sc.narration('tokens', both)), 'the narration still names the tools');
  for (const q of [floorOnly, estOnly, both, full]) {
    assert(!/partial estimate/i.test([Sc.tokenLabel(q), Sc.tokenDetail(q), Sc.narration('tokens', q)].join(' ')));
  }
  for (const [q, word] of [[floorOnly, 'At least'], [estOnly, 'Estimated'], [both, '']]) {
    const card = fakeCanvas(1080, 1920);
    Sc.drawCard(card.getContext('2d'), q, 'portrait');
    if (word) assert(card.getContext('2d').texts.join(' ').includes(word), `the card says "${word}"`);
    const film = fakeCanvas(Sc.W, Sc.H), fctx = film.getContext('2d');
    fctx.__scale = 1;
    Sc.draw(fctx, 'tokens', 6, q, {});
    assert(fctx.texts.includes(Sc.tokenLabel(q)), `the token chapter says "${Sc.tokenLabel(q)}"`);
  }
  assert(Sc.narration('project', rich(), {}).includes('tenten-ai-service'), 'actual project names');
}
// The film covers the year up to the day it's watched, even after a quiet stretch,
// and reaches a paired device's later date.
{
  const quiet = Object.assign(sparse(), {dates: ['2026-12-02'], through: '2026-12-09'});
  assert.strictEqual(Sc.coverage(quiet), 'Dec 2 – Dec 9, 2026');
  const ahead = Object.assign(sparse(), {dates: ['2026-12-02', '2026-12-10'], through: '2026-12-10'});
  assert.strictEqual(Sc.coverage(ahead), 'Dec 2 – Dec 10, 2026');
  const unknown = Object.assign(sparse(), {through: undefined});
  assert.strictEqual(Sc.coverage(unknown), 'Dec 2 – Dec 2, 2026');
  assert(/Dec 2 – Dec 9, 2026/.test(Sc.narration('welcome', quiet, {name: 'Uttam'})));
}

// The open-source check says so when it couldn't finish; "ok" says nothing.
{
  const fs = require('fs');
  assert.strictEqual(Sc.openSourceNote('rate_limited'),
    'Couldn’t ask GitHub which projects are open source (too many requests from this network). Replay will try again in an hour.');
  assert.strictEqual(Sc.openSourceNote('unreachable'),
    'Couldn’t reach GitHub to check which projects are open source. Replay will try again in a few minutes.');
  assert.strictEqual(Sc.openSourceNote('checking'),
    'Still checking GitHub for open-source projects. Open Replay again in a moment.');
  for (const quiet of ['ok', '', undefined, null, 'constructor', '__proto__', 'toString', 7, {}]) {
    assert.strictEqual(Sc.openSourceNote(quiet), '', `no note for ${String(quiet)}`);
  }
  // The page shows it in the info panel next to "Up to date as of", through textContent only.
  const root = path.join(__dirname, '..');
  const page = fs.readFileSync(path.join(root, 'static', 'replay.js'), 'utf8');
  const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  assert(/\$\("replayOpenSource"\)\.textContent = Sc\.openSourceNote\(/.test(page), 'set through textContent');
  assert(!/replayOpenSource"\)\.innerHTML/.test(page), 'never innerHTML');
  assert(/<span class="rp-os-note" id="replayOpenSource"><\/span>/.test(html), 'the panel has the line');
  assert(html.indexOf('id="replayFresh"') < html.indexOf('id="replayOpenSource"') &&
         html.indexOf('id="replayOpenSource"') < html.indexOf('</p>', html.indexOf('id="replayFresh"')), 'inside the coverage paragraph');
}

// Every device is named, and one whose usage stops short says so.
{
  const now = 1796816125, when = s => `T${s}`;
  const mac = {name: 'Studio Mac', local: true, included: true, synced: null, unreachable: false};
  const pc = {name: 'Desk PC', local: false, included: true, synced: now - 60, unreachable: false};
  const p = devices => Object.assign(sparse(), {device_list: devices});
  assert.deepStrictEqual(Sc.devicesNote(p([mac]), when, now), {line: '', warn: ''}, 'one device: nothing to say');
  assert.deepStrictEqual(Sc.devicesNote(p([mac, pc]), when, now), {line: 'From Studio Mac and Desk PC', warn: ''});
  const away = Object.assign({}, pc, {synced: now - 3 * 86400, unreachable: true, last_day: '2026-12-06'});
  assert.strictEqual(Sc.devicesNote(p([mac, away]), when, now).warn,
    `Desk PC didn’t answer just now; its usage is in through Dec 6, from its last copy (T${now - 3 * 86400}).`);
  const old = Object.assign({}, pc, {synced: now - 3600});
  assert(/Desk PC didn’t answer just now/.test(Sc.devicesNote(p([mac, old]), when, now).warn), 'a copy older than 15 minutes is called out');
  const never = {name: 'Travel laptop', local: false, included: false, synced: null, unreachable: true};
  const both = Sc.devicesNote(p([mac, pc, never]), when, now);
  assert.strictEqual(both.line, 'From Studio Mac and Desk PC');
  assert.strictEqual(both.warn, 'Travel laptop hasn’t shared its usage yet, so it isn’t in this Replay.');
  assert.deepStrictEqual(Sc.devicesNote(sparse(), when, now), {line: '', warn: ''}, 'an older server sends no list');
  // A device reached through the account says why it isn't in.
  const off = {name: 'Work Mac', local: false, included: false, synced: null, unreachable: false, status: 'off'};
  assert.strictEqual(Sc.devicesNote(p([mac, off]), when, now).warn,
    'Work Mac doesn’t share its usage with your other devices, so it isn’t in this Replay.');
  const outdated = Object.assign({}, never, {status: 'update'});
  assert.strictEqual(Sc.devicesNote(p([mac, outdated]), when, now).warn,
    'Travel laptop didn’t answer, so it isn’t in this Replay. It may need the latest AgentTelemetry.');
  const copied = Object.assign({}, away, {status: 'update'});
  assert(/Desk PC didn’t answer just now; its usage is in through Dec 6/.test(Sc.devicesNote(p([mac, copied]), when, now).warn),
    'with a last copy, the copy is what it says');
  // The rhythm says where it was counted.
  const across = Object.assign(rich(), {rhythm: {count: 31, weekday: 'Monday', band: 'afternoons', where: 'across your 2 devices'}});
  assert(/31 monday afternoons across your 2 devices\./.test(Sc.narration('days', across)));
  assert(/31 monday afternoons on this device\./.test(Sc.narration('days', rich())), 'an older profile still reads');
}

/* ------------------------------------------------------------ every scene, slide and card draws */
const LONG_MODEL = 'Claude Opus 5.5 with a very long experimental deployment name for the 1M context window';
for (const [label, p] of [['rich', rich()], ['sparse', sparse()], ['long', longNames()], ['buddy', withBuddy()],
                          ['long-buddy', withBuddy(LONG_MODEL, '')]]) {
  const tl = Sc.timeline(p);
  for (const c of tl.chapters) {
    for (const t of [0, 0.4, c.seconds / 2, c.seconds - 0.01]) {
      for (const sharing of [false, true]) {
        const canvas = fakeCanvas(Sc.W, Sc.H), ctx = canvas.getContext('2d');
        ctx.__scale = 1;
        Sc.draw(ctx, c.key, t, p, {name: label === 'long' ? 'Anwesha Chattopadhyay-বন্দ্যো' : 'Uttam', capturedAt: p.through, sharing});
        const texts = canvas.getContext('2d').texts;
        if (t === c.seconds - 0.01) assert(texts.length > 2, `${label}/${c.key} draws its words`);
        for (const text of texts) assert(!/undefined|NaN|\[object/.test(text), `${label}/${c.key}@${t}: "${text}"`);
      }
    }
    const slide = fakeCanvas(Sc.W, Sc.H);
    Sc.drawSlide(slide.getContext('2d'), c.key, p, {name: 'Uttam'}, fakeCanvas(Sc.W, Sc.H));
  }
  for (const layout of Object.keys(Sc.LAYOUTS)) {
    const [w, h] = Sc.LAYOUTS[layout].size, card = fakeCanvas(w, h);
    Sc.drawCard(card.getContext('2d'), p, layout);
    const texts = card.getContext('2d').texts.join(' ');
    assert(!/undefined|NaN/.test(texts), `${label} ${layout} card`);
    const basis = Sc.tokenBasis(p);
    if (p.tokens && basis.floor !== basis.estimated)
      assert(/At least|Estimated/.test(texts), 'cards say how sure the token total is');
    assert(!/partial estimate/i.test(texts), 'cards never say "partial estimate"');
  }
}
{
  // The week chapter names a long project in short form, never at an unreadable size.
  const p = longNames(), canvas = fakeCanvas(Sc.W, Sc.H), ctx = canvas.getContext('2d');
  ctx.__scale = 1;
  Sc.draw(ctx, 'week', 8.6, p, {});
  assert(ctx.texts.some(t => t.includes('…')), 'long names are shortened');
  assert(!ctx.texts.some(t => t.includes(LONG.replace('প্রকল্প-সার্ভার 日本語のプロジェクト ', '').slice(0, 30))), 'not the full long name');
}

/* ------------------------------------------------------------ score */
{
  const s = Md.synthesize(6, [1, 2]);
  assert.strictEqual(s.left.length, 6 * Md.RATE);
  let peak = 0;
  for (const ch of [s.left, s.right]) for (const v of ch) peak = Math.max(peak, Math.abs(v));
  assert(peak > 0.2 && peak < 1, `peak ${peak}`);
  const again = Md.synthesize(6, [1, 2]);
  assert.strictEqual(Buffer.compare(Buffer.from(s.left.buffer), Buffer.from(again.left.buffer)), 0, 'the score is deterministic');
  const clip = Md.excerpt(s, 2, 3);
  assert.strictEqual(clip.left.length, 3 * Md.RATE);
  assert(clip.left[0] === 0, 'clips fade in from silence');
}

/* ------------------------------------------------------------ MP4 */
function boxes(buf, start = 0, end = buf.length, out = [], depth = 0, parent = '') {
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  for (let off = start; off + 8 <= end;) {
    const size = dv.getUint32(off), type = String.fromCharCode(...buf.subarray(off + 4, off + 8));
    assert(size >= 8 && off + size <= end, `box ${type} size ${size}`);
    out.push({type, off, size, depth, parent, body: buf.subarray(off + 8, off + size)});
    if (['moov', 'trak', 'mdia', 'minf', 'stbl', 'edts', 'dinf'].includes(type)) boxes(buf, off + 8, off + size, out, depth + 1, parent + '/' + type);
    off += size;
  }
  return out;
}
{
  const avcC = Uint8Array.from([1, 0x64, 0, 0x33, 0xff, 0xe1, 0, 4, 0x67, 0x64, 0, 0x33, 1, 0, 2, 0x68, 0xee]);
  const w = new Md.Mp4Writer({width: 1080, height: 1920, fps: 60, video: {codec: 'avc1.640033', description: avcC},
    audio: {codec: 'mp4a.40.2', description: Uint8Array.of(0x11, 0x90), rate: 48000, channels: 2, bitrate: 192000,
            delay: 2112, length: 48000}});
  // Decode order I P B B: frames 0, 3, 1, 2 (reordered, so ctts + a video edit list).
  [[0, true], [3, false], [1, false], [2, false]].forEach(([frame, key], i) => w.addVideo(Uint8Array.of(0xA0 + i, 1, 2), frame, key));
  for (let i = 0; i < 50; i++) w.addAudio(Uint8Array.of(0xB0, i), 1024);
  const parts = w.finish(), file = new Uint8Array(parts.reduce((n, x) => n + x.length, 0));
  let at = 0; for (const x of parts) { file.set(x, at); at += x.length; }
  const all = boxes(file), top = all.filter(b => b.depth === 0).map(b => b.type);
  assert.deepStrictEqual(top, ['ftyp', 'moov', 'mdat'], 'fast start: moov before the media');
  const traks = all.filter(b => b.type === 'trak');
  assert.strictEqual(traks.length, 2);
  const within = (trak, type) => all.filter(b => b.type === type && b.off > trak.off && b.off < trak.off + trak.size);
  const u32 = (b, o) => new DataView(b.body.buffer, b.body.byteOffset).getUint32(o);
  const [video, audio] = traks;
  assert.strictEqual(within(video, 'ctts').length, 1, 'B-frames get composition offsets');
  assert.strictEqual(within(video, 'elst').length, 1);
  const elst = within(audio, 'elst')[0];
  assert(elst, 'audio has an edit list');
  assert.strictEqual(u32(elst, 8), 1000, 'audio shows exactly the score length (1 s)');
  assert.strictEqual(u32(elst, 12), 2112, 'audio skips the encoder priming');
  assert.strictEqual(within(audio, 'sgpd').length, 1, 'AAC roll group (AVFoundation trims by the edit list once)');
  assert.strictEqual(within(audio, 'sbgp').length, 1);
  // Every chunk offset points at that sample's bytes inside mdat.
  for (const [trak, first] of [[video, 0xA0], [audio, 0xB0]]) {
    const stco = within(trak, 'stco')[0], n = u32(stco, 4);
    const offsets = Array.from({length: n}, (_, i) => u32(stco, 8 + 4 * i));
    assert(offsets.every(o => file[o] === first || (first === 0xA0 && file[o] >= 0xA0 && file[o] <= 0xA3)), 'stco offsets hit samples');
  }
  const mdat = all.find(b => b.type === 'mdat');
  assert.strictEqual(mdat.off + mdat.size, file.length);
}
{
  // Safari's AudioEncoder description is Apple's ES-descriptor cookie; Chrome's is the bare config.
  const cookie = Uint8Array.from(Buffer.from('038080802200000004808080144014001800000000000000000005808080021190068080800102', 'hex'));
  assert.deepStrictEqual(Array.from(Md.audioSpecificConfig(cookie)), [0x11, 0x90]);
  assert.deepStrictEqual(Array.from(Md.audioSpecificConfig(Uint8Array.of(0x11, 0x90))), [0x11, 0x90]);
}

/* ------------------------------------------------------------ ZIP */
{
  assert.strictEqual(Md.crc32(new TextEncoder().encode('hello')), 0x3610a686);
  const data = new TextEncoder().encode('png bytes');
  const parts = Md.zip([{name: '01-roll-the-tape.png', data}, {name: 'summary-portrait.png', data}], new Date(2026, 11, 9, 12, 0, 0));
  const file = Buffer.concat(parts.map(x => Buffer.from(x)));
  assert.strictEqual(file.readUInt32LE(0), 0x04034b50);
  const end = file.length - 22;
  assert.strictEqual(file.readUInt32LE(end), 0x06054b50);
  assert.strictEqual(file.readUInt16LE(end + 10), 2, 'two entries');
  const dir = file.readUInt32LE(end + 16);
  assert.strictEqual(file.readUInt32LE(dir), 0x02014b50);
  assert.strictEqual(file.readUInt32LE(dir + 16), Md.crc32(data), 'central directory carries the CRC');
}

/* ------------------------------------------------------------ encodeMp4 with stubbed WebCodecs */
// Node has no WebCodecs: these stand-ins record what the exporter asks of the browser.
function webcodecs({audio = 'ok'} = {}) {
  const log = {video: {configure: 0, close: 0}, audio: {configure: 0, close: 0, encode: 0}};
  class Encoder {
    constructor(kind, init) { this.kind = kind; this.init = init; this.state = 'unconfigured'; this.encodeQueueSize = 0; this.n = 0; }
    configure() { log[this.kind].configure++; this.state = 'configured'; }
    async flush() {}
    close() { log[this.kind].close++; this.state = 'closed'; }
  }
  global.VideoEncoder = class extends Encoder {
    constructor(init) { super('video', init); }
    static async isConfigSupported(config) { return {supported: true, config}; }
    encode(frame) {
      const bytes = Uint8Array.of(0x65, 0x88, this.n++);
      this.init.output({byteLength: bytes.length, copyTo: d => d.set(bytes), timestamp: frame.timestamp, type: 'key'},
                       {decoderConfig: {description: Uint8Array.of(1, 0x64, 0, 0x33, 0xff, 0xe1, 0, 0)}});
    }
  };
  global.VideoFrame = class { constructor(c, o) { this.timestamp = o.timestamp; } close() {} };
  global.AudioData = class { constructor(o) { this.o = o; } close() {} };
  global.AudioEncoder = class extends Encoder {
    constructor(init) { super('audio', init); }
    static async isConfigSupported() { return {supported: audio !== 'unsupported'}; }
    encode(data) {
      log.audio.encode++;
      if (audio === 'throws') throw new Error('stub audio failure');
      const bytes = Uint8Array.of(0x21, 0x10);
      this.init.output({byteLength: 2, copyTo: d => d.set(bytes), duration: Math.round(data.o.numberOfFrames * 1e6 / 48000),
                        timestamp: data.o.timestamp}, {decoderConfig: {description: Uint8Array.of(0x11, 0x90)}});
    }
  };
  return log;
}
const hasBox = (parts, type) => Buffer.concat(parts.map(x => Buffer.from(x))).includes(Buffer.from(type));
const soundtrack = {left: new Float32Array(800), right: new Float32Array(800), rate: 48000};
const encodeOnce = extra => Md.encodeMp4(Object.assign({canvas: {width: 1080, height: 1920}, frames: 2, fps: 60,
                                                        draw: () => {}, audio: soundtrack}, extra));
(async () => {
  {
    // HAL's repro 1: no AAC or Opus encoder. The video is still made, and says it has no sound.
    const log = webcodecs({audio: 'unsupported'});
    assert.strictEqual(await Md.pickAudioConfig(), null);
    const out = await encodeOnce({});
    assert.strictEqual(out.sound, false);
    assert.strictEqual(out.soundError, null);
    assert(hasBox(out.parts, 'vide') && !hasBox(out.parts, 'soun'), 'video only');
    assert.deepStrictEqual([log.video.close, log.audio.configure], [1, 0]);
  }
  {
    // HAL's repro 2: cancelled before the first frame. Both encoders are closed.
    const log = webcodecs();
    await assert.rejects(encodeOnce({signal: AbortSignal.abort()}), e => e.name === 'AbortError');
    assert.deepStrictEqual([log.video.configure, log.video.close, log.audio.configure, log.audio.close], [1, 1, 1, 1]);
  }
  {
    // A frame that fails to draw still releases both encoders.
    const log = webcodecs();
    await assert.rejects(encodeOnce({draw: () => { throw new Error('draw failed'); }}), /draw failed/);
    assert.deepStrictEqual([log.video.close, log.audio.close], [1, 1]);
  }
  {
    // The audio encoder fails: the video is kept, without sound, and says why.
    const log = webcodecs({audio: 'throws'});
    const out = await encodeOnce({});
    assert.strictEqual(out.sound, false);
    assert(/stub audio failure/.test(out.soundError));
    assert(!hasBox(out.parts, 'soun'));
    assert.deepStrictEqual([log.video.close, log.audio.close], [1, 1]);
  }
  {
    // The normal path carries the soundtrack and closes both, once.
    const log = webcodecs();
    const out = await encodeOnce({});
    assert.strictEqual(out.sound, true);
    assert(hasBox(out.parts, 'soun') && hasBox(out.parts, 'mp4a'));
    assert.deepStrictEqual([log.video.close, log.audio.close], [1, 1]);
  }
  for (const k of ['VideoEncoder', 'VideoFrame', 'AudioData', 'AudioEncoder']) delete global[k];
  console.log('replay frontend: ok');
})().catch(e => { console.error(e); process.exit(1); });
