#!/usr/bin/env bash
# Let the Finger_Light app turn the touchscreen's backlight off when idle.
#
#   bash firmware/hw/setup_screen_sleep.sh            # show what it would do
#   bash firmware/hw/setup_screen_sleep.sh --apply    # do it
#
# The app (Settings > Screen sleep, default 10 min) blanks the panel through
# firmware/src/fingerlight/screen.py.  That needs either
#   (a) a writable /sys/class/backlight/<dev>/bl_power  -- a udev rule below hands it
#       to the "video" group, and the app user joins that group; or
#   (b) wlr-randr, to switch the DSI output off under the Wayland desktop.
# Both are set up; the app picks (a) when it exists.  Idempotent.
#
# UNVERIFIED on the ER-TFTV050A3-1: whether its driver registers a backlight device.
# Step 3 prints what this Pi actually has.

set -euo pipefail
APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
do_()  { if [[ $APPLY == 1 ]]; then echo "+ $*"; eval "$@"; else echo "  would run: $*"; fi; }

say "1. udev rule: backlight power/brightness writable by group video"
RULE=/etc/udev/rules.d/90-fingerlight-backlight.rules
BODY='SUBSYSTEM=="backlight", RUN+="/bin/chgrp video /sys%p/bl_power /sys%p/brightness", RUN+="/bin/chmod g+w /sys%p/bl_power /sys%p/brightness"'
if [[ -f $RULE ]] && [[ "$(cat "$RULE")" == "$BODY" ]]; then
  echo "  $RULE is current"
elif [[ $APPLY == 1 ]]; then
  printf '%s\n' "$BODY" | sudo tee "$RULE" >/dev/null && echo "+ wrote $RULE"
  do_ "sudo udevadm control --reload-rules"
  do_ "sudo udevadm trigger --subsystem-match=backlight"
else
  echo "  would write $RULE:"; echo "    | $BODY"
fi
if id -nG "$(id -un)" | grep -qw video; then
  echo "  $(id -un) is already in group video"
else
  do_ "sudo usermod -aG video $(id -un)"
  echo "  (group change takes effect after the next login / reboot)"
fi

say "2. wlr-randr (fallback: switch the DSI output off)"
if command -v wlr-randr >/dev/null; then echo "  wlr-randr present"; else do_ "sudo apt-get install -y wlr-randr"; fi

say "3. What this Pi has"
PYTHONPATH="$REPO/firmware/src" python3 -m fingerlight.screen probe || true

say "Next"
cat <<TXT
  - Turn the desktop's own blanking off (the app does it):  sudo raspi-config nonint do_blanking 1
  - sudo systemctl restart fingerlight ; the startup line says "screen: <backend>"
  - Try it by hand:  PYTHONPATH=$REPO/firmware/src python3 -m fingerlight.screen off   (then 'on')
  - If the backend is wlr-randr and touch does not wake the panel, a piano key still will.
    docs/screen-sleep.md has the details.
TXT
