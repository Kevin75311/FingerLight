---
name: screen-sleep
description: How the touchscreen and the bar go dark when unused and wake on a touch or a key — settings, backends, Pi setup, what is unverified
date: 2026-12-13
aliases: [sleep, screen sleep, backlight, blanking, sleep mode]
tags: [firmware, app]
---

# Screen sleep

Entrance: [index](index.md) · The app: [app](app.md) · The Pi: [pi-setup](pi-setup.md)

After *Settings → Screen sleep* minutes with no use (default 10; never, 2, 5, 10, 30
selectable on the screen; 20 and 60 via `settings.json`), the touchscreen goes dark and
the LED bar goes off. A touch or **any key on the piano** wakes both. The first touch on
a dark screen only wakes it — it never presses the button underneath.

"Use" is: a MIDI note, any touch on the screen, any request to the app (including a
phone uploading music, [importer](importer.md)). Play-along running counts as use, so the screen
never goes dark under someone following the bar hands-free.

## How the panel is darkened

`firmware/src/fingerlight/screen.py` picks the first backend that works:

1. **sysfs** — writes `4` / `0` to `/sys/class/backlight/<dev>/bl_power`. The backlight
   itself turns off; touch keeps working, so touch wakes it. Needs the udev rule from
   `firmware/hw/setup_screen_sleep.sh` (gives the file to group `video`).
2. **wlr-randr** — turns the `DSI-1` output off under the Wayland desktop. Works on any
   panel, but some compositors stop delivering touch to a disabled output; a piano key
   still wakes it. Set `FINGERLIGHT_DSI_OUTPUT` if the output has another name
   (`wlr-randr` with no arguments lists them).
3. **none** — the page itself turns full black. The picture is gone; the backlight stays lit.

The app always also paints the black page, so whichever backend runs, nothing is shown.

## Setup on the Pi

```
bash firmware/hw/setup_screen_sleep.sh            # dry run: shows what it will do
bash firmware/hw/setup_screen_sleep.sh --apply    # udev rule, video group, wlr-randr, probe
sudo raspi-config nonint do_blanking 1            # the desktop's own blanking off
sudo reboot
```

The app's startup line in `journalctl -u fingerlight` says which backend it chose
(`screen: backlight 10-0045`, `screen: wlr-randr output DSI-1`, or `screen: no backlight
control`). By hand: `PYTHONPATH=firmware/src python3 -m fingerlight.screen probe|off|on`.

## Verified vs. assumed

- **VERIFIED** (tests): idle timer, the sysfs backend against a fake sysfs tree, the
  wlr-randr command line, the engine going dark/waking on keys, touches and requests, the
  bar blanking while asleep, play-along never sleeping, the `/api/sleep` and `/api/wake`
  routes (`firmware/tests/test_screen.py`, `software/app/tests/test_sleep_import.py`).
- **UNVERIFIED**: whether the ER-TFTV050A3-1's driver registers a backlight device at
  all; whether touch reaches Chromium while the output is off under wlr-randr. Run the
  probe on the real Pi and record the answer in [log](log.md).
