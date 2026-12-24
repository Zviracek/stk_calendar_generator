// Calendar settings: add / remove / reorder rows, and a live preview that saves nothing.
(function () {
  const form = document.getElementById('calform'), pv = document.getElementById('pv'), status = document.getElementById('pv-status');
  if (!form) return;
  let timer = null, run = 0, dirty = false;
  const changed = () => { dirty = true; if (!pv.hidden) { clearTimeout(timer); timer = setTimeout(preview, 500); } };
  form.addEventListener('input', changed);
  form.addEventListener('change', changed);
  form.addEventListener('submit', e => { if (!(e.submitter && e.submitter.formTarget === '_blank')) dirty = false; });
  window.addEventListener('beforeunload', e => { if (dirty) e.preventDefault(); });
  form.addEventListener('click', e => {
    const add = e.target.closest('[data-add]'), row = e.target.closest('[data-row]');
    if (add) {
      const body = document.getElementById('rows-' + add.dataset.add);
      body.append(document.getElementById('tpl-' + add.dataset.add).content.cloneNode(true));
      body.lastElementChild.querySelector('input:not([type=hidden]),textarea').focus();
      changed();
    }
    if (row) {
      const tr = row.closest('tr'), how = row.dataset.row;
      if (how === 'del') tr.remove();
      else if (how === 'up' && tr.previousElementSibling) tr.previousElementSibling.before(tr);
      else if (how === 'down' && tr.nextElementSibling) tr.nextElementSibling.after(tr);
      if (how !== 'del') row.focus();
      changed();
    }
  });
  async function preview() {
    const mine = ++run;
    status.textContent = 'Připravuji náhled…';
    try {
      const r = await (await fetch(form.dataset.preview, { method: 'POST', body: new FormData(form) })).json();
      if (mine !== run) return;
      if (!r.ok) { status.textContent = r.error; return; }
      document.getElementById('pv-grid').innerHTML = r.html;
      document.getElementById('pv-info').textContent = `sezóna ${r.year}, ${r.events} soutěží`;
      document.getElementById('pv-warn').replaceChildren(...r.warns.map(w => { const li = document.createElement('li'); li.textContent = w; return li; }));
      status.textContent = 'Náhled je aktuální, nic se neuložilo.';
    } catch (e) { if (mine === run) status.textContent = 'Náhled se nepovedl. Zkuste to znovu, případně načtěte stránku.'; }
  }
  document.getElementById('pv-show').addEventListener('click', async () => { pv.hidden = false; await preview(); pv.scrollIntoView({ behavior: 'smooth' }); });
  document.getElementById('pv-theme').addEventListener('change', e => { document.getElementById('pv-grid').className = 'grid-wrap calwrap ' + e.target.value; });
})();
