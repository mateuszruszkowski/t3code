"""Export the archive feature after the three baseline patches, without catalog churn."""
import json
from pathlib import Path
import subprocess as sp
import sys

repo = Path(__file__).resolve().parents[2]
base = "016b21378b118788b28134644a977d6187b6e88f"
dest = Path(sys.argv[1]).resolve()
dest.mkdir(parents=True, exist_ok=True)
catalogs = "apps/web/src/i18n/translations"
patch = sp.check_output(["git", "diff", base, "--", "apps", "packages", ":!" + catalogs], cwd=repo)
if b"archivePage" not in patch or b"autoArchiveBefore" not in patch:
    raise RuntimeError("Archive patch missing")
(dest / "archive-tools.patch").write_bytes(patch)
locales = {}
for path in (repo / catalogs).glob("*.json"):
    previous = json.loads(sp.check_output(["git", "show", f"{base}:{path.relative_to(repo)}"], cwd=repo))
    current = json.loads(path.read_text())
    locales[path.name] = {k: v for k, v in current.items() if k not in previous}
(dest / "archive-locales.json").write_text(json.dumps(locales, ensure_ascii=False))
