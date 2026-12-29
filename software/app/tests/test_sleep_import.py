"""Screen sleep in the engine, and the import service (engine + HTTP)."""

import json
import os
import shutil
import sys
import time
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(APP))
sys.path.insert(0, os.path.join(REPO, "firmware", "src"))
sys.path.insert(0, os.path.join(REPO, "software", "score", "src"))
sys.path.insert(0, APP)

import engine as E  # noqa: E402
import importer as I  # noqa: E402

EXAMPLES = os.path.join(REPO, "software", "lightscore", "examples")
FIX = os.path.join(REPO, "software", "score", "tests", "fixtures")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Backlight:
    def __init__(self):
        self.calls = []

    def off(self):
        self.calls.append("off")

    def on(self):
        self.calls.append("on")

    def describe(self):
        return "test"


class Sink:
    def __init__(self):
        self.frames = []

    def describe(self):
        return "rec"

    def show(self, pixels, brightness):
        self.frames.append(dict(pixels))

    def close(self):
        pass


@pytest.fixture
def eng(tmp_path):
    c = Clock()
    e = E.Engine(str(tmp_path), [("examples", EXAMPLES)], led_sink=Sink(), clock=c)
    e.backlight = Backlight()
    e.fake = c
    return e


# ------------------------------------------------------------------- sleep


def test_screen_sleeps_after_setting_and_a_key_wakes_it(eng):
    eng.set_setting("sleep_after_min", 2)
    eng.fake.t += 119
    eng.tick()
    assert not eng.state()["screen"]["asleep"]
    eng.fake.t += 2
    eng.tick()
    assert eng.state()["screen"]["asleep"] and eng.backlight.calls == ["off"]
    eng.note(60, True)
    assert not eng.state()["screen"]["asleep"] and eng.backlight.calls == ["off", "on"]


def test_bar_goes_dark_while_asleep_and_comes_back(eng):
    eng.open("examples/c-major-scale-rh")
    assert eng.led_sink.frames[-1]                  # something lit
    eng.sleep_now()
    assert eng.led_sink.frames[-1] == {}
    eng.activity()
    assert eng.led_sink.frames[-1]


def test_free_play_sleeps_dark_and_the_waking_key_lights(eng):
    eng.note(60, True)
    assert eng.led_sink.frames[-1]                     # free play lights the key
    eng.fake.t += 11 * 60
    eng.tick()
    assert eng.idle.asleep and eng.backlight.calls[-1] == "off"
    eng.fake.t += 0.1
    eng.tick()
    assert eng.led_sink.frames[-1] == {}               # a held key does not relight a sleeping bar
    eng.note(60, False)
    eng.note(64, True)
    assert not eng.idle.asleep and eng.backlight.calls[-1] == "on"
    assert eng.led_sink.frames[-1]


def test_sleep_and_free_play_settings_live_together(eng):
    for k, v in (("sleep_after_min", 5), ("fp_style", "rainbow"), ("led_mirror", True)):
        eng.set_setting(k, v)
    s = eng.settings
    assert (s["sleep_after_min"], s["fp_style"], s["led_mirror"]) == (5, "rainbow", True)
    assert eng.idle.timeout_s == 300


def test_play_along_running_never_sleeps(eng):
    eng.set_setting("sleep_after_min", 2)
    eng.set_setting("mode", "along")
    eng.open("examples/c-major-scale-rh")
    eng.transport("play")
    for _ in range(20):
        eng.fake.t += 10
        eng.tick()
    a = eng.attempt
    assert a.session.finished or not eng.idle.asleep


def test_sleep_setting_is_validated(eng):
    with pytest.raises(ValueError):
        eng.set_setting("sleep_after_min", 7)
    eng.set_setting("sleep_after_min", 0)
    eng.fake.t += 10 ** 6
    eng.tick()
    assert not eng.idle.asleep


# ------------------------------------------------------------------ importer


@pytest.fixture
def imp(tmp_path):
    scores = tmp_path / "scores"
    return I.Importer(str(tmp_path), str(scores), which=lambda _: None)


def test_sniffing_and_slugs():
    assert I.sniff_kind("x.MID", b"") == "midi"
    assert I.sniff_kind("noext", b"MThd\x00") == "midi"
    assert I.sniff_kind("noext", b"%PDF-1.7") == "sheet"
    assert I.sniff_kind("noext", b"<?xml?><score-partwise>") == "musicxml"
    assert I.sniff_kind("a.exe", b"MZ") is None
    assert I.slugify("Clair de Lune (Debussy).mxl") == "Clair-de-Lune-Debussy"
    assert I.slugify("../../etc/passwd") == "passwd"


@pytest.mark.parametrize("name", ["grand-staff.mid", "grand-staff.musicxml", "grand-staff.mxl"])
def test_symbolic_inputs_become_playable_scores_and_midi(imp, name):
    with open(os.path.join(FIX, name), "rb") as fh:
        job = imp.submit_file(name, fh.read())
    imp.process_now(job)
    assert job.status == "done", job.error
    assert job.notes == 11 and job.score_id.startswith("scores/")
    assert os.path.isfile(job.lightscore_path) and job.lightscore_path.endswith(".lightscore.json")
    with open(job.midi_path, "rb") as fh:
        assert fh.read(4) == b"MThd"
    lib = E.scan_library([("scores", imp.scores_dir)])
    assert [e.status for e in lib] == ["ready"]


