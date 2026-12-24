"""One pool, three calendars. Each must reproduce its legacy content; only approved deviations allowed."""
import json, os, shutil, subprocess, sys, tempfile, pytest
from tests.helpers import *
from core.legacy_export import export_legacy_yaml

def _diff(cal, gold_name, hdr, **kw):
    specs = load_all(); res = import_season(2026, SRC26, specs, convert_dates=False, **kw)
    spec = specs[cal]; spec.merge_adjacent = False
    grid = build_grid(spec, res.events, 2026, measure=P.measure, corner_mode="off")
    gold, mine = golden_body(load_gold(gold_name), hdr), grid_body(grid)
    assert len(gold) == len(mine)
    out = []
    for (sg, a), (_, b) in zip(gold, mine):
        for pos in set(a) | set(b):
            if a.get(pos) != b.get(pos):
                out.append((sg, pos, a.get(pos), b.get(pos)))
    return out

def test_ksju_exact():
    assert _diff("ksju", "ksju_2026.json", 1) == []

def test_csju_exact():
    assert _diff("csju", "csju_2026.json", 2) == []

def test_jcpl_only_tentative_events_recoloured():
    diffs = _diff("jcpl", "jcpl_2026.json", 1)
    assert diffs, "expected the two tentative events to turn grey"
    for _, _, a, b in diffs:
        assert len(a) == len(b) == 1
        assert a[0][0] == b[0][0] and b[0][1] == "#aaaaaa"      # same text, now grey
        assert a[0][0] in ("Předpokládaný termín KP", "Memorial Ing Radoše")

@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler not installed")
def test_exported_legacy_yaml_runs_in_the_old_tool(tmp_path):
    """Fallback guarantee: pool -> legacy YAML -> UNMODIFIED old generator -> same PDF text as the new one."""
    root = os.path.dirname(os.path.dirname(__file__))
    work = tmp_path / "legacy"; work.mkdir()
    for f in os.listdir(os.path.join(root, "legacy_code")):
        shutil.copy(os.path.join(root, "legacy_code", f), work)
    shutil.copytree(os.path.join(root, "legacy_data", "config"), work / "config")
    shutil.copytree(os.path.join(root, "fonts"), work / "fonts")
    (work / "competitions").mkdir(); (work / "out").mkdir()
    specs = load_all(); res = import_season(2026, SRC26, specs)
    (work / "competitions" / "k.yaml").write_text(export_legacy_yaml(specs["ksju"], res.events, 2026), encoding="utf-8")
    code = "import run_legacy as R; g,w,e=R.run('ksju','k.yaml','k.pdf',2026,'v0.9.5','25.03.2026'); assert e is None, e"
    subprocess.run([sys.executable, "-c", code], cwd=work, check=True)
    for name, pdf in (("old", work / "out" / "k.pdf"), ("ref", os.path.join(GOLD, "ksju_2026_REFERENCE_v0.9.5.pdf"))):
        subprocess.run(["pdftotext", "-layout", str(pdf), str(tmp_path / f"{name}.txt")], check=True)
    assert (tmp_path / "old.txt").read_text() == (tmp_path / "ref.txt").read_text()
