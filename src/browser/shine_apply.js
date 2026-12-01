// node shine_apply.js <url> - attempt one Shine.com apply, report what the site demands.
const L = require('./lib');

(async () => {
  const url = process.argv[2];
  const { browser } = await L.attach();
  const ctx = browser.contexts()[0];
  const page = await ctx.newPage();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(4000);

  const before = await page.evaluate(() => ({
    url: location.href,
    title: document.title,
    loggedIn: !/login|signin/i.test(location.href) && !document.querySelector('[class*="loginBtn"], [class*="login-btn"]'),
    body: document.body.innerText.replace(/\n{2,}/g, '\n').slice(0, 500),
  }));
  console.log('BEFORE', JSON.stringify(before, null, 1));

  const clicked = await page.evaluate(() => {
    const els = [...document.querySelectorAll('button, a')];
    const el = els.find((e) => /^apply( now)?$/i.test((e.innerText || '').trim()) && e.offsetParent !== null);
    if (!el) return 'no-button';
    el.scrollIntoView({ block: 'center' });
    el.click();
    return 'clicked';
  });
  console.log('CLICK', clicked);
  await page.waitForTimeout(5000);

  const after = await page.evaluate(() => ({
    url: location.href,
    title: document.title,
    needsLogin: /login|signin/i.test(location.href) || /login to apply|sign in to apply/i.test(document.body.innerText),
    otp: /otp|verification code/i.test(document.body.innerText),
    applied: /applied successfully|application sent|already applied/i.test(document.body.innerText),
    body: document.body.innerText.replace(/\n{2,}/g, '\n').slice(0, 600),
  }));
  console.log('AFTER', JSON.stringify(after, null, 1));
  L.done();
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
