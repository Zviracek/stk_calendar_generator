"""python -m scripts.build_release [OUTDIR]  ->  judo-calendar-<VERSION>.zip (complete, self-contained, keeps executable bits)"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "out", "node_modules"}
SKIP_FILES = {".env"}


def main() -> str:
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "..")
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    path = os.path.join(out, f"judo-calendar-{version}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            rel = os.path.relpath(base, ROOT)
            if rel.split(os.sep)[0] == "backups":
                files = [f for f in files if f == ".gitignore"]
            for f in sorted(files):
                if f in SKIP_FILES or f.endswith((".pyc", ".zip")):
                    continue
                full = os.path.join(base, f)
                arc = os.path.join("judo-calendar", os.path.relpath(full, ROOT))
                info = zipfile.ZipInfo.from_file(full, arc)
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as fh:
                    z.writestr(info, fh.read())
    print(path)
    return path


if __name__ == "__main__":
    main()
