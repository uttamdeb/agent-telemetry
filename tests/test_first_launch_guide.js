'use strict';
// The first-launch guide for the unsigned macOS and Windows builds: README section, landing-page disclosures and the
// SVG pictures behind them stay in step, with real dialog wording and no remote assets.
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const root = path.resolve(__dirname, '..');
const read = (...p) => fs.readFileSync(path.join(root, ...p), 'utf8');
const SCENES = ['mac-not-opened', 'mac-open-anyway', 'mac-confirm', 'mac-password', 'win-protected', 'win-run-anyway'];

const readme = read('README.md');
const section = readme.slice(readme.indexOf('### First launch on macOS and Windows'), readme.indexOf('## Preview'));
assert.ok(section.includes('<details>'), 'the README guide is collapsible');
assert.match(readme, /\(#first-launch-on-macos-and-windows\)/, 'the unsigned sentence links to the guide');
for (const phrase of ['Not Opened', '**Done**', 'Move to Trash', 'Privacy & Security', 'Open Anyway', 'Touch ID',
  'Windows protected your PC', '**More info**', 'Publisher: Unknown publisher', '**Run anyway**']) {
  assert.ok(section.includes(phrase), `README guide mentions ${phrase}`);
}
assert.doesNotMatch(section, /right-click/i, 'the guide does not teach a bypass Apple removed');

function checkSvg(file, source) {
  assert.match(source, /^<svg [^>]*role="img"[^>]*aria-label="[^"]{20,}"/, `${file} is labelled`);
  assert.match(source, /<title>[^<]{20,}<\/title>/, `${file} has a title`);
  assert.doesNotMatch(source, /<script|<image|<foreignObject|href=|url\(|https?:\/\/(?!www\.w3\.org)/, `${file} is self-contained`);
  assert.ok(source.length < 6000, `${file} stays small`);
}
for (const scene of SCENES) {
  for (const theme of ['light', 'dark']) {
    const file = `docs/assets/first-launch/${scene}-${theme}.svg`;
    const source = read(file);
    checkSvg(file, source);
    assert.ok(section.includes(`docs/assets/first-launch/${scene}-${theme}.svg`), `README shows ${scene} (${theme})`);
  }
  // The landing page is dark only: its pictures are the dark ones, byte for byte.
  const site = read('website/assets/first-launch', `${scene}.svg`);
  checkSvg(`website/assets/first-launch/${scene}.svg`, site);
  assert.strictEqual(site, read('docs/assets/first-launch', `${scene}-dark.svg`), `${scene} on the site matches the dark README picture`);
}
assert.strictEqual(fs.readdirSync(path.join(root, 'docs/assets/first-launch')).length, SCENES.length * 2, 'no stray files');
assert.strictEqual(fs.readdirSync(path.join(root, 'website/assets/first-launch')).length, SCENES.length, 'no stray files');
assert.match(read('docs/assets/first-launch/mac-not-opened-light.svg'), />“AgentTelemetry” Not Opened</);
assert.match(read('docs/assets/first-launch/mac-open-anyway-light.svg'), /was blocked to protect/);
assert.match(read('docs/assets/first-launch/win-protected-light.svg'), /Microsoft Defender SmartScreen prevented an unrecognized app from starting\./);
assert.match(read('docs/assets/first-launch/win-run-anyway-light.svg'), />Unknown publisher</);

const html = read('website/index.html');
for (const id of ['first-launch-macos', 'first-launch-windows']) {
  const start = html.indexOf(`<details class="command-alternative first-launch" id="${id}">`);
  assert.ok(start > 0, `${id} disclosure exists in the download section`);
  const block = html.slice(start, html.indexOf('</details>', start));
  const images = [...block.matchAll(/<img src="(assets\/first-launch\/[a-z-]+\.svg)" width="560" height="300" loading="lazy" alt="([^"]{30,})"/g)];
  assert.strictEqual(images.length, id.endsWith('macos') ? 4 : 2, `${id} shows every step`);
  assert.strictEqual([...block.matchAll(/<li>/g)].length, images.length, 'each picture has its own written step');
  for (const [, src] of images) assert.ok(fs.existsSync(path.join(root, 'website', src)), `${src} exists`);
}
assert.ok(html.indexOf('id="first-launch-macos"') > html.indexOf('id="download"'), 'the guide sits in the download section');
assert.match(html, /Click <b>Done<\/b>/);
assert.match(html, /Click <b>Run anyway<\/b>/);
const css = read('website/styles.css');
assert.match(css, /\.first-launch-steps img/);
// Hash the committed bytes (LF): a Windows checkout turns them into CRLF, which is not what the site serves.
const cssHash = require('crypto').createHash('sha256').update(css.replace(/\r\n/g, '\n')).digest('hex').slice(0, 12);
assert.match(html, new RegExp(`styles\\.css\\?v=${cssHash}`), 'styles.css carries its content version');
console.log('first-launch guide checks passed');
