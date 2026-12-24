const { launch, login, BASE, OUT } = require('./lib');
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  for (const scheme of ['dark', 'light']) {
    const b = await launch(); const p = await b.newPage(); await p.setViewport({ width: 1500, height: 960 });
    await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: scheme }]);
    p.on('dialog', d => d.accept());
    await login(p); await p.goto(BASE + '/c/csju/2026'); await p.waitForSelector('#ed-toggle'); await p.click('#ed-toggle'); await sleep(200);
    // drawer for ČP Ostrava (shared U14/U16 column, tentative-free)
    const sel = 'tr[data-sat="2026-03-21"] td[data-pos="3"] .ev';
    await p.$eval(sel, e => e.scrollIntoView({ block: 'center' }));
    const bb = await (await p.$(sel)).boundingBox(); await p.mouse.click(bb.x + bb.width / 2, bb.y + bb.height / 2);
    await p.waitForSelector('#dw-name'); await sleep(500);
    await p.screenshot({ path: `${OUT}/vis_drawer_${scheme}.png` });
    if (scheme === 'dark') {
      // add popover on an empty cell + selection of two chips (bulk bar)
      await p.keyboard.press('Escape');
      const e = await (await p.$('tr[data-sat="2026-04-04"] td[data-pos="9"]')).boundingBox();
      await p.mouse.click(e.x + e.width / 2, e.y + e.height / 2); await p.waitForSelector('#pp-name'); await p.type('#pp-name', 'Nový turnaj'); await sleep(200);
      await p.screenshot({ path: `${OUT}/vis_pop_${scheme}.png` });
    }
    await b.close();
  }
})().catch(e => { console.error('ERR', e.stack || e.message); process.exit(1); });
