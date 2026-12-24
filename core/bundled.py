"""The legacy data files shipped with the project (2025 + 2026), used for the first load."""
import os
from .presets import ROOT

COMP = os.path.join(ROOT, "legacy_data", "competitions")
_f = lambda n: os.path.join(COMP, n)
SRC26 = {"ksju": _f("competitions26.yaml"), "csju": _f("competitions_csju_2026.yaml"), "jcpl": _f("competitions26_jcpl.yaml")}
SRC25 = {"ksju": _f("competitions.yaml"), "csju": _f("competitions_csju.yaml")}
# confirmed same-event pairs for 2026 (decided in review)
ALIASES_2026 = {"PO nadějí Prostějov": "Pohár nadějí Olomouc", "MČR U21": "MČR", "MČR dr. žen Brno": "MČR dr. žen"}
BUNDLED = [(2025, SRC25, None), (2026, SRC26, ALIASES_2026)]
