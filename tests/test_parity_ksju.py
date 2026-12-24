"""KSJu PK is the binding baseline: the published v0.9.5 PDF must be reproduced exactly."""
import os, shutil, subprocess, tempfile, pytest
from tests.helpers import *

def _ksju_grid():
    specs = load_all()
    res = import_season(2026, {"ksju": SRC26["ksju"]}, specs, convert_dates=False)
    spec = specs["ksju"]
    for c in spec.columns:
        if c.pos in LEGACY_KSJU_HDR:
            c.header = LEGACY_KSJU_HDR[c.pos]       # the legacy label bugs, ONLY for parity
    return build_grid(spec, res.events, 2026, measure=P.measure, corner_mode="off")

def test_cells_equal_golden():
    grid = _ksju_grid()
    assert grid_body(grid) == golden_body(load_gold("ksju_2026.json"), 1)

@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler not installed")
def test_pdf_is_pixel_identical_to_published_v0_9_5(tmp_path):
    from PIL import Image, ImageChops
    out = tmp_path / "k.pdf"
    P.render_pdf(_ksju_grid(), str(out), version="v0.9.5", date_str="25.03.2026")
    ref = os.path.join(GOLD, "ksju_2026_REFERENCE_v0.9.5.pdf")
    for name, pdf in (("new", out), ("ref", ref)):
        subprocess.run(["pdftoppm", "-r", "60", "-png", str(pdf), str(tmp_path / name)], check=True)
    for page in (1, 2):
        a = Image.open(tmp_path / f"new-{page}.png").convert("RGB"); b = Image.open(tmp_path / f"ref-{page}.png").convert("RGB")
        assert a.size == b.size and ImageChops.difference(a, b).getbbox() is None, f"page {page} differs"
    assert not os.path.exists(tmp_path / "new-3.png")

def test_fixed_header_labels_differ_only_where_approved():
    specs = load_all()
    res = import_season(2026, {"ksju": SRC26["ksju"]}, specs, convert_dates=False)
    g = build_grid(specs["ksju"], res.events, 2026, corner_mode="off")
    h = g.header[0]
    assert h[10].startswith("Dorostenky WU16") and h[12].startswith("Žačky WU14") and h[14].startswith("Žačky WU12")
    assert h[3] == "Muži\n2005 a starší" and h[15] == "U10, U8\n2017 a mladší" and h[16] == "VT, školení"
