import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {gunzipSync} from 'node:zlib';

const repo = fs.realpathSync(path.join(import.meta.dirname, '..'));
const scriptEntry = 'dist/server/index.js';
const base = new Set([
  '/index.html', '/analysis-client.js', '/operations-client.js', '/shared-client.js', '/metrics.js',
  '/mdl.json', '/asp.json', '/img.json',
]);
const workerModules = ['analysis.mjs', 'handler.mjs', 'password.mjs', 'review-corrections.mjs'];
const shard = /^\/(?:fl|m|mk)\/s\d{2,4}\.json$/;
const optionalScripts = new Set(['/keyword-client.js', '/high-complaints-client.js']);
const marker = '/*PRIVATE_BASELINE_INDEX*/null';
const sha = data => createHash('sha256').update(data).digest('hex');
const outside = (container, filename) => {
  const relative = path.relative(container, filename);
  return path.isAbsolute(relative) || relative === '..' || relative.startsWith('..' + path.sep);
};

function parseJSON(data, description) {
  try { return JSON.parse(data); }
  catch { throw Error('Invalid JSON in ' + description + '.'); }
}

function declaration(source, name) {
  const prefix = 'const ' + name + ' = ';
  const lines = source.split('\n').filter(line => line.startsWith(prefix));
  if (lines.length !== 1 || !lines[0].trimEnd().endsWith(';')) {
    throw Error('Unrecognized private Sites archive declaration: ' + name);
  }
  return parseJSON(lines[0].trimEnd().slice(prefix.length, -1), 'private Sites ' + name);
}

function gzipBytes(value) {
  if (typeof value !== 'string' || !value || value.length % 4 || !/^[A-Za-z0-9+/]+={0,2}$/.test(value)) {
    throw Error('Private asset is not a base64-encoded gzip file.');
  }
  const body = Buffer.from(value, 'base64');
  if (body[0] !== 0x1f || body[1] !== 0x8b || body[2] !== 8) throw Error('Private asset has an invalid gzip header.');
  return body;
}

const contentType = filename => filename.endsWith('.html') ? 'text/html; charset=utf-8'
  : filename.endsWith('.js') ? 'text/javascript; charset=utf-8' : 'application/json; charset=utf-8';

export function readSitesManifest(source) {
  const manifest = declaration(source, 'ASSETS');
  if (!manifest || Array.isArray(manifest) || typeof manifest !== 'object' ||
      ![...base].every(name => Object.hasOwn(manifest, name))) {
    throw Error('Private Sites archive does not contain the dashboard and its scripts.');
  }
  const files = {}, digestLines = [];
  for (const name of Object.keys(manifest).sort()) {
    if (!base.has(name) && !optionalScripts.has(name) && !shard.test(name)) throw Error('Unexpected file in private Sites manifest.');
    const type = contentType(name), value = manifest[name];
    if (value?.type !== type) throw Error('Unexpected media type in private Sites manifest.');
    files[name] = type;
    digestLines.push(name + '\t' + sha(gzipBytes(value.body)));
  }
  const aspectBody = gunzipSync(gzipBytes(manifest['/asp.json'].body), {maxOutputLength:25 * 1024 * 1024});
  const aspects = parseJSON(aspectBody, 'private analysis shard index');
  if (!Array.isArray(aspects?.order) || !aspects.order.length || !aspects.shard) throw Error('Missing private analysis shard index.');
  const shardIds = new Set(aspects.order.map(id => aspects.shard[id]));
  for (const id of shardIds) {
    if (!Number.isInteger(id) || id < 0 || id > 9999) throw Error('Invalid private analysis shard index.');
    for (const dir of ['fl', 'm', 'mk']) {
      if (!Object.hasOwn(files, '/' + dir + '/s' + String(id).padStart(2, '0') + '.json')) throw Error('Missing private analysis shard.');
    }
  }
  if (declaration(source, 'baselineIndexAsset') !== null) throw Error('The archive requires a private baseline index which is unavailable on this host.');
  return {package_sha:sha(digestLines.join('\n')), files};
}

export function prepareCloudflare(archivePath, outputPath, name = 'bibi') {
  if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(name)) throw Error('Choose a valid Workers name.');
  const archive = fs.realpathSync(archivePath);
  const absoluteOutput = path.resolve(outputPath);
  const parent = fs.realpathSync(path.dirname(absoluteOutput));
  const output = path.join(parent, path.basename(absoluteOutput));
  if (!outside(repo, output) || fs.existsSync(output)) throw Error('Choose a new private output folder outside the source checkout.');
  const list = execFileSync('tar', ['-tf', archive], {encoding:'utf8', maxBuffer:1024 * 1024, windowsHide:true});
  const entries = list.split(/\r?\n/).filter(entry => entry === scriptEntry || entry === './' + scriptEntry);
  if (entries.length !== 1) throw Error('The private archive must contain one Sites server bundle.');
  const source = execFileSync('tar', ['-xOf', archive, entries[0]], {encoding:'utf8', maxBuffer:64 * 1024 * 1024, windowsHide:true});
  const manifest = readSitesManifest(source);
  const staging = fs.mkdtempSync(path.join(parent, '.bibi-cloudflare-'));
  try {
    const runtime = path.join(staging, 'worker');
    fs.mkdirSync(runtime);
    for (const file of workerModules) fs.copyFileSync(path.join(repo, 'worker', file), path.join(runtime, file));
    const membership = fs.readFileSync(path.join(repo, 'worker', 'baseline-membership.mjs'), 'utf8');
    if (!membership.includes('const baselineIndexAsset = ' + marker + ';')) throw Error('The source contains an unexpected baseline index.');
    fs.writeFileSync(path.join(runtime, 'baseline-membership.mjs'), membership);
    fs.writeFileSync(path.join(runtime, 'assets.mjs'), 'export const ASSETS = {}\n');
    fs.writeFileSync(path.join(runtime, 'company-assets.mjs'), 'export const companyAssets = ' + JSON.stringify(manifest, null, 2) + ';\n');
    fs.writeFileSync(path.join(runtime, 'entry.mjs'), "import {createDashboardWorker} from './handler.mjs';\n" +
      "import {companyAssets} from './company-assets.mjs';\nexport default createDashboardWorker(companyAssets);\n");
    const config = {
      name, main:'worker/entry.mjs', compatibility_date:'2026-11-17', workers_dev:true, preview_urls:false,
    };
    fs.writeFileSync(path.join(staging, 'wrangler.jsonc'), JSON.stringify(config, null, 2) + '\n');
    fs.renameSync(staging, output);
  } finally {
    if (fs.existsSync(staging)) {
      const actual = fs.realpathSync(staging);
      if (path.dirname(actual) === parent && path.basename(actual).startsWith('.bibi-cloudflare-')) {
        fs.rmSync(actual, {recursive:true});
      }
    }
  }
  return {output, paths:Object.keys(manifest.files).length, package_sha:manifest.package_sha};
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [archive, output, name] = process.argv.slice(2);
  if (!archive || !output || process.argv.length > 5) {
    console.error('Usage: node scripts/prepare-cloudflare.mjs <private Sites tar.gz> <new private output directory> [worker-name]');
    process.exitCode = 1;
  } else {
    try { console.log(JSON.stringify(prepareCloudflare(archive, output, name))); }
    catch (error) { console.error(error.message); process.exitCode = 1; }
  }
}
