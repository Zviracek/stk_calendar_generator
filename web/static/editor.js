// In-calendar editor (no framework, no build step). Server is the single source of truth:
// every action is one API call that returns the re-rendered grid; the page just swaps it in.
(() => {
  'use strict';
  const rootEl = document.getElementById('editor');
  const host = document.getElementById('grid-host');
  if (!rootEl || !host) return;
  const wrap = host.closest('.calwrap');
  const CSRF = rootEl.dataset.csrf;
  const view = JSON.parse(rootEl.dataset.view);
  const KINDS = JSON.parse(rootEl.dataset.kinds);
  const DEFKIND = JSON.parse(rootEl.dataset.defkind);
  const CATS = ['M', 'MU21', 'MU18', 'MU16', 'MU14', 'MU12', 'U10', 'U8', 'W', 'WU21', 'WU18', 'WU16', 'WU14', 'WU12', 'ost'];
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const CZ_WD = ['ne', 'po', 'út', 'st', 'čt', 'pá', 'so'];
  const czDate = iso => { const d = new Date(iso + 'T12:00:00'); return `${CZ_WD[d.getDay()]} ${d.getDate()}. ${d.getMonth() + 1}. ${d.getFullYear()}`; };

  const S = { on: false, sel: new Set(), busy: false, drawerId: null, scope: 'all', drag: null, band: null, popCtx: null, detail: null };

  // ------------------------------------------------------------------ plumbing
  let toastTimer = null;
  function toast(msg, kind) {
    const t = $('ed-toast'); t.textContent = msg; t.className = 'toast' + (kind === 'err' ? ' err' : ''); t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, kind === 'err' ? 6000 : 2200);
  }
  let statusTimer = null;
  function setStatus(msg) { const s = $('ed-status'); s.textContent = msg; clearTimeout(statusTimer); if (msg) statusTimer = setTimeout(() => { s.textContent = ''; }, 2500); }

  async function api(method, url, body) {
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF }, body: body === undefined ? undefined : JSON.stringify(body), credentials: 'same-origin' });
    let data; try { data = await r.json(); } catch (e) { data = { ok: false, error: `Server neodpověděl správně (${r.status}).` }; }
    if (!r.ok || data.ok === false) throw new Error(data.error || data.detail || `Chyba ${r.status}`);
    return data;
  }

  async function act(url, body, method) {
    if (S.busy) return null;
    S.busy = true; setStatus('Ukládám…');
    try {
      const data = await api(method || 'POST', url, Object.assign({ view }, body || {}));
      applyView(data.view);
      if (data.select) setSelection(data.select);
      setStatus(data.message || 'Uloženo');
      if (S.drawerId) await refreshDrawer();
      return data;
    } catch (e) {
      toast(e.message, 'err'); setStatus('');
      try { const d = await api('POST', '/api/view', { view }); applyView(d.view); if (S.drawerId) await refreshDrawer(); } catch (e2) { /* ignore */ }
      return null;
    } finally { S.busy = false; }
  }

  function applyView(v) {
    host.innerHTML = v.grid + v.pending + v.legend;
    const wc = $('warn-count'); wc.textContent = v.warns.length; wc.classList.toggle('warn', v.warns.length > 0);
    $('warn-list').innerHTML = v.warns.map(w => `<li>${esc(w.message)}</li>`).join('');
    $('info-list').innerHTML = v.infos.map(w => `<li class="muted">${esc(w.message)}</li>`).join('');
    $('warn-h').hidden = !v.warns.length; $('warn-none').hidden = v.warns.length > 0; $('info-h').hidden = !v.infos.length;
    $('event-count').textContent = v.event_count;
    const u = $('ed-undo'), r = $('ed-redo');
    u.disabled = !v.can_undo; u.title = v.can_undo ? 'Vrátit: ' + v.undo_label : '';
    r.disabled = !v.can_redo; r.title = v.can_redo ? 'Znovu: ' + v.redo_label : '';
    paintSelection(true);
  }

  // ------------------------------------------------------------------ selection
  function setSelection(ids) { S.sel = new Set(ids); paintSelection(false); }
  function paintSelection(prune) {
    const present = new Set([...host.querySelectorAll('.ev')].map(e => +e.dataset.ev));
    if (prune) for (const id of [...S.sel]) if (!present.has(id)) S.sel.delete(id);
    host.querySelectorAll('.ev').forEach(e => e.classList.toggle('selected', S.sel.has(+e.dataset.ev)));
    const n = S.sel.size;
    $('ed-sel').textContent = n > 1 ? `Vybráno: ${n}` : '';
    $('ed-bulk').hidden = n < 2;
    if (n > 1) fillBulkValue();
  }

  // ------------------------------------------------------------------ edit mode
  $('ed-toggle').addEventListener('change', e => {
    S.on = e.target.checked;
    wrap.classList.toggle('editing', S.on);
    $('edtools').hidden = !S.on; $('edhelp').hidden = !S.on;
    if (!S.on) { closePop(); closeDrawer(); setSelection([]); }
  });
  $('ed-scope').addEventListener('change', e => { S.scope = e.target.value; if (S.detail) renderCatsBlock(S.detail); });
  $('ed-undo').addEventListener('click', () => act('/api/undo'));
  $('ed-redo').addEventListener('click', () => act('/api/redo'));
  const scopeCal = () => (S.scope === 'cal' ? view.cal : null);

  // ------------------------------------------------------------------ bulk
  function fillBulkValue() {
    const a = $('bulk-action').value, v = $('bulk-value');
    const keep = v.value;
    if (a === 'add_cat' || a === 'remove_cat') v.innerHTML = CATS.map(c => `<option>${c}</option>`).join('');
    else if (a === 'kind') v.innerHTML = Object.entries(KINDS).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join('');
    else v.innerHTML = '';
    v.hidden = !v.innerHTML; if (keep) v.value = keep;
  }
  $('bulk-action').addEventListener('change', fillBulkValue);
  $('bulk-apply').addEventListener('click', () => {
    const a = $('bulk-action').value, ids = [...S.sel];
    if (a === 'delete' && !confirm(`Smazat ${ids.length} vybraných soutěží? Půjde to vrátit tlačítkem Zpět.`)) return;
    act('/api/bulk', { ids, action: a, value: $('bulk-value').value || null, calendar: scopeCal() });
  });

  // ------------------------------------------------------------------ chip buttons (x, +)
  function neighbourCell(td, dir) {
    let s = dir < 0 ? td.previousElementSibling : td.nextElementSibling;
    while (s && (!s.dataset.pos || s.dataset.cat === td.dataset.cat)) s = dir < 0 ? s.previousElementSibling : s.nextElementSibling;
    return s;
  }
  host.addEventListener('click', e => {
    const b = e.target.closest('button[data-act]');
    if (!b || !S.on) return;
    e.stopPropagation();
    const chip = b.closest('.ev'), id = +chip.dataset.ev, td = chip.closest('td');
    if (b.dataset.act === 'rm') {
      act(`/api/events/${id}/cats`, { calendar: scopeCal(), remove: chip.dataset.colcats.split(',') });
    } else {
      const nb = neighbourCell(td, b.dataset.act === 'addl' ? -1 : 1);
      if (!nb) { toast('Na této straně už není další kategorie.', 'err'); return; }
      act(`/api/events/${id}/cats`, { calendar: scopeCal(), add: [{ cat: nb.dataset.cat, level: nb.dataset.level || null }] });
    }
  });

  // ------------------------------------------------------------------ pointer: drag a chip / rubber-band empty cells
  host.addEventListener('pointerdown', e => {
    if (!S.on || e.button !== 0 || e.target.closest('button')) return;
    const chip = e.target.closest('.ev');
    if (chip) {
      S.drag = { chip, id: +chip.dataset.ev, x: e.clientX, y: e.clientY, started: false, modifier: e.shiftKey || e.ctrlKey || e.metaKey, ghost: null, row: null, cell: null };
      e.preventDefault(); return;
    }
    const td = e.target.closest('td.e');
    if (td) { S.band = { row: td.parentElement, start: td, cells: [td] }; paintBand(); e.preventDefault(); }
  });

  function elementsUnder(x, y) { const el = document.elementFromPoint(x, y); return { row: el && el.closest('tr[data-sat]'), cell: el && el.closest('td[data-pos]') }; }

  document.addEventListener('pointermove', e => {
    const d = S.drag;
    if (d) {
      if (!d.started && Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5) {
        d.started = true; d.chip.classList.add('dragging');
        d.ghost = document.createElement('div'); d.ghost.className = 'drag-ghost'; d.ghost.textContent = d.chip.querySelector('.t').textContent; document.body.appendChild(d.ghost);
      }
      if (d.started) {
        d.ghost.style.left = (e.clientX + 12) + 'px'; d.ghost.style.top = (e.clientY + 12) + 'px';
        host.querySelectorAll('.droprow').forEach(r => r.classList.remove('droprow'));
        host.querySelectorAll('.dropcell').forEach(r => r.classList.remove('dropcell'));
        const { row, cell } = elementsUnder(e.clientX, e.clientY);
        d.row = row; d.cell = null;
        const src = d.chip.closest('td');
        if (cell && row === src.parentElement && src.dataset.level && cell.dataset.level && cell.dataset.level !== src.dataset.level
            && src.dataset.cats.split(',').some(c => cell.dataset.cats.split(',').includes(c))) { d.cell = cell; cell.classList.add('dropcell'); }
        else if (row && row !== src.parentElement) row.classList.add('droprow');
        d.ghost.textContent = (d.cell ? '↔ ' : (e.altKey || e.ctrlKey) && row && row !== src.parentElement ? '⧉ ' : '') + d.chip.querySelector('.t').textContent;
      }
      return;
    }
    if (S.band) {
      const { row, cell } = elementsUnder(e.clientX, e.clientY);
      if (row === S.band.row && cell) {
        const tds = [...S.band.row.querySelectorAll('td[data-pos]')], a = tds.indexOf(S.band.start), b = tds.indexOf(cell);
        S.band.cells = tds.slice(Math.min(a, b), Math.max(a, b) + 1);
        paintBand();
      }
    }
  });

  function paintBand() {
    host.querySelectorAll('td.sel').forEach(c => c.classList.remove('sel'));
    if (S.band) S.band.cells.forEach(c => c.classList.add('sel'));
  }

  document.addEventListener('pointerup', e => {
    const d = S.drag;
    if (d) {
      S.drag = null;
      d.chip.classList.remove('dragging'); if (d.ghost) d.ghost.remove();
      host.querySelectorAll('.droprow').forEach(r => r.classList.remove('droprow'));
      host.querySelectorAll('.dropcell').forEach(r => r.classList.remove('dropcell'));
      if (d.started) {
        const src = d.chip.closest('td');
        if (d.cell) act(`/api/events/${d.id}/level`, { calendar: view.cal, cats: d.chip.dataset.colcats.split(','), level: d.cell.dataset.level });
        else if (d.row && d.row !== src.parentElement) act(`/api/events/${d.id}/move`, { saturday: d.row.dataset.sat, duplicate: e.altKey || e.ctrlKey });
        return;
      }
      // a click on a chip
      if (d.modifier) {
        if (S.sel.has(d.id)) S.sel.delete(d.id); else S.sel.add(d.id);
        paintSelection(false);
        if (S.sel.size === 1) openDrawer([...S.sel][0]); else closeDrawer();
      } else { setSelection([d.id]); openDrawer(d.id); }
      return;
    }
    if (S.band) {
      const cells = S.band.cells; S.band = null; paintBand();
      closeDrawer(); setSelection([]);
      openPop(cells);
    }
  });

  // ------------------------------------------------------------------ add popover
  function closePop() { const p = $('addpop'); p.hidden = true; p.innerHTML = ''; S.popCtx = null; host.querySelectorAll('td.sel').forEach(c => c.classList.remove('sel')); }
  function openPop(cells) {
    const row = cells[0].parentElement, cats = [...new Set(cells.map(c => c.dataset.cat))], level = cells[0].dataset.level || '';
    S.popCtx = { saturday: row.dataset.sat, cats, level };
    cells.forEach(c => c.classList.add('sel'));
    const p = $('addpop');
    p.innerHTML = `<div class="muted" style="font-size:13px">Víkend ${esc(czDate(row.dataset.sat))}</div>
      <label for="pp-name">Název soutěže</label><input id="pp-name" type="text" maxlength="300" autocomplete="off">
      <label for="pp-kind">Druh</label><select id="pp-kind">${Object.entries(KINDS).map(([k, n]) => `<option value="${k}" ${k === (DEFKIND[level] || DEFKIND['']) ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
      <label for="pp-status">Stav</label><select id="pp-status"><option value="confirmed">potvrzeno</option><option value="tentative">nepotvrzeno (šedě)</option></select>
      <div class="pop-cats">${cats.map(c => `<span class="chip">${esc(c)}</span>`).join('')}</div>
      <div class="pop-actions"><button type="button" id="pp-ok">Přidat</button><button type="button" class="ghost" id="pp-cancel">Zrušit</button></div>`;
    p.hidden = false;
    const r = cells[cells.length - 1].getBoundingClientRect(), pw = 290, ph = p.offsetHeight;
    let left = Math.min(Math.max(8, r.left), window.innerWidth - pw - 12), top = r.bottom + 6;
    if (top + ph > window.innerHeight - 8) top = Math.max(8, r.top - ph - 6);
    p.style.left = left + 'px'; p.style.top = top + 'px'; p.style.position = 'fixed';
    $('pp-name').focus();
  }
  document.addEventListener('click', e => {
    if (e.target.id === 'pp-cancel') closePop();
    if (e.target.id === 'pp-ok') submitPop();
  });
  document.addEventListener('keydown', e => {
    if (!$('addpop').hidden && e.target.id === 'pp-name' && e.key === 'Enter') { e.preventDefault(); submitPop(); }
  });
  document.addEventListener('pointerdown', e => { if (!$('addpop').hidden && !e.target.closest('#addpop') && !e.target.closest('td.e')) closePop(); });
  async function submitPop() {
    const c = S.popCtx; if (!c) return;
    const name = $('pp-name').value.trim();
    if (!name) { $('pp-name').focus(); toast('Napište název soutěže.', 'err'); return; }
    const body = { saturday: c.saturday, cats: c.cats, name, kind: $('pp-kind').value, status: $('pp-status').value, level: c.level || null };
    closePop();
    const data = await act('/api/events', body);
    if (data && data.select && data.select.length) openDrawer(data.select[0]);
  }

  // ------------------------------------------------------------------ side drawer (autosave)
  const drawer = $('drawer');
  function closeDrawer() { S.drawerId = null; S.detail = null; drawer.hidden = true; drawer.innerHTML = ''; document.body.classList.remove('drawer-open'); }
  async function openDrawer(id) {
    S.drawerId = id;
    try { const d = await api('GET', `/api/events/${id}`); S.detail = d; renderDrawer(d); }
    catch (e) { toast(e.message, 'err'); closeDrawer(); }
  }
  async function refreshDrawer() {
    if (!S.drawerId) return;
    try { const d = await api('GET', `/api/events/${S.drawerId}`); S.detail = d; fillDrawer(d); }
    catch (e) { closeDrawer(); }
  }

  function catsOfScope(d) {
    if (S.scope === 'cal') { const c = d.event.calendars.find(x => x.key === view.cal); return new Set(c ? c.parts.flatMap(p => p.cats) : []); }
    return new Set(d.event.cats);
  }
  function renderCatsBlock(d) {
    const on = catsOfScope(d);
    $('dw-cats').innerHTML = d.cats_layout.map(g => `<div class="muted" style="font-size:13px">${esc(g.label)}</div><div class="catrow">${g.cats.map(c =>
      `<label><input type="checkbox" data-cat="${c}" ${on.has(c) ? 'checked' : ''}><span>${c}</span></label>`).join('')}</div>`).join('') +
      `<p class="field-hint">${S.scope === 'cal' ? 'Změna platí jen v tomto kalendáři (vlastní nastavení).' : 'Změna platí ve všech kalendářích.'}</p>`;
  }
  function renderCals(d) {
    $('dw-cals').innerHTML = d.event.calendars.map(c => {
      const parts = c.parts.map(p => `<span class="muted" style="font-size:13px"><span class="sw" style="background:${esc(p.style_bg)}"></span>${esc(p.style_label)}: ${esc(p.cats.join(', '))}</span>` +
        (c.levelled ? ` <select data-lvl="${c.key}" data-cats="${esc(p.cats.join(','))}" aria-label="Sloupec ${esc(c.name)}"><option value="domestic" ${p.level === 'domestic' ? 'selected' : ''}>ČSJU</option><option value="european" ${p.level === 'european' ? 'selected' : ''}>IJF/EJU</option></select>` : '')).join('<br>');
      return `<div class="dw-calrow"><b>${esc(c.name)}</b><span>${c.shown ? parts : '<span class="muted">skryto</span>'}</span>${c.custom ? `<span class="tag">vlastní</span> <button type="button" class="link" data-reset="${c.key}">Obnovit výchozí</button>` : ''}</div>`;
    }).join('');
  }
  function renderDrawer(d) {
    const e = d.event;
    document.body.classList.add('drawer-open'); drawer.hidden = false;
    drawer.innerHTML = `<button type="button" class="ghost sm dw-close" id="dw-close" aria-label="Zavřít">Zavřít</button>
      <h2 id="dw-title">Soutěž</h2><div class="muted" id="dw-sub"></div>
      <label for="dw-name">Název</label><input type="text" id="dw-name" maxlength="300" autocomplete="off">
      <div class="dw-row"><div><label for="dw-date">Začátek</label><input type="date" id="dw-date"></div>
        <div style="flex:0 0 auto"><button type="button" class="ghost sm" data-step="-7" aria-label="o týden dříve">−1 t.</button> <button type="button" class="ghost sm" data-step="7" aria-label="o týden později">+1 t.</button></div></div>
      <label for="dw-end">Konec <span class="muted">(vícedenní)</span></label><input type="date" id="dw-end">
      <div class="dw-row"><div><label for="dw-status">Stav</label><select id="dw-status">${d.statuses.map(s => `<option value="${s.value}">${esc(s.label)}</option>`).join('')}</select></div>
        <div><label for="dw-kind">Druh</label><select id="dw-kind">${d.kinds.map(k => `<option value="${k.value}">${esc(k.label)}</option>`).join('')}</select></div></div>
      <h3>Kategorie</h3><div id="dw-cats"></div>
      <h3>Štítky</h3><input type="text" id="dw-tags" list="dw-taglist" autocomplete="off"><datalist id="dw-taglist">${d.tag_options.map(t => `<option value="${esc(t)}">`).join('')}</datalist>
      <label class="inline" style="margin-top:10px"><input type="checkbox" id="dw-showdate"> Vždy vypsat datum v rohu</label>
      <h3>V kalendářích</h3><div id="dw-cals"></div>
      <h3>Série</h3><div id="dw-series" class="muted"></div>
      <label for="dw-note">Poznámka</label><textarea id="dw-note" rows="2"></textarea>
      <div class="dw-actions"><button type="button" class="ghost" id="dw-dup">Duplikovat</button><button type="button" class="ghost" id="dw-confirm">Potvrdit</button><button type="button" class="danger" id="dw-del">Smazat</button>
        <a class="btn ghost" id="dw-full" href="/events/${e.id}/edit">Všechna nastavení</a></div>`;
    fillDrawer(d, true);
  }
  function setIfIdle(el, val) { if (el && document.activeElement !== el) el.value = val; }
  function fillDrawer(d) {
    const e = d.event;
    if (!$('dw-name')) return;
    $('dw-title').textContent = e.name; $('dw-sub').textContent = e.date ? czDate(e.date) + (e.end_date ? ' – ' + czDate(e.end_date) : '') : 'bez termínu (sezóna ' + e.season + ')';
    setIfIdle($('dw-name'), e.name); setIfIdle($('dw-date'), e.date); setIfIdle($('dw-end'), e.end_date);
    setIfIdle($('dw-status'), e.status); setIfIdle($('dw-kind'), e.kind); setIfIdle($('dw-tags'), e.tags.join(', ')); setIfIdle($('dw-note'), e.note);
    $('dw-showdate').checked = e.show_date;
    $('dw-confirm').hidden = e.status !== 'tentative';
    $('dw-series').innerHTML = e.series ? `${esc(e.series.name)}, pravidlo: ${esc(e.series.rule)} <a href="/series?q=${encodeURIComponent(e.series.name)}">změnit</a>` : '–';
    renderCatsBlock(d); renderCals(d);
  }

  let nameTimer = null;
  const patch = changes => act(`/api/events/${S.drawerId}`, { changes }, 'PATCH');
  drawer.addEventListener('input', e => {
    if (e.target.id === 'dw-name') { clearTimeout(nameTimer); nameTimer = setTimeout(() => { const v = e.target.value.trim(); if (v) patch({ name: v }); }, 600); }
    if (e.target.id === 'dw-note') { clearTimeout(nameTimer); nameTimer = setTimeout(() => patch({ note: e.target.value }), 700); }
  });
  drawer.addEventListener('change', e => {
    const t = e.target;
    if (t.id === 'dw-date') patch({ date: t.value });
    else if (t.id === 'dw-end') patch({ end_date: t.value });
    else if (t.id === 'dw-status') patch({ status: t.value });
    else if (t.id === 'dw-kind') patch({ kind: t.value });
    else if (t.id === 'dw-tags') patch({ tags: t.value });
    else if (t.id === 'dw-showdate') patch({ show_date: t.checked });
    else if (t.dataset && t.dataset.cat) {
      const body = { calendar: scopeCal() };
      if (t.checked) body.add = [{ cat: t.dataset.cat }]; else body.remove = [t.dataset.cat];
      act(`/api/events/${S.drawerId}/cats`, body);
    } else if (t.dataset && t.dataset.lvl) act(`/api/events/${S.drawerId}/level`, { calendar: t.dataset.lvl, cats: t.dataset.cats.split(','), level: t.value });
  });
  drawer.addEventListener('click', e => {
    const t = e.target;
    if (t.id === 'dw-close') { closeDrawer(); setSelection([]); }
    else if (t.dataset && t.dataset.step) {
      const inp = $('dw-date'); if (!inp.value) return;
      const dd = new Date(inp.value + 'T12:00:00'); dd.setDate(dd.getDate() + parseInt(t.dataset.step, 10));
      inp.value = dd.toISOString().slice(0, 10); patch({ date: inp.value });
    } else if (t.dataset && t.dataset.reset) act(`/api/events/${S.drawerId}/reset`, { calendar: t.dataset.reset });
    else if (t.id === 'dw-dup') act(`/api/events/${S.drawerId}/duplicate`, {}).then(d => { if (d && d.select) openDrawer(d.select[0]); });
    else if (t.id === 'dw-confirm') act(`/api/events/${S.drawerId}/confirm`, {});
    else if (t.id === 'dw-del') { if (confirm('Smazat tuto soutěž? Půjde to vrátit tlačítkem Zpět.')) { const id = S.drawerId; closeDrawer(); act(`/api/events/${id}/delete`, {}); } }
  });

  // ------------------------------------------------------------------ keyboard
  document.addEventListener('keydown', e => {
    if (!S.on) return;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
    if ((e.ctrlKey || e.metaKey) && !typing && e.key.toLowerCase() === 'z') { e.preventDefault(); act(e.shiftKey ? '/api/redo' : '/api/undo'); }
    else if ((e.ctrlKey || e.metaKey) && !typing && e.key.toLowerCase() === 'y') { e.preventDefault(); act('/api/redo'); }
    else if (e.key === 'Escape') { closePop(); closeDrawer(); setSelection([]); }
    else if ((e.key === 'Delete' || e.key === 'Backspace') && !typing && S.sel.size) {
      e.preventDefault();
      if (confirm(`Smazat ${S.sel.size} vybraných soutěží? Půjde to vrátit tlačítkem Zpět.`)) { const ids = [...S.sel]; closeDrawer(); act('/api/bulk', { ids, action: 'delete' }); }
    }
  });

  window.__editor = { S, act, api, applyView };       // handy for debugging in the console
})();
