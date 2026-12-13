"""Read only public Connect build parameters from the local official desktop."""
import mmap
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse


def public_config(candidate=None):
    mac = sys.platform == "darwin"
    backup = Path.home() / ".local/share/t3-8b49" / ("official.app" if mac else "official.AppImage")
    app = backup if backup.exists() else (Path("/Applications/T3 Code (Nightly).app") if mac
                                         else Path.home() / ".local/share/t3code/T3-Code.AppImage")
    if candidate is not None:
        app = candidate
    with tempfile.TemporaryFile() as tmp:
        if mac:
            subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
            data = app / "Contents/Resources/app.asar"
        else:
            offset = subprocess.check_output([app, "--appimage-offset"], text=True).strip()
            subprocess.run(["unsquashfs", "-cat", "-o", offset, app, "resources/app.asar"],
                           stdout=tmp, check=True)
            data = Path("/proc/self/fd") / str(tmp.fileno())
        with data.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as bundle:
            config = {}
            for key in ("CLERK_CLI_OAUTH_CLIENT_ID", "CLERK_JWT_TEMPLATE", "CLERK_PUBLISHABLE_KEY", "T3CODE_RELAY_URL"):
                match = re.search(rb"VITE_" + key.encode() + rb":`([^`]{1,256})`", bundle)
                if not match:
                    raise ValueError("Missing public configuration: " + key)
                config[key if key.startswith("T3CODE_") else "T3CODE_" + key] = match[1].decode()
            if not config["T3CODE_CLERK_PUBLISHABLE_KEY"].startswith("pk_live_") or urlparse(config["T3CODE_RELAY_URL"]).scheme != "https":
                raise ValueError("Invalid public Connect configuration")
            return config


if __name__ == "__main__":
    print(sorted(public_config()))