def test_missing_tools_fail_with_a_hint_not_a_crash(imp, monkeypatch):
    job = imp.submit_file("song.mp3", b"ID3" + b"\0" * 100)
    imp.process_now(job)
    assert job.status == "failed" and "ffmpeg" in job.error
    monkeypatch.delenv("FINGERLIGHT_AUDIVERIS", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _: None)
    job = imp.submit_file("scan.pdf", b"%PDF-1.4 fake")
    imp.process_now(job)
    assert job.status == "failed" and "Audiveris" in job.error


def test_audio_path_with_stub_transcriber(imp, tmp_path):
    """ffmpeg and basic-pitch stubbed: proves the plumbing, not the model."""
    def run(cmd, **kw):
        if cmd[0] == "ffmpeg":
            open(cmd[-1], "wb").close()
        elif cmd[0] == "basic-pitch":
            shutil.copy(os.path.join(FIX, "grand-staff.mid"), os.path.join(cmd[1], "a_basic_pitch.mid"))
    imp.which = lambda n: n if n in ("ffmpeg", "basic-pitch") else None
    imp.run = run
    job = imp.submit_file("my recording.mp3", b"ID3" + b"\0" * 64)
    imp.process_now(job)
    assert job.status == "done", job.error
    assert any("transcribed" in w for w in job.warnings)
    with open(job.lightscore_path) as fh:
        assert json.load(fh)["meta"]["source"] == "audio"


def test_link_to_a_file_is_downloaded(imp):
    class Resp:
        headers = {"Content-Type": "audio/midi"}

        def __init__(self):
            with open(os.path.join(FIX, "grand-staff.mid"), "rb") as fh:
                self.data = fh.read()

        def geturl(self):
            return "https://example.org/files/minuet.mid"

        def read(self, n):
            return self.data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    imp.opener = lambda req, timeout: Resp()
    job = imp.submit_url("https://example.org/files/minuet.mid")
    imp.process_now(job)
    assert job.status == "done", job.error
    assert job.kind == "midi"


def test_web_page_link_without_ytdlp_explains(imp):
    class Page:
        headers = {"Content-Type": "text/html; charset=utf-8"}

        def geturl(self):
            return "https://video.example/watch"

        def read(self, n):
            return b"<html></html>"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    imp.opener = lambda req, timeout: Page()
    job = imp.process_now(imp.submit_url("https://video.example/watch"))
    assert job.status == "failed" and "yt-dlp" in job.error


def test_bad_submissions_are_refused(imp):
    with pytest.raises(ValueError):
        imp.submit_file("a.exe", b"MZ....")
    with pytest.raises(ValueError):
        imp.submit_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        imp.submit_file("a.mid", b"")


def test_private_client_check():
    assert I.is_private_client("192.168.1.20") and I.is_private_client("127.0.0.1")
    assert I.is_private_client("::ffff:10.0.0.5") and I.is_private_client("fe80::1")
    assert not I.is_private_client("8.8.8.8")


# ---------------------------------------------------------------- over HTTP


@pytest.fixture
def server(tmp_path):
    import threading

    import server as S
    eng = E.Engine(str(tmp_path), [("scores", str(tmp_path / "scores"))])
    imp = I.Importer(str(tmp_path), str(tmp_path / "scores"), on_change=eng.notify,
                     on_done=eng.rescan, which=lambda _: None)
    imp.start()
    eng.imports_provider = imp.snapshot
    S.Handler.engine, S.Handler.importer = eng, imp
    srv = S.Server(("127.0.0.1", 0), S.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield "http://127.0.0.1:%d" % srv.server_address[1], eng
    srv.stopping = True
    imp.stop.set()
    srv.shutdown()
    srv.server_close()
    S.Handler.importer = None


def test_upload_over_http_lands_in_library_with_midi_download(server):
    base, eng = server
    with urllib.request.urlopen(base + "/import", timeout=5) as r:
        assert b"Add music" in r.read()
    with open(os.path.join(FIX, "grand-staff.mid"), "rb") as fh:
        req = urllib.request.Request(base + "/api/import", data=fh.read(), method="POST",
                                     headers={"X-Filename": "Minuet%20in%20G.mid",
                                              "Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=5) as r:
        jid = json.load(r)["job"]["id"]
    for _ in range(100):
        with urllib.request.urlopen(base + "/api/imports", timeout=5) as r:
            jobs = json.load(r)
        if jobs[0]["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert jobs[0]["status"] == "done", jobs[0]
    assert any(e["id"] == jobs[0]["score_id"] for e in eng.state()["library"])
    with urllib.request.urlopen(base + "/api/imports/%s/midi" % jid, timeout=5) as r:
        assert r.read(4) == b"MThd"
        assert "attachment" in r.headers["Content-Disposition"]


def test_wake_and_sleep_endpoints(server):
    base, eng = server
    for path in ("/api/sleep",):
        urllib.request.urlopen(urllib.request.Request(base + path, data=b"{}", method="POST",
                               headers={"Content-Type": "application/json"}), timeout=5).read()
    assert eng.idle.asleep
    urllib.request.urlopen(urllib.request.Request(base + "/api/wake", data=b"{}", method="POST",
                           headers={"Content-Type": "application/json"}), timeout=5).read()
    assert not eng.idle.asleep
