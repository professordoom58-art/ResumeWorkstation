// node li_apply.js <url> [--go] - inspect a LinkedIn job page: signed in?, Easy Apply?, then (with --go) submit.
const L = require('./lib');

(async () => {
  const url = process.argv[2];
  const go = process.argv.includes('--go');
  if (!url) { console.error('usage: node li_apply.js <linkedin job url> [--go]'); process.exit(2); }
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

  console.log('STATE', JSON.stringify(await read()));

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
        console.log('AFTER_SUBMIT', JSON.stringify(after));
        break;
      }
    }
  }
  console.log('FINAL', JSON.stringify(await read()));
  L.done();
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
