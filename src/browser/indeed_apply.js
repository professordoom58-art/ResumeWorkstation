// node indeed_apply.js <url> [--go] [--force] - Indeed 'Apply with Indeed' flow.
// Default: opens the flow and prints every screen it can see, changes nothing.
// --go: checks sent_all.json guard, clicks Continue/Next while no unfilled required fields remain, submits, and records.
const path = require('path');
const L = require('./lib');
const G = require('./guard');

const url = process.argv[2];
const go = process.argv.includes('--go');
const force = process.argv.includes('--force');
if (!url) { console.error('usage: node indeed_apply.js <url> [--go] [--force]'); process.exit(2); }
G.requireGuard();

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
    role: ((document.querySelector('h1, [data-testid="jobsearch-JobInfoHeader-title"]') || {}).innerText || '').trim(),
    company: ((document.querySelector('[data-testid="inlineHeader-companyName"], [data-company-name]') || {}).innerText || '').trim(),
    applied: /applied|application submitted/i.test(t) && /your application|has been sent|applied/i.test(t),
    buttons: btns.slice(0, 14),
    required: req.slice(0, 10),
    head: t.slice(0, 500),
  };
});

(async () => {
  const preHit = G.portalAlreadyApplied(url, 'indeed', '', '');
  if (preHit && !force) {
    console.log(`ABORT: already applied in sent_all.json (${preHit}) - pass --force to override`);
    process.exit(0);
  }
  const { browser } = await L.attach();
  const page = await browser.contexts()[0].newPage();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.waitForTimeout(4000);
  const jobSnap = await snap(page);
  console.log('JOB', JSON.stringify(jobSnap));
  const dupHit = G.portalAlreadyApplied(url, 'indeed', jobSnap.company, jobSnap.role || jobSnap.title);
  if (dupHit && !force) {
    console.log(`ABORT: already applied in sent_all.json (${dupHit}) - pass --force to override`);
    L.done(); return;
  }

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
  const finalSnap = await snap(page);
  console.log('FINAL', JSON.stringify(finalSnap));
  if (go && finalSnap.applied) {
    G.recordPortal({
      portal: 'indeed',
      company: jobSnap.company,
      role: jobSnap.role || jobSnap.title,
      url,
      result: 'SENT',
      note: 'indeed_apply.js --go submitted',
    });
    console.log('RECORDED in sent_all.json');
  }
  L.done();
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
