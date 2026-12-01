// node naukri_probe.js [url] - inspect a Naukri job page: apply control, already-applied state.
const L = require('./lib');

(async () => {
  const url = process.argv[2];
  const { browser } = await L.attach();
  const ctx = browser.contexts()[0];
  let p = ctx.pages().find((x) => x.url().includes('naukri.com/job-listings'));
  if (!p) p = await ctx.newPage();
  if (url) {
    await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await p.waitForTimeout(4000);
  }
  const info = await p.evaluate(() => {
    const t = (el) => (el ? (el.innerText || el.value || '').trim().replace(/\s+/g, ' ').slice(0, 120) : null);
    const cands = [...document.querySelectorAll('button, a, div[class*="apply"], span[class*="apply"]')]
      .map((el) => ({ tag: el.tagName, id: el.id || null, cls: String(el.className || '').slice(0, 70), text: t(el), href: el.getAttribute && el.getAttribute('href') }))
      .filter((b) => b.text && /apply|already|register|login|save/i.test(b.text))
      .slice(0, 20);
    return {
      url: location.href,
      title: document.title,
      h1: t(document.querySelector('h1')),
      company: t(document.querySelector('.jd-header-comp-name, [class*="comp-name"]')),
      alreadyApplied: /already applied|applied on/i.test(document.body.innerText),
      loginWall: !!document.querySelector('#login_Layer, [class*="loginLayer"]'),
      candidates: cands,
      body: document.body.innerText.replace(/\n{2,}/g, '\n').slice(0, 700),
    };
  });
  console.log(JSON.stringify(info, null, 1));
  L.done();
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
