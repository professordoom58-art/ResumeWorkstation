// node tests/guard.test.js - the duplicate guard under two concurrent writers (gmail_send.js + wa_batch.js shape).
// Uses a temp guard file via SENT_GUARD_FILE; never touches outbox/sent_all.json.
const { spawnSync, spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), assert = require('assert');

const GUARD = path.join(__dirname, '..', 'src', 'browser', 'guard.js');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'guard-'));
const file = path.join(dir, 'sent_all.json');
fs.writeFileSync(file, JSON.stringify({ OLD: { to: 'old@x.in', result: 'SENT' }, P: { to: 'whatsapp:+911', result: 'PARTIAL' } }));
const env = { ...process.env, SENT_GUARD_FILE: file };

const writer = (prefix, n) => `
  const G = require(${JSON.stringify(GUARD)});
  for (let i = 0; i < ${n}; i++) G.record('${prefix}' + i, { to: '${prefix}' + i + '@x.in', result: 'SENT' });`;

(async () => {
  const N = 60;
  const procs = ['E', 'W'].map(p => new Promise((res, rej) => {
    const c = spawn(process.execPath, ['-e', writer(p, N)], { env, stdio: 'inherit' });
    c.on('exit', code => code === 0 ? res() : rej(new Error(p + ' exited ' + code)));
  }));
  await Promise.all(procs);
  const s = JSON.parse(fs.readFileSync(file, 'utf8'));
  assert.strictEqual(Object.keys(s).length, 2 * N + 2, 'a concurrent writer lost records');
  assert.ok(!fs.existsSync(file + '.lock'), 'lock file left behind');
  assert.deepStrictEqual(fs.readdirSync(dir).sort(), ['sent_all.json'], 'temp file left behind');

  const check = spawnSync(process.execPath, ['-e', `
    const G = require(${JSON.stringify(GUARD)});
    console.log(JSON.stringify([G.alreadyContacted('OLD', 'x'), G.alreadyContacted('N', 'OLD@x.in'),
      G.alreadyContacted('N', 'whatsapp:+911'), G.alreadyContacted('N', 'new@x.in')]));`], { env, encoding: 'utf8' });
  assert.deepStrictEqual(JSON.parse(check.stdout), ['id', 'address', 'address', '']);

  fs.writeFileSync(file + '.lock', '1');                       // a lock left by a crashed sender...
  fs.utimesSync(file + '.lock', new Date(0), new Date(0));      // ...older than the stale limit is taken over
  const r = spawnSync(process.execPath, ['-e', writer('S', 1)], { env, encoding: 'utf8' });
  assert.strictEqual(r.status, 0, r.stderr);

  const portalCheck = spawnSync(process.execPath, ['-e', `
    const G = require(${JSON.stringify(GUARD)});
    G.recordPortal({ portal: 'indeed', company: 'Acme Pharma', role: 'PV Associate',
      url: 'https://in.indeed.com/viewjob?jk=abc123&utm_source=test', result: 'SENT' });
    console.log(JSON.stringify([
      G.portalAlreadyApplied('https://in.indeed.com/viewjob?jk=abc123&ref=x', 'indeed', '', ''),
      G.portalAlreadyApplied('https://in.indeed.com/viewjob?jk=other', 'indeed', 'Acme Pharma', 'PV Associate'),
      G.portalAlreadyApplied('https://in.indeed.com/viewjob?jk=other', 'indeed', 'Other Co', 'PV Associate')
    ]));`], { env, encoding: 'utf8' });
  assert.strictEqual(portalCheck.status, 0, portalCheck.stderr);
  assert.deepStrictEqual(JSON.parse(portalCheck.stdout), ['url', 'portal_role', '']);

  fs.rmSync(dir, { recursive: true, force: true });
  console.log('guard.test.js: ok');
})().catch(e => { console.error(e); process.exit(1); });
