// node naukri_apply.js <rows.json> [--limit N] [--start N]
// Applies to each Naukri job URL in the list using the owner's signed-in session.
// Records every outcome to jobs/naukri_applied_<date>.json. Stops on CAPTCHA/OTP.
const fs = require('fs'), path = require('path');
const L = require('./lib');

const ROOT = path.join(__dirname, '..', '..');
const rowsFile = process.argv[2];
const arg = (n, d) => { const i = process.argv.indexOf(n); return i > 0 ? +process.argv[i + 1] : d; };
const LIMIT = arg('--limit', 999);
const START = arg('--start', 0);

const rows = JSON.parse(fs.readFileSync(rowsFile, 'utf8'));
const today = new Date().toISOString().slice(0, 10);
const outFile = path.join(ROOT, 'jobs', `naukri_applied_${today}.json`);
const done = fs.existsSync(outFile) ? JSON.parse(fs.readFileSync(outFile, 'utf8')) : {};
const save = () => fs.writeFileSync(outFile, JSON.stringify(done, null, 1));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const { browser } = await L.attach();
  const ctx = browser.contexts()[0];
  const page = await ctx.newPage();

  const targets = rows.filter((r) => r.site === 'naukri' && r.link).slice(START, START + LIMIT);
  let applied = 0, skipped = 0, failed = 0;

  for (const r of targets) {
    const key = r.link;
    if (done[key] && done[key].result === 'APPLIED') { skipped++; continue; }

    let rec = { company: r.company, role: r.role, location: r.loc, at: new Date().toISOString() };
    try {
      await page.goto(r.link, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await sleep(3000);

      // CAPTCHA / OTP guard: hand these to the owner, never attempt them.
      const wall = await page.evaluate(() => {
        const t = document.body.innerText;
        return {
          captcha: /captcha|verify you are human|are you a robot/i.test(t),
          otp: /enter (the )?otp|one[- ]time password|verification code/i.test(t),
        };
      });
      if (wall.captcha || wall.otp) {
        rec.result = wall.captcha ? 'CAPTCHA' : 'OTP';
        done[key] = rec; save();
        console.log(`STOP ${rec.result} at ${r.company} - ${r.role}`);
        break;
      }

      // Naukri redirects to myapply/saveApply and prints "Applied to ..." when the apply lands.
      // An already-applied posting shows a disabled button whose text is exactly "Applied".
      const readState = () => page.evaluate(() => {
        const btns = [...document.querySelectorAll('button, a, div[class*="apply"]')];
        const appliedBtn = btns.some((b) => /^applied$/i.test((b.innerText || '').trim()));
        return {
          url: location.href,
          applied: /Applied to\s+"/i.test(document.body.innerText),
          already: appliedBtn || /already applied|You have already applied/i.test(document.body.innerText),
          loginWall: !!document.querySelector('#login_Layer, [class*="loginLayer"]'),
        };
      });
      let state = await readState();

      if (!state.applied && !state.already && !state.loginWall) {
        // find and press the Apply button
        const clicked = await page.evaluate(() => {
          const els = [...document.querySelectorAll('button, a, div, span')];
          const el = els.find((e) => /^apply( on naukri)?$/i.test((e.innerText || '').trim()) && e.offsetParent !== null);
          if (!el) return false;
          el.scrollIntoView({ block: 'center' });
          el.click();
          return true;
        });
        if (clicked) { await sleep(3500); }
        state = await readState();
      }

      if (state.loginWall) rec.result = 'LOGIN_WALL';
      else if (state.applied) { rec.result = 'APPLIED'; applied++; }
      else if (state.already) { rec.result = 'ALREADY_APPLIED'; skipped++; }
      else rec.result = 'NO_APPLY_CONTROL';
      rec.finalUrl = state.url;
    } catch (e) {
      rec.result = 'ERROR';
      rec.error = String(e.message).slice(0, 200);
      failed++;
    }
    done[key] = rec; save();
    console.log(`${rec.result.padEnd(16)} ${r.company.slice(0, 28).padEnd(30)} ${String(r.role).slice(0, 40)}`);
    await sleep(4000 + Math.random() * 3000);
  }

  console.log(`\napplied ${applied} | already/skipped ${skipped} | failed ${failed} | log ${outFile}`);
  await page.close().catch(() => {});
  L.done();
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
