"""Import service: sheet-music PDF / photo, MusicXML, MIDI, audio, or a link -> light-score + MIDI.

Runs inside the app server on the Pi, so anyone on the same Wi-Fi can open
``http://<pi>.local:8080/import`` on a phone, drop a file (or paste a link), and a
minute later the piece is in the touchscreen's Library -- fingered, hand-split and
ready to practise -- with a downloadable ``.mid`` (fingering included as lyrics).

One job at a time, on one worker thread, because every heavy stage (OMR, audio
transcription) wants the whole Pi.  Stages per input kind:

==================  =====================================================================
input               pipeline
==================  =====================================================================
.musicxml/.xml/.mxl  musicxml_to_lightscore (the tested PC compiler, now on the Pi)
.mid/.midi           midifile.midi_to_lightscore (stdlib reader -> hands -> fingering DP)
.pdf/.png/.jpg/.tif  Audiveris OMR -> MusicXML -> as above            (UNVERIFIED on a Pi)
.mp3/.wav/.flac/...  ffmpeg -> mono wav -> basic-pitch -> .mid -> as MIDI (UNVERIFIED on a Pi)
http(s) link         direct file download; a web page (YouTube etc.) goes through yt-dlp
                     to audio -- only for recordings you have the right to use
==================  =====================================================================

Every output is validated with the firmware's own reader (``fingerlight.lightscore``)
before it lands in ``~/.fingerlight/scores``, so a finished job is always playable.
The external tools are looked up at run time; a missing one fails that one job with
an install hint instead of breaking the app.
"""

from __future__ import annotations

import ipaddress
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from typing import Callable, List, Optional

from fingerlight.lightscore import parse as parse_lightscore

MAX_BYTES = 60 * 1024 * 1024
KEEP_JOBS = 30

KIND_BY_SUFFIX = {
    ".musicxml": "musicxml", ".xml": "musicxml", ".mxl": "musicxml",
    ".mid": "midi", ".midi": "midi", ".kar": "midi",
    ".pdf": "sheet", ".png": "sheet", ".jpg": "sheet", ".jpeg": "sheet",
    ".tif": "sheet", ".tiff": "sheet",
    ".mp3": "audio", ".wav": "audio", ".flac": "audio", ".ogg": "audio",
    ".m4a": "audio", ".aac": "audio", ".opus": "audio", ".webm": "audio",
}
ACCEPT = sorted(KIND_BY_SUFFIX)

HINTS = {
    "audiveris": "PDF/photo import needs Audiveris (optical music recognition). "
                 "Install it on the Pi (docs/importer.md), or export MusicXML from "
                 "MuseScore and upload that instead.",
    "basic-pitch": "Audio import needs basic-pitch (pip install basic-pitch) on the Pi, "
                   "or set FINGERLIGHT_TRANSCRIBE to another transcriber (docs/importer.md).",
    "ffmpeg": "Audio import needs ffmpeg: sudo apt install ffmpeg",
    "yt-dlp": "This link is a web page, not a file. Paste a direct link to a .mid/.pdf/"
              ".mp3, or install yt-dlp (pip install yt-dlp) for video/streaming pages.",
}


class ImportError_(Exception):
    """A job failed for a reason worth showing the user verbatim."""


@dataclass
class Job:
    id: str
    source: str                     # file name or URL as given
    kind: str = "?"                 # musicxml | midi | sheet | audio | link
    status: str = "queued"          # queued | running | done | failed
    stage: str = "waiting"
    created: float = field(default_factory=time.time)
    finished: Optional[float] = None
    title: str = ""
    score_id: str = ""              # library id once done ("scores/<stem>")
    notes: int = 0
    warnings: List[str] = field(default_factory=list)
    error: str = ""
    # private paths (not sent to clients)
    workdir: str = ""
    input_path: str = ""
    url: str = ""
    lightscore_path: str = ""
    midi_path: str = ""

    def public(self) -> dict:
        d = asdict(self)
        for k in ("workdir", "input_path", "url", "lightscore_path", "midi_path"):
            d.pop(k)
        d["has_midi"] = bool(self.midi_path and os.path.exists(self.midi_path))
        d["has_lightscore"] = bool(self.lightscore_path and os.path.exists(self.lightscore_path))
        return d


