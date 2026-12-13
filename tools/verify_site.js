/* Smoke-test the generated mirror before replacing GitHub Pages. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = new URL(process.argv[2] || 'http://localhost:8001');
const base = new URL(process.env.ARTCRAFT_SITE || 'https://artcraft.labtoso.de').pathname.replace(/\/$/, '');
const out = path.join(process.argv[3] || '_site', base);
const feed = JSON.parse(fs.readFileSync(path.join(out, 'release_info.json'), 'utf8'));
const entries = fs.readdirSync(path.join(out, 'apps'), {withFileTypes: true})
  .filter(e => e.isDirectory() && fs.existsSync(path.join(out, 'apps', e.name, 'index.html')))
  .map(e => e.name);
const local = route => new URL(base + route, root).href;

(async () => {
  const options = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
    ? {executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE} : {};
  const browser = await chromium.launch(options);
  try {
    assert(Object.keys(feed.release_info.apps).length > 1, 'release feed is incomplete');
    for (const id of Object.keys(feed.release_info.apps).filter(id => id !== 'artcraft-launcher')) {
      assert(entries.includes(id), 'published app has no page: ' + id);
    }
    for (const width of [1440, 390]) {
      const page = await browser.newPage({viewport: {width, height: 900}, locale: 'en-US'});
      for (const route of ['/', '/apps/', '/download/', ...entries.map(id => '/apps/' + id + '/')]) {
        const response = await page.goto(local(route), {waitUntil:'domcontentloaded'});
        assert(response?.ok(), 'page unavailable: ' + route);
        await page.locator('footer a[href="https://labtoso.de/impressum"]').waitFor({state: 'visible', timeout: 10000});
        const forbidden = page.locator('a[href*="discord.gg"],a[href*="discord.com"],a[href*="app.getartcraft.com"]');
        assert.equal(await forbidden.filter({visible: true}).count(), 0, 'visible Discord/web app link: ' + route);
        if (route === '/apps/') {
          const cards = await page.locator('#lineup a[href]').evaluateAll(anchors => anchors
            .map(a => a.pathname.replace(/\/$/, '')));
          for (const id of entries) {
            assert(cards.includes(base + '/apps/' + id), 'desktop app page not in catalog: ' + id);
          }
        }
      }
      await page.close();
      console.log('Desktop-only mirror and Impressum verified at ' + width + 'px');
    }
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
