// Launch the automation Chrome (signed in to Gmail and WhatsApp Web) with a DevTools port for the senders.
//
// Security: Chrome's DevTools protocol has no authentication. Anything running as this Windows user can drive the
// signed-in Gmail/WhatsApp sessions while this window is open (it could also read the profile folder directly, so the
// port does not widen what a local program can already reach, but it makes it trivial). Mitigations here:
//   - the port is bound to 127.0.0.1 only, never another interface;
//   - --remote-allow-origins is NOT set, so a web page cannot open a DevTools websocket to it;
//   - a second launch on a busy port is refused instead of starting another debuggable Chrome;
//   - close it when sending is done: `node src/browser/stop.js`.
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');

const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = process.env.CDP_PORT || '9223';
const PROFILE = path.join(__dirname, 'profile-' + PORT);

function portAnswers() {
  return new Promise(resolve => {
    const req = http.get({ host: '127.0.0.1', port: PORT, path: '/json/version', timeout: 1500 }, res => {
      res.resume(); resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

(async () => {
  if (await portAnswers()) {
    console.log(`automation Chrome is already running on 127.0.0.1:${PORT} - not starting another`);
    return;
  }
  if (!fs.existsSync(CHROME)) { console.error('Chrome not found at ' + CHROME + ' (set CHROME_PATH)'); process.exit(2); }
  fs.mkdirSync(PROFILE, { recursive: true });
  const p = spawn(CHROME, [
    '--remote-debugging-address=127.0.0.1',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=' + PROFILE,
    '--no-first-run', '--no-default-browser-check',
    '--disable-blink-features=AutomationControlled',
    '--window-size=1440,950',
    'about:blank',
  ], { detached: true, stdio: 'ignore' });
  p.on('error', e => console.log('spawn error:', e.message));
  p.unref();
  console.log('chrome pid', p.pid, 'port', PORT, '(127.0.0.1 only; close with: node src/browser/stop.js)');
})();