def slugify(name: str) -> str:
    stem = os.path.basename(name)
    low = stem.lower()
    for suf in sorted(KIND_BY_SUFFIX, key=len, reverse=True):
        if low.endswith(suf):
            stem = stem[: -len(suf)]
            break
    stem = re.sub(r"[^\w\- ]+", "", stem, flags=re.UNICODE).strip().replace(" ", "-")
    return (stem or "imported")[:60]


def sniff_kind(name: str, head: bytes) -> Optional[str]:
    low = name.lower()
    for suf, kind in KIND_BY_SUFFIX.items():
        if low.endswith(suf):
            return kind
    if head.startswith(b"MThd"):
        return "midi"
    if head.startswith(b"%PDF"):
        return "sheet"
    if head.startswith(b"PK"):
        return "musicxml"           # .mxl is a zip
    if b"<score-partwise" in head or b"<score-timewise" in head:
        return "musicxml"
    if head[:3] == b"ID3" or head[:4] in (b"RIFF", b"fLaC", b"OggS") or head[:2] == b"\xff\xfb":
        return "audio"
    return None


def is_private_client(addr: str) -> bool:
    """Uploads are only accepted from the local network (never from a forwarded port)."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


class Importer:
    def __init__(self, home: str, scores_dir: str, on_change: Callable[[], None] = lambda: None,
                 on_done: Callable[[], None] = lambda: None, runner=subprocess.run,
                 which=shutil.which, opener=urllib.request.urlopen):
        self.home = home
        self.scores_dir = scores_dir
        self.midi_dir = os.path.join(home, "midi")
        self.work_root = os.path.join(home, "imports")
        for d in (scores_dir, self.midi_dir, self.work_root):
            os.makedirs(d, exist_ok=True)
        self.on_change, self.on_done = on_change, on_done
        self.run, self.which, self.opener = runner, which, opener
        self._jobs: List[Job] = []
        self._lock = threading.Lock()
        self._q: "queue.Queue[Job]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self.stop = threading.Event()

    # ------------------------------------------------------------------ public

    def start(self) -> None:
        self._thread = threading.Thread(target=self._worker, name="importer", daemon=True)
        self._thread.start()

    def snapshot(self) -> List[dict]:
        with self._lock:
            return [j.public() for j in reversed(self._jobs[-KEEP_JOBS:])]

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            return next((j for j in self._jobs if j.id == job_id), None)

    def submit_file(self, filename: str, data: bytes) -> Job:
        if not data:
            raise ValueError("empty upload")
        if len(data) > MAX_BYTES:
            raise ValueError("file is larger than %d MB" % (MAX_BYTES // 2**20))
        name = os.path.basename(filename or "upload")
        kind = sniff_kind(name, data[:4096])
        if kind is None:
            raise ValueError("unsupported file type -- use one of: " + " ".join(ACCEPT))
        job = self._new_job(name)
        job.kind = kind
        safe = slugify(name) + (os.path.splitext(name)[1].lower() or "")
        job.input_path = os.path.join(job.workdir, safe)
        with open(job.input_path, "wb") as fh:
            fh.write(data)
        return self._enqueue(job)

    def submit_url(self, url: str) -> Job:
        url = (url or "").strip()
        parts = urllib.parse.urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("only http(s) links are accepted")
        job = self._new_job(url)
        job.kind, job.url = "link", url
        return self._enqueue(job)

    def process_now(self, job: Job) -> Job:
        """Run one job on the calling thread (tests, CLI)."""
        self._process(job)
        return job

    # ---------------------------------------------------------------- internals

    def _new_job(self, source: str) -> Job:
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        wd = os.path.join(self.work_root, jid)
        os.makedirs(wd, exist_ok=True)
        return Job(id=jid, source=source, workdir=wd)

    def _enqueue(self, job: Job) -> Job:
        with self._lock:
            self._jobs.append(job)
            del self._jobs[:-KEEP_JOBS]
        self._q.put(job)
        self.on_change()
        return job

    def _set(self, job: Job, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(job, k, v)
        self.on_change()

    def _worker(self) -> None:
        while not self.stop.is_set():
            try:
                job = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            self._process(job)

    def _process(self, job: Job) -> None:
        self._set(job, status="running", stage="starting")
        try:
            doc = self._convert(job)
            self._finish(job, doc)
        except ImportError_ as exc:
            self._set(job, status="failed", stage="failed", error=str(exc), finished=time.time())
        except subprocess.TimeoutExpired as exc:
            self._set(job, status="failed", stage="failed", finished=time.time(),
                      error="%s took too long (over %d s)" % (os.path.basename(str(exc.cmd[0])), exc.timeout))
        except subprocess.CalledProcessError as exc:
            self._set(job, status="failed", stage="failed", finished=time.time(),
                      error="%s failed (exit %s)" % (os.path.basename(str(exc.cmd[0])), exc.returncode))
        except Exception as exc:            # noqa: BLE001 -- shown to the user, logged by caller
            self._set(job, status="failed", stage="failed", finished=time.time(),
                      error="%s: %s" % (type(exc).__name__, exc))

    # -- acquisition -------------------------------------------------------

    def _fetch(self, job: Job) -> None:
        self._set(job, stage="downloading")
        req = urllib.request.Request(job.url, headers={"User-Agent": "FingerLight/1.0"})
        try:
            with self.opener(req, timeout=30) as resp:
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                final = resp.geturl() if hasattr(resp, "geturl") else job.url
                name = os.path.basename(urllib.parse.urlparse(final).path) or "download"
                data = resp.read(MAX_BYTES + 1)
        except OSError as exc:
            raise ImportError_("could not download the link: %s" % exc)
        if len(data) > MAX_BYTES:
            raise ImportError_("the linked file is larger than %d MB" % (MAX_BYTES // 2**20))
        kind = sniff_kind(name, data[:4096])
        if kind is None and ctype in ("text/html", "application/xhtml+xml"):
            return self._fetch_media_page(job)
        if kind is None:
            raise ImportError_("the link is not a file type Finger Light can read (%s)" % (ctype or "unknown"))
        job.kind = kind
        job.input_path = os.path.join(job.workdir, slugify(name) + os.path.splitext(name)[1].lower())
        with open(job.input_path, "wb") as fh:
            fh.write(data)

    def _fetch_media_page(self, job: Job) -> None:
        exe = self.which("yt-dlp")
        if not exe:
            raise ImportError_(HINTS["yt-dlp"])
        self._set(job, stage="fetching audio from the page")
        out = os.path.join(job.workdir, "link.%(ext)s")
        self.run([exe, "--no-playlist", "-x", "--audio-format", "mp3", "--max-filesize", "60m",
                  "--print", "after_move:title", "-o", out, job.url],
                 check=True, timeout=600, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        got = [f for f in os.listdir(job.workdir) if f.startswith("link.")]
        if not got:
            raise ImportError_("yt-dlp finished but produced no audio file")
        job.kind = "audio"
        job.input_path = os.path.join(job.workdir, got[0])

    # -- conversion --------------------------------------------------------

    def _convert(self, job: Job) -> dict:
        if job.kind == "link":
            self._fetch(job)
        kind, path = job.kind, job.input_path
        if kind == "musicxml":
            self._set(job, stage="reading MusicXML")
            from fingerlight_score.musicxml import musicxml_to_lightscore
            return musicxml_to_lightscore(path, hand_mode="auto")
        if kind == "midi":
            self._set(job, stage="reading MIDI")
            from fingerlight_score.midifile import midi_to_lightscore
            return midi_to_lightscore(path, hand_mode="auto")
        if kind == "sheet":
            return self._from_sheet(job)
        if kind == "audio":
            return self._from_audio(job)
        raise ImportError_("unsupported input")

    def _from_sheet(self, job: Job) -> dict:
        from fingerlight_score import omr
        try:
            exe = omr.locate_audiveris()
        except Exception:               # noqa: BLE001 -- any lookup failure means "not installed"
            exe = None
        if not exe:
            raise ImportError_(HINTS["audiveris"])
        self._set(job, stage="reading the sheet music (OMR, can take minutes)")
        return omr.omr_to_lightscore(job.input_path, audiveris_binary=exe,
                                     workdir=os.path.join(job.workdir, "omr"), hand_mode="staff")

    def _from_audio(self, job: Job) -> dict:
        from fingerlight_score.midifile import midi_to_lightscore
        wav = os.path.join(job.workdir, "audio.wav")
        ff = self.which("ffmpeg")
        if ff:
            self._set(job, stage="decoding audio")
            self.run([ff, "-nostdin", "-y", "-i", job.input_path, "-ac", "1", "-ar", "22050",
                      "-t", "900", wav], check=True, timeout=300,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif job.input_path.lower().endswith(".wav"):
            wav = job.input_path
        else:
            raise ImportError_(HINTS["ffmpeg"])
        outdir = os.path.join(job.workdir, "transcribed")
        os.makedirs(outdir, exist_ok=True)
        self._set(job, stage="listening for notes (transcription, can take minutes)")
        custom = os.environ.get("FINGERLIGHT_TRANSCRIBE")
        if custom:          # e.g. "my-transcriber {in} {out_dir}" -- must leave one .mid in out_dir
            cmd = [a.replace("{in}", wav).replace("{out_dir}", outdir) for a in custom.split()]
        else:
            bp = self.which("basic-pitch")
            if not bp:
                raise ImportError_(HINTS["basic-pitch"])
            cmd = [bp, outdir, wav]
        self.run(cmd, check=True, timeout=1800, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        mids = [f for f in os.listdir(outdir) if f.lower().endswith((".mid", ".midi"))]
        if not mids:
            raise ImportError_("the transcriber produced no MIDI file")
        job.warnings.append("transcribed from audio: expect wrong or missing notes; "
                            "check before relying on it")
        return midi_to_lightscore(os.path.join(outdir, mids[0]), hand_mode="auto",
                                  source_kind="audio")

    # -- output ------------------------------------------------------------

    def _unique(self, directory: str, stem: str, suffix: str) -> str:
        path = os.path.join(directory, stem + suffix)
        n = 2
        while os.path.exists(path):
            path = os.path.join(directory, "%s-%d%s" % (stem, n, suffix))
            n += 1
        return path

    def _finish(self, job: Job, doc: dict) -> None:
        from fingerlight_score.midifile import write_midi
        self._set(job, stage="checking the result")
        meta = doc.setdefault("meta", {})
        src_name = os.path.basename(job.input_path) if job.input_path else job.source
        if not meta.get("title") or meta.get("title") in ("link", "audio", "upload"):
            meta["title"] = slugify(job.source if job.kind != "link" else src_name).replace("-", " ")
        meta["source_file"] = os.path.basename(str(meta.get("source_file") or src_name))
        meta["generator"] = "finger-light importer"
        meta["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        score = parse_lightscore(doc)                   # the player's own reader
        stem = slugify(meta["title"])
        ls_path = self._unique(self.scores_dir, stem, ".lightscore.json")
        tmp = ls_path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(doc, fh, indent=1)
            fh.write("\n")
        os.replace(tmp, ls_path)
        midi_path = self._unique(self.midi_dir, stem, ".mid")
        write_midi(midi_path, doc)
        sid = "scores/" + os.path.basename(ls_path)[: -len(".lightscore.json")]
        warnings = list(job.warnings) + [str(w) for w in meta.get("warnings", [])][:8]
        self._set(job, status="done", stage="done", finished=time.time(), title=meta["title"],
                  score_id=sid, notes=len(score.notes), warnings=warnings,
                  lightscore_path=ls_path, midi_path=midi_path)
        self.on_done()
