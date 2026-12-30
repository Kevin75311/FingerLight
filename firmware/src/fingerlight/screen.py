"""Screen sleep: blank the touchscreen after a while with no use, wake on touch or a key.

Two small pieces, both pure enough to test without a Pi:

* :class:`IdleTimer` -- "has nothing happened for N seconds?", driven by an injected
  clock.  The app calls :meth:`IdleTimer.poke` on every MIDI note, touch and API call,
  and :meth:`IdleTimer.update` from its 50 Hz tick.
* Backlight backends -- how the panel is actually darkened.  Tried in this order by
  :func:`detect_backlight`:

  1. ``sysfs``  -- ``/sys/class/backlight/<dev>/bl_power`` (4 = off, 0 = on).  Turns the
     LED backlight itself off; the touch controller keeps working, so the first touch
     wakes it.  Needs write access: ``firmware/hw/setup_screen_sleep.sh`` installs a
     udev rule that hands the files to the ``video`` group.
  2. ``wlr-randr`` -- switches the DSI output off under the Wayland desktop (labwc,
     Raspberry Pi OS Bookworm and later).  Works on any panel, but some compositors
     stop routing touch to a disabled output, so waking may need a key press.
  3. ``none`` -- no hardware control found.  The app still paints a full-black page
     (the browser side does that), so the picture goes away even if the backlight
     cannot.

UNVERIFIED on the real panel: whether the EastRising ER-TFTV050A3-1 exposes a
``/sys/class/backlight`` device depends on its driver/overlay.  ``python3 -m
fingerlight.screen probe`` on the Pi prints what is there; docs/screen-sleep.md says
what to do with the answer.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import time
from typing import Callable, List, Optional

#: allowed values for the "sleep_after_min" setting; 0 = never
SLEEP_CHOICES = (0, 2, 5, 10, 20, 30, 60)


class IdleTimer:
    """Tracks the last moment of use; reports when the screen should sleep or wake."""

    def __init__(self, timeout_s: float, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.timeout_s = float(timeout_s)
        self.last = clock()
        self.asleep = False

    def poke(self) -> bool:
        """Something happened.  Returns True if this woke the screen."""
        self.last = self.clock()
        if self.asleep:
            self.asleep = False
            return True
        return False

    def update(self, busy: bool = False) -> bool:
        """Call often.  Returns True when the state just changed (to asleep).

        ``busy`` (e.g. play-along running) counts as use, so the screen never goes dark
        under someone who is following the bar hands-free.
        """
        now = self.clock()
        if busy:
            self.last = now
        if self.asleep or self.timeout_s <= 0:
            return False
        if now - self.last >= self.timeout_s:
            self.asleep = True
            return True
        return False


# ------------------------------------------------------------------------- backends


class NullBacklight:
    name = "none"

    def off(self) -> None:
        pass

    def on(self) -> None:
        pass

    def describe(self) -> str:
        return "no backlight control (screen goes black, backlight stays lit)"


class SysfsBacklight:
    name = "sysfs"

    def __init__(self, path: str):
        self.path = path

    def _write(self, leaf: str, value: str) -> None:
        with open(os.path.join(self.path, leaf), "w") as fh:
            fh.write(value)

    def off(self) -> None:
        self._write("bl_power", "4")

    def on(self) -> None:
        self._write("bl_power", "0")

    def describe(self) -> str:
        return "backlight %s" % os.path.basename(self.path)


class WlrRandrBacklight:
    name = "wlr-randr"

    def __init__(self, output: str, exe: str = "wlr-randr", runner=subprocess.run):
        self.output, self.exe, self.runner = output, exe, runner

    def _env(self) -> dict:
        env = dict(os.environ)
        env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
        env.setdefault("WAYLAND_DISPLAY", "wayland-0")
        return env

    def _run(self, state: str) -> None:
        self.runner([self.exe, "--output", self.output, "--" + state],
                    check=True, timeout=10, env=self._env(),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def off(self) -> None:
        self._run("off")

    def on(self) -> None:
        self._run("on")

    def describe(self) -> str:
        return "wlr-randr output %s" % self.output


def sysfs_candidates(root: str = "/sys/class/backlight") -> List[str]:
    return sorted(p for p in glob.glob(os.path.join(root, "*"))
                  if os.path.exists(os.path.join(p, "bl_power")))


def detect_backlight(prefer: str = "auto", root: str = "/sys/class/backlight",
                     which=shutil.which, output: Optional[str] = None):
    """Pick the best available backend.  ``prefer``: auto | sysfs | wlr-randr | none."""
    if prefer in ("auto", "sysfs"):
        for p in sysfs_candidates(root):
            if os.access(os.path.join(p, "bl_power"), os.W_OK):
                return SysfsBacklight(p)
        if prefer == "sysfs":
            return NullBacklight()
    if prefer in ("auto", "wlr-randr"):
        exe = which("wlr-randr")
        if exe:
            return WlrRandrBacklight(output or os.environ.get("FINGERLIGHT_DSI_OUTPUT", "DSI-1"), exe)
    return NullBacklight()


def _probe() -> int:
    print("sysfs backlight devices:")
    found = sysfs_candidates()
    for p in found:
        w = os.access(os.path.join(p, "bl_power"), os.W_OK)
        print("  %s  bl_power %s" % (p, "writable" if w else "NOT writable (run setup_screen_sleep.sh)"))
    if not found:
        print("  none -- this panel's driver exposes no backlight; wlr-randr is the fallback")
    print("wlr-randr:", shutil.which("wlr-randr") or "not installed (sudo apt install wlr-randr)")
    print("chosen backend:", detect_backlight().describe())
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        sys.exit(_probe())
    if len(sys.argv) > 1 and sys.argv[1] in ("off", "on"):
        b = detect_backlight()
        getattr(b, sys.argv[1])()
        print(b.describe(), sys.argv[1])
        sys.exit(0)
    print("usage: python3 -m fingerlight.screen probe|off|on")
    sys.exit(2)
