const { launch, login, BASE, OUT } = require('./lib');
const sleep = ms => new Promise(r => setTimeout(r, ms));
let fails = 0;
const ok = (cond, msg) => { console.log((cond ? 'PASS ' : 'FAIL ') + msg); if (!cond) fails++; };

(async () => {
  const b = await launch(); const p = await b.newPage();
  await p.setViewport({ width: 1600, height: 1100 });
  p.on('dialog', d => d.accept());
  p.on('pageerror', e => { console.log('PAGEERROR', (e.stack||e.message).split('\n').slice(0,4).join(' | ')); fails++; });
  p.on('console', m => { if (m.type() === 'error') console.log('CONSOLE', m.text()); });
  await login(p);

  const idle = async () => { await sleep(120); await p.waitForFunction(() => window.__editor && !window.__editor.S.busy, { timeout: 8000 }); await sleep(60); };
  const center = async (sel, noScroll) => { const h = await p.$(sel); if (!h) throw new Error('no element ' + sel); if (!noScroll) await h.evaluate(e => e.scrollIntoView({ block: 'center' })); const bb = await h.boundingBox(); return { x: bb.x + bb.width / 2, y: bb.y + bb.height / 2 }; };
  const cell = (sat, pos) => `tr[data-sat="${sat}"] td[data-pos="${pos}"]`;
  const chips = (sat, pos) => p.$$eval(`${cell(sat, pos)} .ev .t`, els => els.map(e => e.textContent.trim()));
  const click = async sel => { const c = await center(sel); await p.mouse.click(c.x, c.y); };
  const clickCell = async (sat, pos) => click(cell(sat, pos));
  const goto = async url => { await p.goto(BASE + url); await p.waitForSelector('#ed-toggle'); };
  const enableEdit = async () => { await p.click('#ed-toggle'); await p.waitForSelector('.calwrap.editing'); };
  const findChip = async (sat, pos, text) => { const sel = `${cell(sat, pos)} .ev`; const hs = await p.$$(sel); for (const h of hs) { if ((await h.evaluate(e => e.textContent)).includes(text)) return h; } return null; };
  const chipCenter = async (sat, pos, text) => { const h = await findChip(sat, pos, text); await h.evaluate(e => e.scrollIntoView({ block: 'center' })); const bb = await h.boundingBox(); return { x: bb.x + bb.width / 2, y: bb.y + bb.height / 2 }; };
  const evId = async (sat, pos, text) => (await findChip(sat, pos, text)).evaluate(e => +e.dataset.ev);
  const detail = id => p.evaluate(async id => (await (await fetch('/api/events/' + id)).json()).event, id);
  const drag = async (from, to, opts = {}) => {
    if (opts.alt) await p.keyboard.down('Alt');
    await p.mouse.move(from.x, from.y); await p.mouse.down(); await p.mouse.move(from.x + 12, from.y + 12, { steps: 3 }); await p.mouse.move(to.x, to.y, { steps: 8 }); await p.mouse.up();
    if (opts.alt) await p.keyboard.up('Alt');
    await idle();
  };

  // ---------------------------------------------------------------- KSJu
  await goto('/c/ksju/2026'); await enableEdit();
  ok(await p.$eval('#edtools', e => !e.hidden), 'edit mode shows the toolbar');

  // 1. click an empty cell -> popover -> Enter creates the event in that cell
  await clickCell('2026-08-08', 11);
  await p.waitForSelector('#addpop:not([hidden]) #pp-name');
  await p.type('#pp-name', 'Test turnaj'); await p.keyboard.press('Enter'); await idle();
  ok((await chips('2026-08-08', 11)).includes('Test turnaj'), 'click empty cell + type + Enter creates the chip in that cell (MU14)');
  ok(await p.$eval('#drawer', e => !e.hidden), 'drawer opens for the new event');
  const tid = await evId('2026-08-08', 11, 'Test turnaj');
  let d = await detail(tid); ok(d.cats.join() === 'MU14' && d.kind === 'PK' && d.date === '2026-08-08', 'new event has the clicked category, default kind PK and the row date');

  // 2. rubber-band over three cells -> one event with three categories
  const a = await center(cell('2026-08-15', 3)), z = await center(cell('2026-08-15', 5));
  await p.mouse.move(a.x, a.y); await p.mouse.down(); await p.mouse.move(z.x, z.y, { steps: 6 }); await p.mouse.up();
  await p.waitForSelector('#addpop:not([hidden]) #pp-name');
  ok((await p.$$eval('#addpop .pop-cats .chip', e => e.map(x => x.textContent))).join() === 'M,W,MU21', 'rubber-band selects three categories');
  await p.type('#pp-name', 'Pás'); await p.keyboard.press('Enter'); await idle();
  ok((await chips('2026-08-15', 3)).length + (await chips('2026-08-15', 4)).length + (await chips('2026-08-15', 5)).length === 3, 'event appears in all three columns');
  const pid = await evId('2026-08-15', 3, 'Pás');

  // 3. drawer: +1 week moves the chip to the next row; name autosaves
  await clickCell('2026-08-15', 99).catch(() => {});                               // (no such cell: ignore)
  const c1 = await chipCenter('2026-08-08', 11, 'Test turnaj'); await p.mouse.click(c1.x, c1.y); await p.waitForSelector('#dw-name'); await idle();
  await p.click('#drawer [data-step="7"]'); await idle();
  ok((await chips('2026-08-15', 11)).includes('Test turnaj') && !(await chips('2026-08-08', 11)).length, 'drawer +1 týden moves the event to the next weekend');
  await p.click('#dw-name', { clickCount: 3 }); await p.keyboard.type('Jarní turnaj'); await sleep(900); await idle();
  ok((await chips('2026-08-15', 11)).includes('Jarní turnaj'), 'name typed in the drawer autosaves into the grid');
  await p.select('#dw-status', 'tentative'); await idle();
  ok(await p.$eval(cell('2026-08-15', 11) + ' .ev', e => e.classList.contains('tent')), 'status tentative -> grey chip');

  // 4. drag a chip to another row = move; Alt-drag = copy
  await p.keyboard.press('Escape');
  let from = await chipCenter('2026-08-15', 11, 'Jarní turnaj'), to = await center(cell('2026-08-29', 11), true);
  await drag(from, to);
  ok((await chips('2026-08-29', 11)).includes('Jarní turnaj') && !(await chips('2026-08-15', 11)).includes('Jarní turnaj'), 'dragging a chip to another weekend row moves it');
  from = await chipCenter('2026-08-29', 11, 'Jarní turnaj'); to = await center(cell('2026-09-12', 11), true);
  await drag(from, to, { alt: true });
  ok((await chips('2026-09-12', 11)).includes('Jarní turnaj') && (await chips('2026-08-29', 11)).includes('Jarní turnaj'), 'Alt-drag copies the event to the other weekend');

  // 5. x removes the category everywhere; + adds the neighbouring category back
  let hov = await chipCenter('2026-08-15', 5, 'Pás'); await p.mouse.move(hov.x, hov.y); await sleep(100);
  await p.click(`${cell('2026-08-15', 5)} .ev .x`); await idle();
  ok(!(await chips('2026-08-15', 5)).length && (await chips('2026-08-15', 3)).length === 1, '× removes that category (scope: all calendars)');
  d = await detail(pid); ok(d.cats.join() === 'M,W', 'the event itself lost MU21');
  hov = await chipCenter('2026-08-15', 4, 'Pás'); await p.mouse.move(hov.x, hov.y); await sleep(100);
  await p.click(`${cell('2026-08-15', 4)} .ev .pr`); await idle();
  ok((await chips('2026-08-15', 5)).includes('Pás'), '+ on the right adds the neighbouring category (MU21)');

  // 6. only in this calendar -> override, other calendars unchanged
  await p.select('#ed-scope', 'cal');
  hov = await chipCenter('2026-08-15', 3, 'Pás'); await p.mouse.move(hov.x, hov.y); await sleep(100);
  await p.click(`${cell('2026-08-15', 3)} .ev .x`); await idle();
  d = await detail(pid);
  ok(d.cats.join() === 'M,W,MU21' && d.calendars.find(c => c.key === 'ksju').custom === true, 'scope "jen v tomto kalendáři" keeps the event and creates a KSJu-only override');
  await p.select('#ed-scope', 'all');

  // 7. multi-select (Ctrl-click) + bulk action
  const c2 = await chipCenter('2026-08-15', 4, 'Pás');
  await p.mouse.click(c2.x, c2.y); await sleep(500); await p.waitForSelector('#dw-name', { timeout: 4000 });
  const c3 = await chipCenter('2026-08-29', 11, 'Jarní turnaj'); await p.keyboard.down('Control'); await p.mouse.click(c3.x, c3.y); await p.keyboard.up('Control'); await sleep(200);
  ok(await p.$eval('#ed-bulk', e => !e.hidden) && await p.$eval('#drawer', e => e.hidden), 'two selected chips show the bulk bar and hide the drawer');
  await p.select('#bulk-action', 'add_cat'); await p.select('#bulk-value', 'U10'); await p.click('#bulk-apply'); await idle();
  ok((await detail(pid)).cats.includes('U10') && (await detail(await evId('2026-08-29', 11, 'Jarní turnaj'))).cats.includes('U10'), 'bulk "přidat kategorii U10" applied to both');

  // 8. undo / redo (the bulk change is ONE step)
  await p.keyboard.press('Escape');
  await p.keyboard.down('Control'); await p.keyboard.press('z'); await p.keyboard.up('Control'); await idle();
  ok(!(await detail(pid)).cats.includes('U10'), 'Ctrl+Z undoes the whole bulk change at once');
  await p.keyboard.down('Control'); await p.keyboard.down('Shift'); await p.keyboard.press('z'); await p.keyboard.up('Shift'); await p.keyboard.up('Control'); await idle();
  ok((await detail(pid)).cats.includes('U10'), 'Ctrl+Shift+Z redoes it');
  ok(await p.$eval('#ed-undo', e => !e.disabled) && await p.$eval('#ed-redo', e => e.disabled), 'undo enabled, redo disabled after a redo');

  // 9. delete from the drawer, then undo
  const c4 = await chipCenter('2026-09-12', 11, 'Jarní turnaj'); await p.mouse.click(c4.x, c4.y); await p.waitForSelector('#dw-del'); await idle();
  await p.click('#dw-del'); await idle();
  ok(!(await chips('2026-09-12', 11)).length, 'delete from the drawer removes the chip');
  await p.click('#ed-undo'); await idle();
  ok((await chips('2026-09-12', 11)).includes('Jarní turnaj'), 'undo brings the deleted event back');

  await p.screenshot({ path: OUT + '/editor_ksju.png' });

  // ---------------------------------------------------------------- ČSJU: level switch by dragging between sub-columns
  await goto('/c/csju/2026'); await enableEdit();
  ok((await chips('2026-02-07', 3)).includes('ČP Praha') && !(await chips('2026-02-07', 4)).length, 'ČSJU: ČP Praha (M) starts in the domestic sub-column');
  from = await chipCenter('2026-02-07', 3, 'ČP Praha'); to = await center(cell('2026-02-07', 4), true);
  await drag(from, to);
  ok((await chips('2026-02-07', 4)).includes('ČP Praha') && !(await chips('2026-02-07', 3)).length && (await chips('2026-02-07', 5)).includes('ČP Praha'),
     'dragging M into the IJF/EJU sub-column switches only that category; W stays domestic');
  const cp = await evId('2026-02-07', 4, 'ČP Praha');
  const cd = await detail(cp); ok(cd.calendars.find(c => c.key === 'csju').custom === true && cd.calendars.find(c => c.key === 'ksju').custom === false, 'level switch is a ČSJU-only override');
  from = await chipCenter('2026-02-07', 4, 'ČP Praha'); to = await center(cell('2026-02-07', 3), true);
  await drag(from, to);
  ok((await chips('2026-02-07', 3)).includes('ČP Praha') && (await detail(cp)).calendars.find(c => c.key === 'csju').custom === false, 'dragging back removes the override again');

  // ---------------------------------------------------------------- JCPL: merged cells still editable
  await goto('/c/jcpl/2026'); await enableEdit();
  const merged = await p.$$eval('tr[data-sat="2026-05-16"] td.c[colspan]', e => e.map(x => x.getAttribute('colspan')));
  ok(merged.some(c => +c > 3), 'JCPL: a merged multi-column chip is rendered (Nečtiny)');
  const nid = await p.$eval('tr[data-sat="2026-05-16"] td.c[colspan] .ev', e => +e.dataset.ev);
  await p.click('tr[data-sat="2026-05-16"] td.c[colspan] .ev').catch(() => {});
  await p.waitForSelector('#dw-name'); await idle();
  ok((await p.$eval('#dw-name', e => e.value)).startsWith('Nečtiny') && (await detail(nid)).end_date === '2026-05-17', 'drawer opens for a merged chip and shows the date range');

  await p.screenshot({ path: OUT + '/editor_jcpl.png' });
  await b.close();
  console.log(fails ? `\n${fails} FAILED` : '\nALL PASSED'); process.exit(fails ? 1 : 0);
})().catch(e => { console.error('ERR', e.stack || e.message); process.exit(1); });
