"""Standard MIDI Files in and out -- stdlib only, so it runs on the Pi as well as the PC.

Two directions:

* :func:`read_midi_notes` / :func:`midi_to_lightscore` -- a ``.mid`` (from a notation
  app, a DAW, or the audio transcriber) becomes :class:`~fingerlight_score.notes.Note`\\ s,
  then a fingered light-score through the same DP every other input uses.
* :func:`lightscore_to_midi` -- a light-score becomes a ``.mid`` again, one track per
  hand, with the finger of every note written as a MIDI *lyric* meta event ("R3" =
  right hand, middle finger).  That file is the "MIDI output" of the import service:
  any DAW or notation app can open it, and the fingering travels with it.

Staff / hand information in a MIDI file is weak.  The rule here, in order:

1. Exactly two tracks (or, in a format-0 file, two channels) carry notes -> the
   higher-sounding one is staff 1 (right hand), the other staff 2, and the notes are
   marked ``staff_is_explicit=True`` so ``hand_mode="auto"`` trusts the split.
   A track named like "left"/"LH"/"bass" wins over the pitch comparison.
2. Anything else (one track, a full band arrangement, audio transcription) -> every
   note gets ``staff=1, staff_is_explicit=False`` and ``hand_mode="auto"`` falls back
   to the pitch-split Viterbi in ``hands.py``.

Percussion (channel 10, index 9) is dropped; notes outside the 88 keys are dropped
with a warning, never clamped (a clamped note would light the wrong key).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .emit import to_lightscore
from .fingering import assign_fingering
from .notes import Note

LOWEST, HIGHEST = 21, 108
DRUM_CHANNEL = 9
DEFAULT_US_PER_QUARTER = 500_000          # 120 bpm, the SMF default
LEFT_WORDS = ("left", "lh", "l.h", "bass", "links", "gauche", "左")
RIGHT_WORDS = ("right", "rh", "r.h", "treble", "melody", "rechts", "droite", "右")


@dataclass
class MidiRead:
    """What :func:`read_midi_notes` found, before hands or fingers are decided."""

    notes: List[Note]
    tempo: List[dict]                         # lightscore tempo map: [{"t": ms, "bpm": x}]
    title: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


# ------------------------------------------------------------------------------ reading


def _varlen(data: bytes, i: int) -> Tuple[int, int]:
    value = 0
    for _ in range(4):
        b = data[i]
        i += 1
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            return value, i
    raise ValueError("variable-length quantity longer than 4 bytes")


def _track_events(data: bytes):
    """(tick, kind, payload) for one MTrk body.  Tolerant of running status."""
    out = []
    i, tick, status = 0, 0, None
    n = len(data)
    while i < n:
        delta, i = _varlen(data, i)
        tick += delta
        if i >= n:
            break
        b = data[i]
        if b & 0x80:
            status = b
            i += 1
        elif status is None:
            raise ValueError("running status with no previous status byte")
        if status == 0xFF:
            mtype = data[i]
            length, i = _varlen(data, i + 1)
            payload = data[i:i + length]
            i += length
            if mtype == 0x2F:
                break
            if mtype == 0x51 and length == 3:
                out.append((tick, "tempo", int.from_bytes(payload, "big")))
            elif mtype == 0x03:
                out.append((tick, "name", payload.decode("utf-8", "replace").strip()))
            status = None                      # meta/sysex cancel running status
        elif status in (0xF0, 0xF7):
            length, i = _varlen(data, i)
            i += length
            status = None
        else:
            kind, ch = status & 0xF0, status & 0x0F
            if kind in (0xC0, 0xD0):
                i += 1
                continue
            d1, d2 = data[i], data[i + 1]
            i += 2
            if kind == 0x90 and d2 > 0:
                out.append((tick, "on", (ch, d1, d2)))
            elif kind == 0x80 or kind == 0x90:
                out.append((tick, "off", (ch, d1)))
            elif kind == 0xB0 and d1 == 64:
                out.append((tick, "pedal", (ch, d2)))
    return out


def read_midi_notes(source) -> MidiRead:
    """Parse a Standard MIDI File (path or bytes) into notes in milliseconds."""
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        with open(source, "rb") as fh:
            data = fh.read()
    if data[:4] != b"MThd":
        raise ValueError("not a Standard MIDI File (no MThd header)")
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntrks, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise ValueError("SMPTE-timed MIDI files are not supported; re-export with PPQ timing")
    ppq = division or 480

    tracks: List[list] = []
    i = 8 + hlen
    while len(tracks) < ntrks and i + 8 <= len(data):
        tag = data[i:i + 4]
        length = struct.unpack(">I", data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + length]
        i += 8 + length
        if tag == b"MTrk":
            tracks.append(_track_events(body))

    # one tempo map for the whole file (format 1 keeps it in track 0, but accept any)
    tempo_ev = sorted((t, us) for tr in tracks for (t, k, us) in tr if k == "tempo")

    def tick_to_us_factory():
        pts = [(0, 0.0, DEFAULT_US_PER_QUARTER)]   # (tick, us at tick, us/quarter from here)
        for t, us in tempo_ev:
            t0, u0, q0 = pts[-1]
            if t == t0:
                pts[-1] = (t0, u0, us)
            else:
                pts.append((t, u0 + (t - t0) * q0 / ppq, us))

        def f(tick: int) -> float:
            lo = 0
            for j in range(len(pts)):
                if pts[j][0] <= tick:
                    lo = j
                else:
                    break
            t0, u0, q0 = pts[lo]
            return u0 + (tick - t0) * q0 / ppq
        return f, pts

    to_us, pts = tick_to_us_factory()
    tempo_map = [{"t": int(round(u / 1000.0)), "bpm": round(60_000_000 / q, 3)} for (_, u, q) in pts]
    # collapse repeats
    tm: List[dict] = []
    for e in tempo_map:
        if not tm or tm[-1]["bpm"] != e["bpm"]:
            tm.append(e)

    warnings: List[str] = []
    title = None
    # group notes by (track, channel) "voice"
    voices: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]] = {}
    names: Dict[int, str] = {}
    dropped_range = dropped_drums = 0
    for ti, tr in enumerate(tracks):
        open_: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        for tick, kind, p in tr:
            if kind == "name":
                names.setdefault(ti, p)
                continue
            if kind not in ("on", "off"):
                continue
            ch, pitch = p[0], p[1]
            if ch == DRUM_CHANNEL:
                if kind == "on":
                    dropped_drums += 1
                continue
            key = (ch, pitch)
            if kind == "on":
                open_.setdefault(key, []).append((tick, p[2]))
            else:
                stack = open_.get(key)
                if stack:
                    t0, vel = stack.pop(0)
                    voices.setdefault((ti, ch), []).append((t0, tick, pitch, vel))
        for (ch, pitch), stack in open_.items():          # never released: end at last tick
            last = tr[-1][0] if tr else 0
            for t0, vel in stack:
                voices.setdefault((ti, ch), []).append((t0, max(last, t0 + ppq // 4), pitch, vel))

    if fmt == 1 and 0 in names and not any(k[0] == 0 for k in voices):
        title = names[0] or None                            # conductor track name = song title

    # staff assignment (see module docstring)
    note_voices = [k for k, v in voices.items() if v]
    staff_of: Dict[Tuple[int, int], int] = {}
    explicit = False
    if len(note_voices) == 2:
        a, b = note_voices

        def hint(k):
            nm = names.get(k[0], "").lower()
            if any(w in nm for w in LEFT_WORDS):
                return "L"
            if any(w in nm for w in RIGHT_WORDS):
                return "R"
            return None

        ha, hb = hint(a), hint(b)
        if ha == "L" or hb == "R":
            right, left = b, a
        elif ha == "R" or hb == "L":
            right, left = a, b
        else:
            mean = lambda k: sum(n[2] for n in voices[k]) / len(voices[k])  # noqa: E731
            right, left = (a, b) if mean(a) >= mean(b) else (b, a)
        staff_of = {right: 1, left: 2}
        explicit = True
    elif len(note_voices) > 2:
        warnings.append("%d note tracks/channels found; hands will be split by pitch"
                        % len(note_voices))

    notes: List[Note] = []
    for k, items in voices.items():
        for t0, t1, pitch, vel in items:
            if not LOWEST <= pitch <= HIGHEST:
                dropped_range += 1
                continue
            s_ms = int(round(to_us(t0) / 1000.0))
            e_ms = int(round(to_us(t1) / 1000.0))
            notes.append(Note(t_ms=s_ms, d_ms=max(1, e_ms - s_ms), pitch=pitch,
                              staff=staff_of.get(k, 1), velocity=vel,
                              staff_is_explicit=explicit))
    if dropped_range:
        warnings.append("dropped %d note(s) outside the 88 keys (A0..C8)" % dropped_range)
    if dropped_drums:
        warnings.append("dropped %d percussion note(s) on channel 10" % dropped_drums)
    if not notes:
        raise ValueError("the MIDI file has no playable piano notes")

    # same pitch re-struck before release in the source -> trim the earlier one
    notes.sort(key=lambda n: (n.pitch, n.t_ms))
    trimmed: List[Note] = []
    for n in notes:
        if trimmed and trimmed[-1].pitch == n.pitch and trimmed[-1].t_ms + trimmed[-1].d_ms > n.t_ms:
            prev = trimmed[-1]
            if n.t_ms == prev.t_ms:
                continue                                  # exact duplicate
            trimmed[-1] = Note(prev.t_ms, max(1, n.t_ms - prev.t_ms), prev.pitch, prev.staff,
                               prev.velocity, prev.staff_is_explicit)
        trimmed.append(n)
    trimmed.sort(key=lambda n: (n.t_ms, n.pitch))
    return MidiRead(notes=trimmed, tempo=tm, title=title, warnings=warnings)


def midi_to_lightscore(source, *, hand_mode: str = "auto", meta: Optional[dict] = None,
                       source_kind: str = "midi") -> dict:
    """``.mid`` -> fingered light-score dict (same contract as ``musicxml_to_lightscore``)."""
    rd = read_midi_notes(source)
    fingered = assign_fingering(rd.notes, hand_mode=hand_mode)
    out_meta = {"source": source_kind}
    if not isinstance(source, (bytes, bytearray)):
        out_meta["source_file"] = str(source)
    if rd.title:
        out_meta["title"] = rd.title
    if rd.warnings:
        out_meta["warnings"] = list(rd.warnings)
    if meta:
        out_meta.update(meta)
    doc = to_lightscore(fingered, meta=out_meta)
    if rd.tempo:
        doc["tempo"] = rd.tempo
    return doc


# ------------------------------------------------------------------------------ writing


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _meta(mtype: int, payload: bytes) -> bytes:
    return bytes([0xFF, mtype]) + _vlq(len(payload)) + payload


def _track(events: Iterable[Tuple[int, int, bytes]]) -> bytes:
    """events: (tick, order, raw bytes) -- order breaks ties (offs before ons)."""
    body = bytearray()
    last = 0
    for tick, _, raw in sorted(events, key=lambda e: (e[0], e[1])):
        body += _vlq(tick - last) + raw
        last = tick
    body += _vlq(0) + _meta(0x2F, b"")
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def lightscore_to_midi(doc: dict, *, ppq: int = 480, fingers_as_lyrics: bool = True) -> bytes:
    """Light-score dict -> SMF format-1 bytes: a tempo track, then right hand, left hand.

    Times are written at a constant 120 bpm grid (1 ms = ppq/500 ticks), with the
    light-score's own tempo map copied in as tempo events only when it has a single
    tempo -- light-score notes already carry absolute ms, so a constant clock is the
    loss-free choice.  The finger of each note rides along as a lyric ("R3").
    """
    notes = doc.get("notes") or []
    tempo = doc.get("tempo") or []
    bpm = float(tempo[0]["bpm"]) if len(tempo) == 1 else 120.0
    us_q = int(round(60_000_000 / bpm))
    ticks_per_ms = ppq * 1000.0 / us_q

    def tk(ms):
        return int(round(ms * ticks_per_ms))

    title = str((doc.get("meta") or {}).get("title") or "Finger Light score")
    t0 = [(0, 0, _meta(0x03, title.encode("utf-8")[:120])),
          (0, 1, _meta(0x51, us_q.to_bytes(3, "big"))),
          (0, 2, _meta(0x58, bytes([4, 2, 24, 8])))]
    tracks = [_track(t0)]
    for hand, ch, name in (("R", 0, "Right hand"), ("L", 1, "Left hand")):
        ev = [(0, 0, _meta(0x03, name.encode())), (0, 1, bytes([0xC0 | ch, 0]))]
        for n in notes:
            if n.get("h") != hand:
                continue
            on, off = tk(n["t"]), tk(n["t"] + max(1, n["d"]))
            vel = int(n.get("v") or 80)
            if fingers_as_lyrics and n.get("f"):
                ev.append((on, 2, _meta(0x05, ("%s%d" % (hand, n["f"])).encode())))
            ev.append((on, 3, bytes([0x90 | ch, n["p"], max(1, min(127, vel))])))
            ev.append((off, 0, bytes([0x80 | ch, n["p"], 0])))
        tracks.append(_track(ev))
    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), ppq)
    return header + b"".join(tracks)


def write_midi(path, doc: dict, **kw) -> None:
    data = lightscore_to_midi(doc, **kw)
    tmp = str(path) + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    import os
    os.replace(tmp, path)


__all__ = ["MidiRead", "read_midi_notes", "midi_to_lightscore", "lightscore_to_midi",
           "write_midi"]
