// Close the automation Chrome started by start.js, so its unauthenticated DevTools port is not left open while the
// signed-in Gmail/WhatsApp sessions sit idle. The sign-ins are kept in the profile folder for next time.
// Usage: node src/browser/stop.js
const { chromium } = require('playwright-core');
const PORT = process.env.CDP_PORT || '9223';

(async () => {
  let browser;
  try {
    browser = await chromium.connectOverCDP('http://127.0.0.1:' + PORT, { timeout: 5000 });
  } catch (e) {
    console.log(`nothing listening on 127.0.0.1:${PORT} - automation Chrome is not running`);
    return;
  }
  const s = await browser.newBrowserCDPSession();
  await s.send('Browser.close').catch(() => {});
  console.log(`closed the automation Chrome on port ${PORT}`);
  setTimeout(() => process.exit(0), 300);
})();
