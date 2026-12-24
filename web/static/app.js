// no framework: three tiny behaviours, loaded as an external file (CSP: script-src 'self')
document.addEventListener('change', e => {
  const t = e.target;
  if (t.matches('[data-autosubmit]')) t.form.submit();
  if (t.matches('[data-goto]')) location.href = t.dataset.goto.replace('__Y__', t.value);
});
document.addEventListener('click', e => {
  const c = e.target.closest('[data-copy]');
  if (c) {
    const el = document.getElementById(c.dataset.copy);
    el.select();
    (navigator.clipboard ? navigator.clipboard.writeText(el.value) : Promise.resolve(document.execCommand('copy')))
      .then(() => { const o = c.textContent; c.textContent = 'Zkopírováno'; setTimeout(() => c.textContent = o, 1500); });
  }
  const d = e.target.closest('[data-confirm]');
  if (d && !confirm(d.dataset.confirm)) e.preventDefault();
});

// date steppers (+/- 1 week) and "select all" for a group of checkboxes
document.addEventListener('click', e => {
  const st = e.target.closest('[data-step]');
  if (st && st.dataset.target) {
    const inp = document.getElementById(st.dataset.target);
    if (!inp.value) { if (st.dataset.from) inp.value = st.dataset.from; else return; }
    const d = new Date(inp.value + 'T12:00:00');
    d.setDate(d.getDate() + parseInt(st.dataset.step, 10));
    inp.value = d.toISOString().slice(0, 10);
    inp.dispatchEvent(new Event('input', { bubbles: true }));
  }
});
document.addEventListener('change', e => {
  const t = e.target;
  if (t.matches('[data-checkall]')) {
    document.querySelectorAll('[data-group="' + t.dataset.checkall + '"]').forEach(c => { c.checked = t.checked; });
  }
});

// theme toggle: auto -> light -> dark -> auto
(function () {
  const btn = document.getElementById('theme-toggle');
  if (!btn) return;
  const label = () => { const t = localStorage.getItem('theme'); btn.textContent = t === 'dark' ? 'Tmavý' : t === 'light' ? 'Světlý' : 'Auto'; };
  label();
  btn.addEventListener('click', () => {
    const cur = localStorage.getItem('theme'); const next = cur === 'light' ? 'dark' : cur === 'dark' ? null : 'light';
    if (next) localStorage.setItem('theme', next); else localStorage.removeItem('theme');
    if (next) document.documentElement.setAttribute('data-theme', next); else document.documentElement.removeAttribute('data-theme');
    label();
  });
})();
// zoom of the calendar grid
document.addEventListener('change', e => {
  if (e.target.matches('[data-zoom]')) {
    const z = parseFloat(e.target.value);
    localStorage.setItem('zoom', z); document.documentElement.style.setProperty('--zoom', z);
  }
});
document.addEventListener('DOMContentLoaded', () => {
  const sel = document.querySelector('[data-zoom]');
  if (sel) { const z = parseFloat(localStorage.getItem('zoom')) || 1.25; [...sel.options].forEach(o => { o.selected = Math.abs(parseFloat(o.value) - z) < 0.01; }); }
});

// collapsible groups in the lists; remembered in this browser
(function () {
  const groups = [...document.querySelectorAll('.grp')];
  if (!groups.length) return;
  let closed; try { closed = new Set(JSON.parse(localStorage.getItem('closedGroups') || '[]')); } catch (e) { closed = new Set(); }
  const set = (g, shut) => {
    g.classList.toggle('closed', shut);
    g.querySelector('.grpbtn').setAttribute('aria-expanded', String(!shut));
    if (shut) closed.add(g.dataset.grp); else closed.delete(g.dataset.grp);
  };
  const save = () => localStorage.setItem('closedGroups', JSON.stringify([...closed]));
  groups.forEach(g => set(g, closed.has(g.dataset.grp)));
  // the browser cannot point at a wrong value inside a folded group, so unfold it
  document.addEventListener('invalid', e => { const g = e.target.closest('.grp.closed'); if (g) set(g, false); }, true);
  document.addEventListener('click', e => {
    const b = e.target.closest('.grpbtn'), all = e.target.closest('[data-fold]'), jump = e.target.closest('.jump a');
    if (b) { const g = b.closest('.grp'); set(g, !g.classList.contains('closed')); save(); }
    if (all) { groups.forEach(g => set(g, all.dataset.fold === 'close')); save(); }
    if (jump) { const g = document.getElementById(jump.hash.slice(1)); if (g && g.classList.contains('grp')) { set(g, false); save(); } }
  });
})();

// rollover: a competition that follows another one moves with it, until its own date is set by hand
(function () {
  const followers = [...document.querySelectorAll('[data-anchor]')];
  if (!followers.length) return;
  let busy = new Set();
  document.addEventListener('input', e => {
    const src = e.target;
    if (src.type !== 'date') return;
    if (src.dataset.anchor && !busy.size) src.dataset.byHand = src.value ? '1' : '';
    if (busy.has(src.id)) return;
    busy.add(src.id);
    followers.filter(f => f.dataset.anchor === src.id && !f.dataset.byHand && !busy.has(f.id)).forEach(f => {
      if (src.value) { const d = new Date(src.value + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + parseInt(f.dataset.shift, 10)); f.value = d.toISOString().slice(0, 10); } else f.value = '';
      f.dispatchEvent(new Event('input', { bubbles: true }));
    });
    busy.delete(src.id);
  });
})();

// series rules: show only the fields the chosen rule uses
document.querySelectorAll('form.rule').forEach(f => {
  const sel = f.querySelector('[name=rule]');
  const upd = () => f.querySelectorAll('[class^=for-]').forEach(s => s.classList.toggle('off', !s.classList.contains('for-' + sel.value)));
  sel.addEventListener('change', upd); upd();
});
