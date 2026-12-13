"""Run with --install from the fork, then schedule the installed copy per user."""
import hashlib
import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

HOME = Path.home()
ROOT = HOME / ".local/share/t3-patch-check"
BASE = "96c6ba208955336e6b230b75474db45d8db8ac05"
FILES = {
    "sidebar-groups": ["apps/web/src/components/Sidebar.tsx"],
    "pending-decisions": ["apps/server/src/orchestration-v2/" + name + ".ts"
                          for name in ("ProjectionStore", "ThreadSettlementService")],
    "linear": ["packages/issue-tracker-linear/src/" + name + ".ts"
               for name in ("server/LinearIssueTracker", "shared/issueUrl")],
}


def install():
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, paths in FILES.items():
        patch = subprocess.check_output(["git", "diff", BASE, "HEAD", "--", *paths],
                                        cwd=Path(__file__).resolve().parents[1])
        if not patch:
            raise RuntimeError("Missing patch for " + name)
        (ROOT / (name + ".patch")).write_bytes(patch)
    shutil.copyfile(__file__, ROOT / "check.py")


def classify(folder, patch):
    for flags, result in [(["--reverse"], "included"), ([], "missing")]:
        check = subprocess.run(["git", "apply", "--check", *flags, str(patch)],
                               cwd=folder, capture_output=True)
        if check.returncode == 0:
            return result
    return "review"


def installed_version(previous):
    if sys.platform == "darwin":
        info = Path("/Applications/T3 Code (Nightly).app/Contents/Info.plist")
        return plistlib.loads(info.read_bytes())["CFBundleShortVersionString"], None
    image = HOME / ".local/share/t3code/T3-Code.AppImage"
    stat = image.stat()
    identity = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
    if previous.get("image") == identity:
        return previous["version"], identity
    with image.open("rb") as stream:
        digest = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
    with urlopen("https://api.github.com/repos/pingdotgg/t3code/releases?per_page=50", timeout=30) as response:
        for release in json.load(response):
            if any(a.get("digest") == digest and a["name"].endswith(".AppImage")
                   for a in release["assets"]):
                return release["tag_name"].removeprefix("v"), identity
    raise RuntimeError("AppImage does not match the latest 50 official releases")


def main():
    if "--install" in sys.argv:
        install()
    report = ROOT / "status.json"
    previous = json.loads(report.read_text()) if report.exists() else {}
    version, identity = installed_version(previous)
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?", version):
        raise ValueError("Unexpected desktop version")
    patches = {name: ROOT / (name + ".patch") for name in FILES}
    fingerprint = hashlib.sha256(Path(__file__).read_bytes() + b"".join(
        patch.read_bytes() for patch in patches.values())).hexdigest()
    if previous.get("image") == identity and previous.get("version") == version and previous.get("fingerprint") == fingerprint:
        return
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, paths in FILES.items():
            for path in paths:
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                url = f"https://raw.githubusercontent.com/pingdotgg/t3code/v{version}/{path}"
                with urlopen(url, timeout=25) as source:
                    target.write_bytes(source.read())
            results[name] = classify(folder, patches[name])
    data = {"version": version, "image": identity, "fingerprint": fingerprint, "patches": results}
    temporary = report.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(report)
    print(data)
    pending = [name for name, status in results.items() if status != "included"]
    if pending:
        message = f"T3 {version} — sprawdź poprawki: " + ", ".join(pending)
        command = (["/usr/bin/osascript", "-e", f'display notification "{message}" with title "T3 Code"']
                   if sys.platform == "darwin" else ["notify-send", "T3 Code", message])
        subprocess.run(command, check=False)


if __name__ == "__main__":
    main()
