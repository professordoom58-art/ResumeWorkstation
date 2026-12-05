const fs = require('fs');
const path = require('path');
const L = require('./lib');

// Usage: node gmail_send.js <manifest.json>   (or M=<manifest.json> node gmail_send.js)
// manifest: [{id, to, subject, file (body .txt, relative to repo root), attach (pdf, relative to repo root)}]
// Every send is recorded in outbox/sent_all.json, the shared duplicate guard (src/browser/guard.js). It is re-read
// before each send and each result is merged in under a lock, so wa_batch.js can run at the same time without either
// sender overwriting the other's records. An id already SENT, or an address already contacted, is skipped.
const G = require('./guard');
const ROOT = path.resolve(__dirname, '..', '..');
const MANF = process.argv[2] || process.env.M;
if (!MANF) { console.error('usage: node gmail_send.js <manifest.json>'); process.exit(2); }
const MAN = JSON.parse(fs.readFileSync(path.resolve(MANF), 'utf8'));
G.requireGuard();  // resolved from the repo root, never the cwd: an empty guard caused the 23 Nov duplicates
const SHOTS = path.join(__dirname, 'shots'); fs.mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const rand = (a, b) => a + Math.floor(Math.random() * (b - a));

async function discardOpenCompose(page) {
  for (let i = 0; i < 4; i++) {
    const body = await page.$('div[aria-label="Message Body"]');
    if (!body) return;
    const discarded = await page.evaluate(() => {
      const b = document.querySelector('div[aria-label="Message Body"]');
      let box = b && b.parentElement;
      while (box && !box.querySelector('input[name="subjectbox"]')) box = box.parentElement;
      const trash = box && box.querySelector('[aria-label*="Discard draft" i], [data-tooltip*="Discard draft" i]');
      if (trash) { trash.click(); return true; }
      return false;
    });
    if (!discarded) await page.keyboard.press('Escape').catch(() => {});
    await page.waitForTimeout(800);
  }
}

async function openCompose(page) {
  await discardOpenCompose(page);
  for (let i = 0; i < 4; i++) {
    try {
      const btn = page.locator('div[role="button"]').filter({ hasText: /^Compose$/ }).first();
      if (await btn.count()) { await btn.click({ timeout: 15000 }); }
      else { await page.getByRole('button', { name: /^compose$/i }).first().click({ timeout: 15000 }); }
      await page.waitForTimeout(2500);
      if (await page.$('div[aria-label="Message Body"]') &&
          (await page.$('input[aria-label="To recipients"]') || await page.$('input[name="to"]'))) return true;
    } catch (e) { await page.waitForTimeout(1500); }
  }
  return false;
}

async function setTo(page, addr) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const el = await page.$('input[aria-label="To recipients"]') || await page.$('input[name="to"]');
    if (!el) return 'NOFIELD';
    await el.click({ timeout: 10000 }).catch(() => {});
    await el.focus().catch(() => {});
    await page.keyboard.press('Control+A');
    await page.keyboard.press('Backspace');
    await page.waitForTimeout(300);
    await el.type(addr, { delay: 25 }).catch(() => {});
    await page.waitForTimeout(1200);
    const val = await page.evaluate((a) => {
      const i = document.querySelector('input[aria-label="To recipients"]') || document.querySelector('input[name="to"]');
      if (!i) return 'NOFIELD';
      const v = i.value.trim();
      if (v) return v;
      let box = i.parentElement;
      while (box && !box.querySelector('input[name="subjectbox"]')) box = box.parentElement;
      return (box && box.innerText.toLowerCase().includes(a.toLowerCase())) ? a : '';
    }, addr);
    if (val.toLowerCase() === addr.toLowerCase()) {
      await page.keyboard.press('Enter');
      await page.waitForTimeout(1600);
      const state = await page.evaluate(() => {
        const b = document.querySelector('div[aria-label="Message Body"]');
        let box = b && b.parentElement;
        while (box && !box.querySelector('input[name="subjectbox"]')) box = box.parentElement;
        const i = (box || document).querySelector('input[aria-label="To recipients"]') || (box || document).querySelector('input[name="to"]');
        const t = box ? box.innerText : '';
        return { val: i ? i.value.trim() : 'NOFIELD',
                 bad: /address wasn.t found|isn.t a valid|Please enter a valid|couldn.t be found|not recognized/i.test(t) };
      });
      if (state.val === '' && !state.bad) return 'OK';
      if (state.bad) return 'REJECTED';
    } else {
      return 'TYPO:' + val;
    }
  }
  return 'FAILED';
}

// The open compose window: the nearest ancestor of the message body that also holds the subject box. The inbox, an
// open thread or an older draft can all show ".pdf" text, so the attachment check and the Send click are scoped here.
async function composeState(page, fileName) {
  return await page.evaluate((fileName) => {
    const body = document.querySelector('div[aria-label="Message Body"]');
    let box = body && body.parentElement;
    while (box && !box.querySelector('input[name="subjectbox"]')) box = box.parentElement;
    if (!box) return { found: false };
    const t = (box.innerText || '').toLowerCase();
    const probe = fileName.toLowerCase().slice(0, 24);  // a long name may be cut short in the attachment chip
    return { found: true, hasFile: t.includes(probe), busy: /uploading|attaching/.test(t) };
  }, fileName);
}

