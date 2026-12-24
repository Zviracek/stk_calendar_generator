"""Load the bundled 2025 + 2026 legacy data (or your own YAML files) from the command line.
   python -m scripts.import_legacy --bundled
   python -m scripts.import_legacy --year 2027 --ksju k.yaml [--csju c.yaml] [--jcpl j.yaml] [--replace]"""
import argparse
import sys

from core.bundled import BUNDLED
from core.importer import import_season
from db import imports, repo
from db.session import session_scope


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundled", action="store_true")
    ap.add_argument("--year", type=int)
    for k in ("ksju", "csju", "jcpl"):
        ap.add_argument(f"--{k}")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--no-convert-dates", action="store_true")
    a = ap.parse_args()
    with session_scope() as s:
        repo.seed_calendars(s)
        specs = repo.load_specs(s)
        jobs = list(BUNDLED) if a.bundled else [(a.year, {k: getattr(a, k) for k in ("ksju", "csju", "jcpl") if getattr(a, k)}, None)]
        for year, src, aliases in jobs:
            if not year or not src:
                print("Zadejte --bundled, nebo --year a aspoň jeden soubor.", file=sys.stderr)
                return 1
            have = repo.count_events(s, year)
            if have and not a.replace:
                print(f"{year}: už obsahuje {have} soutěží, přeskočeno (použijte --replace).")
                continue
            res = import_season(year, src, specs, aliases=aliases, convert_dates=not a.no_convert_dates)
            imports.save_import(s, res, created_by="cli", replace=bool(have), options={"cli": True})
            print(f"{year}: importováno {len(res.events)} soutěží.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
