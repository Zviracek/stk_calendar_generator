import json, os, re, subprocess, tempfile, glob
from core.presets import load_all, ROOT
from core.importer import import_season
from core.layout import build_grid
from core import pdf as P

from core.bundled import COMP, SRC26, SRC25, ALIASES_2026
GOLD = os.path.join(ROOT, "golden")
F = lambda n: os.path.join(COMP, n)

# headers exactly as the legacy code printed them (incl. its known label bugs) - for parity tests only
LEGACY_KSJU_HDR = {10: "Dorostenky MU16\n{Y-15} až {Y-14}", 12: "Žáci MU14\n{Y-13} až {Y-12}", 14: "Žáci MU12\n{Y-11} až {Y-10}"}

def norm_color(c):
    c = str(c).lower().replace("0x", "#")
    return c if c.startswith("#") else "#" + c

def chip_sig(text, bg, fg, size, font_bold):
    return (text, norm_color(bg), norm_color(fg), float(size), bool(font_bold))

def golden_body(g, hdr_rows):
    """list of (sat_day, {col: [chip sigs]}) in row order"""
    out = []
    for r in g["rows"][hdr_rows:]:
        cells = {pos: [chip_sig(x["text"], x["bg"], x["fg"], x["size"], x["font"].endswith("Bold")) for x in c]
                 for pos, c in enumerate(r) if pos >= 3 and isinstance(c, list)}
        out.append((int(r[1]), cells))
    return out

def grid_body(grid):
    return [(r.sat.day, {p: [chip_sig(c.text, c.bg, c.fg, c.size, c.bold) for c in chips] for p, chips in r.cells.items()})
            for r in grid.rows]

def load_gold(name):
    return json.load(open(os.path.join(GOLD, name), encoding="utf-8"))
