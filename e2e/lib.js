// Shared helpers for the browser tests. Browser: $CHROME_PATH, else puppeteer's own, else @sparticuz/chromium.
const puppeteer = require('puppeteer-core');
const path = require('path');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8780';
const OUT = process.env.OUT || path.join(__dirname, 'out');
fs.mkdirSync(OUT, { recursive: true });
async function launch() {
  let exe = process.env.CHROME_PATH, args = ['--no-sandbox', '--font-render-hinting=none'];
  if (!exe) { try { const c = require('@sparticuz/chromium'); exe = await c.executablePath(); args = [...c.args, ...args]; } catch (e) { /* fall through */ } }
  if (!exe) throw new Error('No browser: set CHROME_PATH=/path/to/chrome (or npm i @sparticuz/chromium).');
  return puppeteer.launch({ executablePath: exe, args, headless: 'shell' });
}
async function login(page) {
  await page.goto(BASE + '/login');
  if (!page.url().includes('/login')) return;
  await page.type('#u', 'admin'); await page.type('#p', 'admin-password-1');
  await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);
}
module.exports = { launch, login, BASE, OUT };
