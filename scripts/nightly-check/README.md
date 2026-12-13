# T3 Nightly 8B49

Studio runs the launch agent dev.8b49.t3-nightly. Rogo uses the user timer
t3-nightly.timer. Copy manage.py to ~/.local/share/t3-8b49/ and keep the three
runtime patches from check-nightly-patches.py in ~/.local/share/t3-patch-check/.
The manager replaces the old patch-only timer. It uses the official application
path so existing desktop launchers and the app watchdog continue to work.

The timer checks idle state every minute and GitHub releases at most hourly.
It fetches a new upstream Nightly tag, skips matching patches, and stops on a
conflict. It installs frozen dependencies, runs focused tests and builds a local
package. A pending package waits for all active turns to finish. A successful
switch requires a new server PID, the expected version and a responding web UI.
The macOS build has an ad hoc signature. It may require new OS permissions.

Inspect installed.json, ready.json and error.txt under ~/.local/share/t3-8b49/.
Run python3 ~/.local/share/t3-8b49/manage.py status for the current desktop PID
and busy state. A failed activation leaves failed.json for manual inspection.
Resolve the cause before retrying. Do not remove the official backup.

To revert, unload the launch agent or disable the user timer and pause the
t3code-app watchdog. Quit the desktop after all turns finish. Move the current
app aside, then move official.app back to /Applications/T3 Code (Nightly).app
or official.AppImage to ~/.local/share/t3code/T3-Code.AppImage. Re-enable the
watchdog. This restores the executable only. Check data migration compatibility
before reverting across versions. Never remove ~/.t3/userdata.

The rogo AppImage uses the local glibc version as its ELF upper bound.
Do not distribute it to other hosts.

Connect uses four public build parameters read from the retained official
package by connect.py. No session tokens are copied. When a cloudflared child
was active before the switch, activation also checks the new tunnel registration.
Review failed.json and error.txt before intervening if a turn started during
validation. Rollback never deliberately interrupts that turn.
