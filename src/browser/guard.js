// Shared duplicate guard: outbox/sent_all.json, resolved from the repo root (never the cwd - an empty guard is what
// caused the 23 Nov duplicates). Every sender reads it fresh before each send and records through record(), which
//   1. takes an exclusive lock file (outbox/sent_all.json.lock) so gmail_send.js and wa_batch.js can run at once,
//   2. re-reads the file under the lock and merges one record (never rewrites a stale in-memory copy),
//   3. writes a temp file and renames it over the original, so a crash or a reader never sees half a file.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const ROOT = path.resolve(__dirname, '..', '..');
const SENTF = process.env.SENT_GUARD_FILE || path.join(ROOT, 'outbox', 'sent_all.json');
const LOCKF = SENTF + '.lock';
const STALE_MS = 60000;  // a lock older than this was left by a crashed sender

// results that mean the address/number has already heard from us (PARTIAL: WhatsApp text sent, PDF not)
const CONTACTED = new Set(['SENT', 'SKIP_EXISTING', 'UNSURE', 'PARTIAL']);

function sleepSync(ms) { Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms); }

function requireGuard() {
  if (!fs.existsSync(SENTF)) { console.error('ABORT: duplicate guard missing at ' + SENTF); process.exit(2); }
}

function read() {
  for (let i = 0; ; i++) {
    try { return JSON.parse(fs.readFileSync(SENTF, 'utf8')); }
    catch (e) {
      if (i >= 10) throw new Error('cannot read duplicate guard ' + SENTF + ': ' + e.message);
      sleepSync(200);  // mid-rename on Windows, or another writer: retry
    }
  }
}

function withLock(fn) {
  const start = Date.now();
  let fd = null;
  while (fd === null) {
    try { fd = fs.openSync(LOCKF, 'wx'); }
    catch (e) {
      if (e.code !== 'EEXIST') throw e;
      try { if (Date.now() - fs.statSync(LOCKF).mtimeMs > STALE_MS) { fs.unlinkSync(LOCKF); continue; } } catch (_) {}
      if (Date.now() - start > 30000) throw new Error('duplicate guard is locked (' + LOCKF + '); is another sender stuck?');
      sleepSync(100);
    }
  }
  try { fs.writeSync(fd, String(process.pid)); return fn(); }
  finally { fs.closeSync(fd); try { fs.unlinkSync(LOCKF); } catch (_) {} }
}

function writeAtomic(obj) {
  const tmp = SENTF + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 1));
  for (let i = 0; ; i++) {
    try { fs.renameSync(tmp, SENTF); return; }
    catch (e) { if (i >= 10) { try { fs.unlinkSync(tmp); } catch (_) {} throw e; } sleepSync(200); }
  }
}

// Merge one record under the lock and return the merged guard.
function record(id, rec) {
  return withLock(() => { const s = read(); s[id] = rec; writeAtomic(s); return s; });
}

// True when this id is already SENT, or this address/number is already contacted, per the guard as it is right now.
function alreadyContacted(id, to) {
  const s = read();
  if (s[id] && s[id].result === 'SENT') return 'id';
  const key = String(to || '').toLowerCase();
  if (key && Object.values(s).some(v => CONTACTED.has(v.result) && String(v.to || '').toLowerCase() === key)) return 'address';
  return '';
}

function canonUrl(u) {
  if (!u) return '';
  try {
    const parsed = new URL(String(u).trim());
    for (const k of [...parsed.searchParams.keys()]) {
      if (/^(utm_|ref|src|from|trk|tracking)/i.test(k)) parsed.searchParams.delete(k);
    }
    parsed.hash = '';
    const p = parsed.pathname.replace(/\/+$/, '').toLowerCase();
    return `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}${p}${parsed.search}`;
  } catch (_) {
    return String(u).trim().toLowerCase().replace(/\/+$/, '');
  }
}

function normPart(s) {
  return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function portalKey(portal, company, role) {
  const p = normPart(portal), c = normPart(company), r = normPart(role);
  return (p && c && r) ? `${p}:${c}|${r}` : '';
}

function portalAlreadyApplied(url, portal, company, role) {
  const s = read();
  const cu = canonUrl(url);
  const pk = portalKey(portal, company, role);
  for (const v of Object.values(s)) {
    if (!CONTACTED.has(v.result)) continue;
    if (cu && (canonUrl(v.url || '') === cu || canonUrl(v.to || '') === cu)) return 'url';
    if (pk && v.portal_key === pk) return 'portal_role';
  }
  return '';
}

function recordPortal({ id, portal, company = '', role = '', url, result = 'SENT', note = '' }) {
  const cu = canonUrl(url);
  const recId = id || ('PORTAL-' + crypto.createHash('sha1').update(cu || `${portal}:${company}:${role}`).digest('hex').slice(0, 10));
  return record(recId, {
    to: cu,
    url: cu,
    portal: String(portal || '').toLowerCase(),
    company: String(company || '').trim(),
    role: String(role || '').trim(),
    portal_key: portalKey(portal, company, role),
    result,
    at: new Date().toISOString(),
    note,
  });
}

module.exports = {
  SENTF, CONTACTED, requireGuard, read, record, alreadyContacted, withLock,
  canonUrl, portalKey, portalAlreadyApplied, recordPortal,
};
