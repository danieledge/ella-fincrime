#!/usr/bin/env node
// Fails when an installed npm package in web/ has a licence outside the allow-list.
// Usage: node tools/licence_check_npm.mjs [web-dir]
import { readdirSync, readFileSync, existsSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';

const root = resolve(process.argv[2] ?? new URL('../web', import.meta.url).pathname);

const ALLOWED = new Set([
  'MIT', 'MIT-0', 'ISC', 'BSD-2-Clause', 'BSD-3-Clause', '0BSD', 'Apache-2.0',
  'BlueOak-1.0.0', 'CC0-1.0', 'Unlicense', 'Python-2.0', 'CC-BY-4.0', 'Zlib',
]);
// Named exceptions, each with the reason. Anything else outside ALLOWED fails.
const EXCEPTIONS = {
  // Font packages: the SIL Open Font License covers the font files only and permits bundling.
  '@fontsource/atkinson-hyperlegible-next': 'OFL-1.1',
  '@fontsource/atkinson-hyperlegible-mono': 'OFL-1.1',
  '@fontsource-variable/source-serif-4': 'OFL-1.1',
  '@fontsource/source-serif-4': 'OFL-1.1',
  // Test-time accessibility engine, never shipped in the build. File-level copyleft, used unmodified.
  // The CSS minifier inside Vite, build time only, used unmodified.
  lightningcss: 'MPL-2.0',
  'lightningcss-linux-x64-gnu': 'MPL-2.0',
  'lightningcss-linux-x64-musl': 'MPL-2.0',
  'axe-core': 'MPL-2.0',
  '@axe-core/playwright': 'MPL-2.0',
};
const BANNED = /GPL|AGPL|LGPL|SSPL|BUSL|BSL|Commons-Clause|CC-BY-NC|Elastic|Proprietary|UNLICENSED/i;

function* packages(dir) {
  if (!existsSync(dir)) return;
  for (const name of readdirSync(dir)) {
    if (name.startsWith('.')) continue;
    const p = join(dir, name);
    if (name.startsWith('@')) { yield* packages(p); continue; }
    if (!statSync(p).isDirectory()) continue;
    if (existsSync(join(p, 'package.json'))) yield p;
    yield* packages(join(p, 'node_modules'));
  }
}

function licenceOf(pkg) {
  const l = pkg.license ?? pkg.licenses;
  if (!l) return 'UNKNOWN';
  if (typeof l === 'string') return l;
  if (Array.isArray(l)) return l.map((x) => x.type ?? x).join(' OR ');
  return l.type ?? 'UNKNOWN';
}

/** An SPDX expression passes if every AND term has at least one allowed OR choice. */
function ok(expr) {
  const flat = expr.replace(/[()]/g, ' ');
  return flat.split(/\s+AND\s+/i).every((term) => term.split(/\s+OR\s+/i).some((x) => ALLOWED.has(x.trim())));
}

const seen = new Map();
for (const dir of packages(join(root, 'node_modules'))) {
  const pkg = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'));
  if (!pkg.name || pkg.name.startsWith('@ella/')) continue;
  seen.set(`${pkg.name}@${pkg.version}`, { name: pkg.name, licence: licenceOf(pkg) });
}

const bad = [];
for (const [id, { name, licence }] of seen) {
  if (ok(licence)) continue;
  if (EXCEPTIONS[name] && licence.includes(EXCEPTIONS[name]) && !BANNED.test(licence.replace(EXCEPTIONS[name], ''))) continue;
  bad.push(`${id}: ${licence}`);
}

if (seen.size === 0) {
  console.error(`No packages found under ${root}/node_modules. Run npm install first.`);
  process.exit(2);
}
if (bad.length) {
  console.error(`Licence check failed for ${bad.length} package(s):\n  ${bad.join('\n  ')}`);
  process.exit(1);
}
console.log(`Licence check passed: ${seen.size} packages, all permissive or on the named exception list.`);
