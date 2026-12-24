// loaded synchronously in <head>: applies the saved theme / zoom before first paint (no flash)
(function () {
  try {
    var t = localStorage.getItem('theme');
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
    var z = parseFloat(localStorage.getItem('zoom'));
    if (z >= 0.75 && z <= 3) document.documentElement.style.setProperty('--zoom', z);
  } catch (e) {}
})();
