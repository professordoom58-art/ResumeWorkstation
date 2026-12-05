// node li_apply.js <url> [--go] [--force] - inspect a LinkedIn job page: signed in?, Easy Apply?, then (with --go) submit & record.
const L = require('./lib');
const G = require('./guard');

(async () => {
  const url = process.argv[2];
  const go = process.argv.includes('--go');
  const force = process.argv.includes('--force');
  if (!url) { console.error('usage: node li_apply.js <linkedin job url> [--go] [--force]'); process.exit(2); }
  G.requireGuard();
  const preHit = G.portalAlreadyApplied(url, 'linkedin', '', '');
  if (preHit && !force) {
    console.log(`ABORT: already applied in sent_all.json (${preHit}) - pass --force to override`);
    process.exit(0);
  }
  const { browser } = await L.attach();
  const page = await browser.contexts()[0].newPage();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.waitForTimeout(4000);

  const read = () => page.evaluate(() => {
    const t = document.body.innerText;
    const btn = (re) => [...document.querySelectorAll('button, a')]
      .filter(e => e.offsetParent !== null && re.test((e.innerText || '').trim()))
      .map(e => (e.innerText || '').trim()).slice(0, 5);
    return {
      url: location.href,
      title: document.title.slice(0, 80),
      signedOut: /sign in to apply|join now|sign in\n/i.test(t) && !document.querySelector('.jobs-unified-top-card'),
      easyApply: btn(/^easy apply$/i),
      applied: btn(/^applied$/i),
      external: btn(/^apply$/i),
      h1: (document.querySelector('h1') || {}).innerText || '',
      company: (document.querySelector('[class*="topcard__org-name"], .job-details-jobs-unified-top-card__company-name') || {}).innerText || '',
      meta: ((document.querySelector('[class*="topcard__flavor-row"], .job-details-jobs-unified-top-card__primary-description-container') || {}).innerText || '').replace(/\n/g, ' | ').slice(0, 160),
    };
  });

  const initState = await read();
  console.log('STATE', JSON.stringify(initState));
  const dupHit = G.portalAlreadyApplied(url, 'linkedin', initState.company, initState.h1 || initState.title);
  if (dupHit && !force) {
    console.log(`ABORT: already applied in sent_all.json (${dupHit}) - pass --force to override`);
    L.done(); return;
  }

  let submittedText = '';
  if (go) {
    const clicked = await page.evaluate(() => {
      const b = [...document.querySelectorAll('button')].find(e => /^easy apply$/i.test((e.innerText || '').trim()) && e.offsetParent !== null);
      if (!b) return false;
      b.click();
      return true;
    });
    console.log('EASY_APPLY_CLICK', clicked);
    await page.waitForTimeout(3500);
    // walk the modal: Next / Review / Submit, never fill anything we do not know
    for (let step = 0; step < 8; step++) {
      const st = await page.evaluate(() => {
        const modal = document.querySelector('.jobs-easy-apply-modal, [data-test-modal], div[role="dialog"]');
        const txt = modal ? modal.innerText.replace(/\n{2,}/g, '\n') : '';
        const btns = [...(modal || document).querySelectorAll('button')]
          .filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean);
        return { has: !!modal, txt: txt.slice(0, 400), btns };
      });
      console.log('STEP', step, JSON.stringify(st));
      if (!st.has) break;
      const wants = st.btns.find(b => /^submit application$/i.test(b)) ? 'submit'
        : st.btns.find(b => /^review$/i.test(b)) ? 'review'
        : st.btns.find(b => /^next$/i.test(b)) ? 'next' : null;
      if (!wants) { console.log('NO_SAFE_BUTTON - stopping, needs a human'); break; }
      await page.evaluate((label) => {
        const modal = document.querySelector('.jobs-easy-apply-modal, [data-test-modal], div[role="dialog"]');
        const b = [...(modal || document).querySelectorAll('button')]
          .find(e => (e.innerText || '').trim().toLowerCase() === label);
        if (b) b.click();
      }, wants);
      await page.waitForTimeout(3000);
      if (wants === 'submit') {
        const after = await page.evaluate(() => ({ t: document.body.innerText.slice(0, 300) }));
        submittedText = after.t || '';
        console.log('AFTER_SUBMIT', JSON.stringify(after));
        break;
      }
    }
  }
  const finalState = await read();
  console.log('FINAL', JSON.stringify(finalState));
  if (go && (finalState.applied.length > 0 || /application was sent|submitted/i.test(submittedText))) {
    G.recordPortal({
      portal: 'linkedin',
      company: initState.company,
      role: initState.h1 || initState.title,
      url,
      result: 'SENT',
      note: 'li_apply.js --go submitted',
    });
    console.log('RECORDED in sent_all.json');
  }
  L.done();
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
