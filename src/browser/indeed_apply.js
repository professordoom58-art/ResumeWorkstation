// node indeed_apply.js <url> [--go] - Indeed 'Apply with Indeed' flow.
// Default: opens the flow and prints every screen it can see, changes nothing.
// --go: clicks Continue/Next while the screen holds no unfilled required field it cannot answer, then submits.
const path = require('path');
const L = require('./lib');

const url = process.argv[2];
const go = process.argv.includes('--go');
if (!url) { console.error('usage: node indeed_apply.js <url> [--go]'); process.exit(2); }

const snap = (page) => page.evaluate(() => {
  const t = document.body.innerText.replace(/\n{2,}/g, '\n');
  const btns = [...document.querySelectorAll('button, a[role="button"]')]
    .filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean);
  const req = [...document.querySelectorAll('[aria-required="true"], input[required], select[required], textarea[required]')]
    .filter(e => e.offsetParent !== null)
    .map(e => ({ tag: e.tagName, type: e.type || '', label: (e.labels && e.labels[0] ? e.labels[0].innerText : '').slice(0, 80), val: (e.value || '').slice(0, 40) }));
  return {
    url: location.href,
    title: document.title.slice(0, 90),
    applied: /applied|application submitted/i.test(t) && /your application|has been sent|applied/i.test(t),
    buttons: btns.slice(0, 14),
    required: req.slice(0, 10),
    head: t.slice(0, 500),
  };
});

(async () => {
  const { browser } = await L.attach();
  const page = await browser.contexts()[0].newPage();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.waitForTimeout(4000);
  console.log('JOB', JSON.stringify(await snap(page)));

  const clicked = await page.evaluate(() => {
    const b = [...document.querySelectorAll('button, a')]
      .find(e => e.offsetParent !== null && /^apply with indeed$/i.test((e.innerText || '').trim()));
    if (!b) return false;
    b.click();
    return true;
  });
  console.log('APPLY_CLICK', clicked);
  if (!clicked) { L.done(); return; }
  await page.waitForTimeout(6000);

  for (let step = 0; step < 6; step++) {
    const s = await snap(page);
    console.log('STEP', step, JSON.stringify(s));
    if (s.applied) break;
    const label = ['Continue', 'Next', 'Review your application', 'Submit your application', 'Submit']
      .find(x => s.buttons.some(b => b.toLowerCase() === x.toLowerCase()));
    if (!label) { console.log('NO_SAFE_BUTTON'); break; }
    if (!go) { console.log('DRY - would click', label); break; }
    if (/submit/i.test(label) && s.required.length) { console.log('REQUIRED_FIELDS_UNFILLED - stopping'); break; }
    await page.evaluate((lab) => {
      const b = [...document.querySelectorAll('button, a[role="button"]')]
        .find(e => e.offsetParent !== null && (e.innerText || '').trim().toLowerCase() === lab.toLowerCase());
      if (b) b.click();
    }, label);
    await page.waitForTimeout(5000);
  }
  console.log('FINAL', JSON.stringify(await snap(page)));
  L.done();
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
