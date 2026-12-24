"""python -m scripts.preview 2026   -> out/: PDF + HTML for each calendar + import report (from the legacy YAML files)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.bundled import SRC26, SRC25, ALIASES_2026
from core.presets import load_all
from core.importer import import_season
from core.layout import build_grid
from core import pdf as P
from core.html import render_html
from core.importer import report_markdown

def main(year=2026):
    src, al = (SRC26, ALIASES_2026) if year == 2026 else (SRC25, None)
    specs = load_all(); res = import_season(year, src, specs, aliases=al)
    os.makedirs("out", exist_ok=True)
    open(f"out/import_report_{year}.md", "w", encoding="utf-8").write(report_markdown(res.report))
    for cal, spec in specs.items():
        if cal not in src: continue
        g = build_grid(spec, res.events, year, measure=P.measure)
        P.render_pdf(g, f"out/{cal}_{year}.pdf", version="preview")
        open(f"out/{cal}_{year}.html", "w", encoding="utf-8").write(render_html(g, "preview"))
        print(cal, "->", f"out/{cal}_{year}.pdf", "|", len([w for w in g.warnings if w.severity == 'warn']), "warnings")

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2026)
