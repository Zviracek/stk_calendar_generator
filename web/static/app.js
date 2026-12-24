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
