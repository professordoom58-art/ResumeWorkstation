// node wa_batch.js <manifest.json>   manifest: [{id, phone (intl digits), file (text), attach (pdf)}]
// Per number: open chat via /send?phone=, ABORT if the chat already contains ANY message in either direction (owner rule,
// 27 Nov 2026: never message someone who already has a conversation with us - a chat the recruiter started counts too),
// type text, Enter, then Attach > Document > PDF > Send. Records into outbox/sent_all.json through src/browser/guard.js
// (locked, atomic, safe to run next to gmail_send.js). 60-100 s spacing between numbers.
// Results: SENT (text and PDF send clicked), PARTIAL (text went out, PDF did not - finish by hand; the number is
// still treated as contacted so it never gets a second first message), NOT_ON_WA, SKIP_EXISTING, ERROR (nothing sent).
const fs = require('fs'), path = require('path'), L = require('./lib'), G = require('./guard');
const ROOT = path.resolve(__dirname, '..', '..');
const MAN = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const sleep = ms => new Promise(r => setTimeout(r, ms));
G.requireGuard();
(async () => {
  const { browser } = await L.attach();
  const ctx = browser.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes('web.whatsapp.com')) || await ctx.newPage();
  await page.bringToFront();
  for (const m of MAN) {
    const sent = G.read();  // fresh every number: gmail_send.js may be writing too
    const key = 'whatsapp:+' + m.phone;
    if (Object.values(sent).some(v => v.to === key && v.result !== 'ERROR')) { console.log(`[${m.id}] already in guard - skip`); continue; }
    const rec = { to: key, result: 'ERROR', at: new Date().toISOString(), note: '' };
    let textSent = false;
    try {
      await page.goto('https://web.whatsapp.com/send?phone=' + m.phone, { waitUntil: 'load', timeout: 90000 });
      let box = null;
      for (let i = 0; i < 60 && !box; i++) {
        await page.waitForTimeout(1500);
        const bad = await page.evaluate(() => /phone number shared via url is invalid|isn.t on WhatsApp|not on WhatsApp/i.test(document.body.innerText));
        if (bad) break;
        box = await page.$('footer [contenteditable="true"]');
      }
      if (!box) { rec.result = 'NOT_ON_WA'; rec.note = 'no chat box / number invalid'; throw new Error('skip'); }
      // Prior contact = ANY message already in this chat, either direction. WhatsApp renders the history a moment after
      // the chat box appears, so poll before deciding; a first contact stays at 0 rows.
      let hist = 0;
      for (let i = 0; i < 8 && !hist; i++) {
        hist = await page.evaluate(() => document.querySelectorAll(
          '#main div.message-in, #main div.message-out, #main [data-pre-plain-text]').length);
        if (!hist) await page.waitForTimeout(1500);
      }
      if (hist > 0) {
        rec.result = 'SKIP_EXISTING';
        rec.note = `chat already has ${hist} message(s) - prior contact, nothing sent`;
        throw new Error('skip');
      }
      const msg = fs.readFileSync(path.join(ROOT, m.file), 'utf8').trim();
      await box.click();
      const lines = msg.split('\n');
      for (let i = 0; i < lines.length; i++) { if (lines[i]) await page.keyboard.insertText(lines[i]); if (i < lines.length - 1) await page.keyboard.press('Shift+Enter'); }
      await page.waitForTimeout(800); await page.keyboard.press('Enter'); textSent = true; await page.waitForTimeout(4000);
      await page.locator('footer [aria-label="Attach"]').first().click(); await page.waitForTimeout(1500);
      const [fc] = await Promise.all([page.waitForEvent('filechooser', { timeout: 15000 }), page.getByText('Document', { exact: true }).first().click()]);
      await fc.setFiles(path.join(ROOT, m.attach));
      let ok = false;
      for (let i = 0; i < 20 && !ok; i++) {
        await page.waitForTimeout(1500);
        const b = page.locator('div[aria-label="Send"], button[aria-label="Send"], [aria-label^="Send 1"], span[data-icon="send"], span[data-icon="wds-ic-send-filled"]').last();
        if (await b.count() && await b.isVisible()) { await b.click(); ok = true; }
      }
      await page.waitForTimeout(8000);
      const after = await page.evaluate(() => (document.querySelector('#main') || {}).innerText || '');
      const visible = L.NAME ? after.includes(L.NAME.split(' ')[0] + "'s Resume") : /\.pdf/i.test(after);
      if (ok) {
        rec.result = 'SENT';
        rec.note = 'text sent; pdf send clicked; pdf visible=' + visible + ' (WA Web may lag; verify on phone)';
      } else {
        rec.result = 'PARTIAL';
        rec.note = 'text sent; PDF send button never appeared - attach the resume by hand';
        await page.keyboard.press('Escape').catch(() => {});  // close the half-open attachment preview
      }
    } catch (e) {
      if (e.message !== 'skip') {
        rec.note = String(e.message).slice(0, 100);
        if (textSent) { rec.result = 'PARTIAL'; rec.note = 'text sent, then: ' + rec.note + ' - attach the resume by hand'; }
      }
    }
    G.record(m.id, rec);
    console.log(`[${m.id}] ${rec.result} ${key} ${rec.note}`);
    await sleep(60000 + Math.floor(Math.random() * 40000));
  }
  L.done();
})();
