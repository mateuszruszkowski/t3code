"""Per-user Nightly builder. Only switch a healthy, idle desktop."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess as sp
import sys
import tempfile
import time
from urllib.request import urlopen
from connect import public_config

HOME = Path.home()
ROOT = HOME / ".local/share/t3-8b49"
DATA = HOME / ".t3/userdata"
MAC = sys.platform == "darwin"
APP = Path("/Applications/T3 Code (Nightly).app") if MAC else HOME / ".local/share/t3code/T3-Code.AppImage"
LAUNCH = HOME / "Projects/8b49-homelab/scripts/launch-gui-app.sh"
STATE = ROOT / "installed.json"
READY = ROOT / "ready.json"
PATCHES = HOME / ".local/share/t3-patch-check"
VERSION = re.compile(r"\d+\.\d+\.\d+-nightly\.(\d{8})\.(\d+)")
os.environ["PATH"] = f"{ROOT}/tools/node_modules/.bin:/opt/homebrew/bin:/opt/homebrew/opt/rustup/bin:{HOME}/.cargo/bin:{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def run(*args, **kwargs):
    sp.run(args, check=True, **kwargs)


def save(file, data):
    tmp = file.with_suffix(".new")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(file)


def read(file):
    return json.loads(file.read_text())


def remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def apply_patches(src):
    result = {}
    for name in ("sidebar-groups", "linear", "pending-decisions", "archive-tools"):
        patch = PATCHES / (name + ".patch")
        if sp.run(["git", "apply", "--reverse", "--check", patch], cwd=src,
                  stderr=sp.DEVNULL).returncode == 0:
            result[name] = "included"
        else:
            run("git", "apply", patch, cwd=src)
            result[name] = "applied"
    for locale, entries in json.loads((PATCHES / "archive-locales.json").read_text()).items():
        catalog = src / "apps/web/src/i18n/translations" / locale
        data = json.loads(catalog.read_text())
        if entries.keys() - data.keys():
            catalog.write_text(json.dumps({**entries, **data}, ensure_ascii=False, indent=2) + "\n")
    return result


def local_glibc(src):
    # This AppImage runs only on its build host. Keep the ELF compatibility scan.
    ceiling = os.confstr("CS_GNU_LIBC_VERSION").split()[1]
    if not re.fullmatch(r"\d+\.\d+", ceiling):
        raise ValueError(ceiling)
    script = src / "scripts/linux-glibc.ts"
    data, count = re.subn(r'const GLIBC_BUILD_CEILING = "\d+\.\d+";',
                          f'const GLIBC_BUILD_CEILING = "{ceiling}";', script.read_text())
    if count != 1:
        raise RuntimeError("Review upstream glibc check")
    script.write_text(data)
    # The upstream target also builds a Debian package. Only ship the local AppImage.
    builder = src / "scripts/build-desktop-artifact.ts"
    builder.write_text(builder.read_text().replace(
        'target: target === "AppImage" ? [target, "deb"] : [target],', 'target: [target],'))


def build(version):
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        src = Path(temp) / "src"
        run("git", "clone", "--quiet", "--depth=1", "--branch", "v" + version,
            "https://github.com/pingdotgg/t3code.git", src)
        patches = apply_patches(src)
        if not MAC:
            local_glibc(src)
        env = dict(os.environ, PATH=f"{src}/node_modules/.bin:" + os.environ["PATH"])
        run("pnpm", "install", "--frozen-lockfile", cwd=src, env=env)
        run("vp", "test", "run", "src/orchestration-v2/ThreadSettlementService.test.ts",
            "src/orchestration-v2/ProjectionSettlement.test.ts",
            "src/orchestration-v2/ThreadSearch.test.ts",
            cwd=src / "apps/server", env=env)
        run("vp", "test", "run", "src/server/LinearIssueTracker.test.ts",
            cwd=src / "packages/issue-tracker-linear", env=env)
        if MAC:
            run("pnpm", "exec", "playwright", "install", "chromium", "--only-shell",
                cwd=src / "apps/web", env=dict(env, PLAYWRIGHT_SKIP_BROWSER_GC="1"))
            run("vp", "test", "run", "src/components/Sidebar.browser.test.tsx",
                "src/components/Sidebar.search.browser.test.tsx",
                cwd=src / "apps/web", env=env)
        out = Path(temp) / "out"
        args = ["mac", "arm64", "zip"] if MAC else ["linux", "x64", "AppImage"]
        env.update(public_config())
        run("node", "scripts/build-desktop-artifact.ts", "--platform", args[0],
            "--arch", args[1], "--target", args[2], "--build-version", version,
            "--output-dir", out, cwd=src, env=env)
        stage(version, out, patches)


def stage(version, out, patches):
    if not VERSION.fullmatch(version):
        raise ValueError(version)
    if READY.exists():
        raise RuntimeError("A release is already staged")
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        if MAC:
            archive, = out.glob("*.zip")
            run("ditto", "-x", "-k", archive, temp)
            app, = Path(temp).glob("*.app")
            import plistlib
            info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
            assert info["CFBundleShortVersionString"] == version
            run("codesign", "--verify", "--deep", app)
        else:
            app, = out.glob("*.AppImage")
            app.chmod(0o755)
            run(app, "--appimage-version")
        if public_config(app) != public_config():
            raise RuntimeError("Connect configuration mismatch")
        target = ROOT / ("ready" + APP.suffix)
        if target.exists():
            raise RuntimeError("Unexpected staged file")
        app.rename(target)
        save(READY, {"version": version, "patches": patches, "inode": target.stat().st_ino})


def busy():
    with sqlite3.connect((DATA / "statev2.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        return bool(db.execute("""select 1 from orchestration_v2_projection_runs
          where status in ('running','waiting','preparing','queued','starting') limit 1""").fetchone())


def runtime():
    return read(DATA / "server-runtime.json")


def desktop():
    pid = int(sp.check_output(["ps", "-p", str(runtime()["pid"]), "-o", "ppid="]))
    command = sp.check_output(["ps", "-p", str(pid), "-o", "comm="], text=True).strip()
    if pid < 2 or not (command == str(APP / "Contents/MacOS/T3 Code (Nightly)") if MAC
                       else command == "t3code"):
        raise RuntimeError("Unknown desktop process")
    return pid


def stop(pid):
    if MAC:
        # Ask the specific running bundle to quit, even with a second copy staged.
        run("/usr/bin/osascript", "-l", "JavaScript", "-e", f"""
            ObjC.import("AppKit");
            const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier({int(pid)});
            if (ObjC.unwrap(app.bundleIdentifier) !== "com.t3tools.t3code" ||
                app.processIdentifier !== {int(pid)}) throw Error("Unexpected desktop");
            if (!app.terminate) throw Error("Quit request refused");
        """)
    else:
        os.kill(pid, signal.SIGTERM)
    for _ in range(60):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.5)
    raise RuntimeError("Desktop did not quit")


def launch(version, old_pid):
    run(LAUNCH, "--name", "t3code", "--", APP,
        env=dict(os.environ, T3CODE_DISABLE_AUTO_UPDATE="1"))
    for _ in range(90):
        time.sleep(1)
        try:
            r = runtime()
            if r["pid"] == old_pid or r["serverVersion"] != version:
                continue
            desktop()
            with urlopen(f"http://127.0.0.1:{r['port']}/", timeout=3) as response:
                if b"<!doctype html>" in response.read(64).lower():
                    return
        except (OSError, ValueError, RuntimeError, sp.CalledProcessError):
            pass
    raise RuntimeError("Desktop health check failed")


def relay_children(server):
    parents = [str(server)]
    if not MAC:
        parents += sp.run(["pgrep", "-P", str(server), "-x", "t3code"],
                          capture_output=True, text=True).stdout.split()
    return sp.run(["pgrep", "-P", ",".join(parents), "-x", "cloudflared"],
                  capture_output=True, text=True).stdout.split()


def wait_for_relay():
    log = DATA / "logs/relay-client.ndjson"
    for _ in range(150):
        children = relay_children(runtime()["pid"])
        if children and log.exists():
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 65536))
                for line in stream:
                    if b"Relay client tunnel connection registered" not in line:
                        continue
                    try:
                        if str(json.loads(line)["message"][1]["pid"]) in children:
                            return
                    except (ValueError, KeyError, IndexError):
                        continue
        time.sleep(1)
    raise RuntimeError("T3 Connect did not register a new tunnel")


def switch():
    candidate = read(READY)
    target = ROOT / ("ready" + APP.suffix)
    if candidate["inode"] != target.stat().st_ino:
        raise RuntimeError("Staged artifact changed")
    old = runtime()
    if old["serverVersion"] != candidate["version"] and not STATE.exists():
        raise RuntimeError("Initial release must match the installed desktop")
    previous = ROOT / (("previous" if STATE.exists() else "official") + APP.suffix)
    if previous.exists():
        raise RuntimeError("Previous backup already exists")
    pid = desktop()
    check_relay = relay_children(old["pid"])
    if busy():
        print("Deferred while sessions are active")
        return
    if APP.stat().st_dev != ROOT.stat().st_dev:
        raise RuntimeError("Cannot safely switch between filesystems")
    stop(pid)
    try:
        APP.rename(previous)
    except OSError:
        launch(old["serverVersion"], old["pid"])
        raise
    try:
        target.rename(APP)
        launch(candidate["version"], old["pid"])
        if check_relay:
            wait_for_relay()
    except Exception:
        if busy():
            READY.replace(ROOT / "failed.json")
            raise RuntimeError("New turn started during validation. Inspect before rollback.")
        if APP.exists():
            try:
                if runtime()["pid"] != old["pid"]:
                    failed_pid = desktop()
                    stop(failed_pid)
            except (FileNotFoundError, ProcessLookupError, sp.CalledProcessError):
                pass
            APP.rename(target)
        previous.rename(APP)
        READY.replace(ROOT / "failed.json")
        launch(old["serverVersion"], old["pid"])
        raise
    save(STATE, dict(candidate, pid=runtime()["pid"], verified=time.time()))
    READY.unlink()
    if previous.name.startswith("previous"):
        remove(previous)


def tick():
    if (ROOT / "failed.json").exists():
        raise RuntimeError("Previous switch failed, inspect failed.json")
    if STATE.exists() and APP.stat().st_ino != read(STATE)["inode"]:
        raise RuntimeError("Desktop replaced outside manager")
    if READY.exists():
        switch()
        return
    if not STATE.exists():
        return
    installed = read(STATE)
    stamp = ROOT / "last-check"
    if stamp.exists() and time.time() - stamp.stat().st_mtime < 3600:
        return
    stamp.touch()
    with urlopen("https://api.github.com/repos/pingdotgg/t3code/releases?per_page=20", timeout=30) as res:
        releases = json.load(res)
    def order(v):
        return tuple(map(int, VERSION.fullmatch(v).groups()))
    versions = [r["tag_name"][1:] for r in releases if not r["draft"]
                and VERSION.fullmatch(r["tag_name"][1:])
                and any(a["name"].endswith("-arm64.zip" if MAC else "-x86_64.AppImage")
                        for a in r["assets"])]
    latest = max(versions, key=order)
    if order(latest) > order(installed["version"]):
        build(latest)
        switch()


if __name__ == "__main__":
    with (ROOT / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1:] == ["status"]:
            print(runtime()["serverVersion"], desktop(), "busy", busy())
        elif sys.argv[1:2] == ["stage"]:
            stage(sys.argv[2], ROOT / "out", {k: "applied" for k in ("sidebar-groups", "linear", "pending-decisions", "archive-tools")})
        else:
            try:
                tick()
                (ROOT / "error.txt").unlink(missing_ok=True)
            except Exception as exc:
                message = str(exc)[:500]
                error = ROOT / "error.txt"
                if not error.exists() or error.read_text() != message:
                    error.write_text(message)
                    if MAC:
                        sp.run(["osascript", "-e", 'display notification "Check ~/.local/share/t3-8b49/error.txt" with title "T3 8B49 update failed"'])
                    else:
                        sp.run(["notify-send", "T3 8B49 update failed", "See ~/.local/share/t3-8b49/error.txt"])
                raise