async function clickSendInCompose(page) {
  return await page.evaluate(() => {
    const body = document.querySelector('div[aria-label="Message Body"]');
    let box = body && body.parentElement;
    while (box && !box.querySelector('input[name="subjectbox"]')) box = box.parentElement;
    if (!box) return false;
    const b = [...box.querySelectorAll('div[role="button"]')].find(e => /^send\b/i.test(e.getAttribute('aria-label') || ''));
    if (b) { b.click(); return true; }
    return false;
  });
}

async function fillBody(page, text) {
  const lines = text.split('\n');
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].length) await page.keyboard.insertText(lines[i]);
    if (i < lines.length - 1) await page.keyboard.press('Enter');
  }
}

(async () => {
  const { page } = await L.attach();
  await page.goto('https://mail.google.com/mail/u/0/#inbox', { waitUntil: 'load', timeout: 90000 });
  await page.waitForTimeout(6000);

  for (const d of MAN) {
    const seen = G.alreadyContacted(d.id, d.to);  // fresh read: another sender may have written since the last item
    if (seen === 'id') { console.log(`[${d.id}] already sent`); continue; }
    if (seen === 'address') { console.log(`[${d.id}] address already contacted - skipping`); continue; }
    let body = fs.readFileSync(path.join(ROOT, d.file), 'utf8').trim();
    const sm = body.match(/^Subject:[ \t]*(.*)\r?\n+/i);   // body files may carry their subject on line 1
    if (sm) { if (!d.subject) d.subject = sm[1].trim(); body = body.slice(sm[0].length).trim(); }
    if (!d.subject) { console.log(`[${d.id}] ABORT no subject`); continue; }
    const att = path.join(ROOT, d.attach);
    const rec = { to: d.to, result: 'PENDING', at: new Date().toISOString(), note: '' };
    try {
      if (!await openCompose(page)) { rec.result = 'ERROR'; rec.note = 'compose would not open'; }
      else {
        const t = await setTo(page, d.to);
        if (t !== 'OK') {
          rec.result = 'ABORT'; rec.note = 'to:' + t;
          console.log(`[${d.id}] ABORT to=${t}`);
          await page.keyboard.press('Escape'); await page.waitForTimeout(1200);
        } else {
          // Focus, never a pointer click: once a recipient is entered Gmail lays an invisible utility iframe
          // (name="I__HC_…") over the subject line, so a real click retries until it times out (3 Dec 2026).
          // element.focus() + keyboard.insertText writes the same text and cannot be intercepted.
          const sub = await page.$('input[name="subjectbox"]');
          await sub.focus();
          await page.keyboard.insertText(d.subject);
          await page.waitForTimeout(400);
          const eb = await page.$('div[aria-label="Message Body"]');
          await eb.focus();
          await page.waitForTimeout(300);
          await fillBody(page, body);
          await page.waitForTimeout(700);

          const fi = await page.$('input[type=file]');
          await fi.setInputFiles(att);
          const attName = path.basename(att);
          let attOk = false;
          for (let i = 0; i < 30; i++) {
            await page.waitForTimeout(900);
            const st = await composeState(page, attName);  // this file, in this compose window, upload finished
            attOk = st.found && st.hasFile && !st.busy;
            if (attOk) break;
          }
          if (!attOk) {
            rec.result = 'ABORT'; rec.note = 'no attachment';
            console.log(`[${d.id}] ABORT attachment`);
            await page.keyboard.press('Escape'); await page.waitForTimeout(1200);
          } else {
            const beforeCnt = await page.locator('div[aria-label="Message Body"]').count();
            await clickSendInCompose(page);
            await page.waitForTimeout(5000);
            const sentCheck = async () => page.evaluate((prev) => {
              const cnt = document.querySelectorAll('div[aria-label="Message Body"]').length;
              const toast = /message sent/i.test(document.body.innerText || '');
              return { ok: toast || cnt < prev, toast, cnt };
            }, beforeCnt);
            let sres = await sentCheck();
            if (!sres.ok) {
              await page.keyboard.press('Control+Enter');
              await page.waitForTimeout(6000);
              sres = await sentCheck();
            }
            rec.result = sres.ok ? 'SENT' : 'UNSURE';
            rec.note = sres.toast ? 'toast Message sent' : (sres.ok ? 'compose closed' : 'compose still open');
            console.log(`[${d.id}] ${rec.result} -> ${d.to}`);
            await page.screenshot({ path: path.join(SHOTS, 's_' + d.id + '.png') }).catch(() => {});
          }
        }
      }
    } catch (e) {
      rec.result = 'ERROR'; rec.note = String(e.message).slice(0, 90);
      console.log(`[${d.id}] ERROR ${rec.note}`);
      await page.keyboard.press('Escape').catch(() => {});
      await page.waitForTimeout(1500);
    }
    G.record(d.id, rec);  // locked read-merge-write with an atomic rename
    if (rec.result !== 'SENT') { await page.goto('https://mail.google.com/mail/u/0/#inbox', { waitUntil: 'load' }).catch(() => {}); await page.waitForTimeout(3000); }
    await sleep(rand(8000, 14000));
  }

  const sent = G.read();
  const tally = Object.values(sent).reduce((a, r) => (a[r.result] = (a[r.result] || 0) + 1, a), {});
  console.log('\nTALLY', JSON.stringify(tally));
  Object.entries(sent).forEach(([k, v]) => { if (v.result !== 'SENT') console.log('  pending:', k, v.result, v.note); });
  L.done();
})();
