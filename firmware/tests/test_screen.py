"""Screen sleep: the idle timer and the backlight backends (no Pi needed)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fingerlight.screen import (IdleTimer, NullBacklight, SysfsBacklight,  # noqa: E402
                                WlrRandrBacklight, detect_backlight)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_idle_timer_sleeps_after_timeout_and_poke_wakes():
    c = Clock()
    it = IdleTimer(60, clock=c)
    c.t = 59.9
    assert not it.update()
    c.t = 60.0
    assert it.update() and it.asleep
    assert not it.update()                 # reports the change once
    assert it.poke() and not it.asleep     # poke wakes, and says so
    assert not it.poke()                   # a second poke is just use


def test_busy_keeps_awake_and_zero_means_never():
    c = Clock()
    it = IdleTimer(10, clock=c)
    for t in range(0, 100, 5):
        c.t = t
        assert not it.update(busy=True)
    it.timeout_s = 0
    c.t = 10_000
    assert not it.update() and not it.asleep


def _fake_sysfs(tmp_path, writable=True):
    d = tmp_path / "backlight" / "10-0045"
    d.mkdir(parents=True)
    (d / "bl_power").write_text("0")
    if not writable:
        os.chmod(d / "bl_power", 0o444)
    return tmp_path / "backlight", d


def test_sysfs_backend_writes_bl_power(tmp_path):
    root, d = _fake_sysfs(tmp_path)
    b = detect_backlight("auto", root=str(root), which=lambda _: None)
    assert isinstance(b, SysfsBacklight)
    b.off()
    assert (d / "bl_power").read_text() == "4"
    b.on()
    assert (d / "bl_power").read_text() == "0"


def test_falls_back_to_wlr_randr_then_none(tmp_path):
    empty = tmp_path / "none"
    empty.mkdir()
    b = detect_backlight("auto", root=str(empty), which=lambda n: "/usr/bin/" + n)
    assert isinstance(b, WlrRandrBacklight)
    calls = []
    b.runner = lambda cmd, **kw: calls.append(cmd)
    b.off()
    b.on()
    assert calls == [[b.exe, "--output", "DSI-1", "--off"], [b.exe, "--output", "DSI-1", "--on"]]
    assert isinstance(detect_backlight("auto", root=str(empty), which=lambda _: None), NullBacklight)
    assert isinstance(detect_backlight("none"), NullBacklight)
