"""Turn the MIDI of a piano take into edit markers, so the film can cut on the notes.

    python software/tools/midi_to_markers.py take.mid
    python software/tools/midi_to_markers.py take.mid --fps 24 --min-gap 0.4 --hand L

Writes, beside the input:
  <stem>.markers.csv  -- seconds, timecode, pitch, note name, hand guess, velocity
  <stem>.markers.edl  -- a marker list for DaVinci Resolve
                         (Timeline > Import > Timeline Markers from EDL; the exact menu
                         name may differ between Resolve versions -- UNVERIFIED here)

Hands are guessed the same way the score compiler guesses them for MIDI with no staff
information (software/score/src/fingerlight_score/midifile.py + hands.py).  Chords
count once: notes starting within --chord-ms of each other make one marker.
Handy for cutting a film of the bar to the music.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "software", "score", "src"))

from fingerlight_score.hands import assign_hands, resolve_hand_mode  # noqa: E402
from fingerlight_score.midifile import read_midi_notes  # noqa: E402

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
COLORS = {"R": "ResolveColorBlue", "L": "ResolveColorGreen"}


def note_name(p: int) -> str:
    return "%s%d" % (NAMES[p % 12], p // 12 - 1)


def timecode(seconds: float, fps: int, start_frames: int = 0) -> str:
    f = int(round(seconds * fps)) + start_frames
    return "%02d:%02d:%02d:%02d" % (f // (3600 * fps), f // (60 * fps) % 60, f // fps % 60, f % fps)


def parse_tc(tc: str, fps: int) -> int:
    h, m, s, f = (int(x) for x in tc.split(":"))
    return ((h * 60 + m) * 60 + s) * fps + f


def markers(path: str, chord_ms: int = 40, min_gap: float = 0.0, hand: str = "both"):
    rd = read_midi_notes(path)
    notes = rd.notes
    hands = assign_hands(notes, resolve_hand_mode(notes, "auto"))
    out = []
    i = 0
    while i < len(notes):
        group = [i]
        while i + len(group) < len(notes) and notes[i + len(group)].t_ms - notes[i].t_ms <= chord_ms:
            group.append(i + len(group))
        top = max(group, key=lambda k: notes[k].pitch)
        hs = {hands[id(notes[k])] for k in group}
        h = "R" if "R" in hs and (hand != "L") else ("L" if "L" in hs else "R")
        if hand in ("both", h):
            t = notes[i].t_ms / 1000.0
            if not out or t - out[-1]["t"] >= min_gap:
                out.append({"t": t, "pitch": notes[top].pitch, "hand": h,
                            "velocity": notes[top].velocity or 0, "size": len(group)})
        i += len(group)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MIDI take -> edit markers (CSV + Resolve EDL)")
    ap.add_argument("midi")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--start-tc", default="01:00:00:00", help="timeline start (Resolve default 01:00:00:00)")
    ap.add_argument("--chord-ms", type=int, default=40, help="onsets closer than this are one chord")
    ap.add_argument("--min-gap", type=float, default=0.0, help="drop markers closer than this many seconds")
    ap.add_argument("--hand", choices=("both", "L", "R"), default="both")
    args = ap.parse_args(argv)

    ms = markers(args.midi, args.chord_ms, args.min_gap, args.hand)
    stem = os.path.splitext(args.midi)[0]
    start = parse_tc(args.start_tc, args.fps)
    with open(stem + ".markers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["seconds", "timecode", "pitch", "note", "hand", "velocity", "notes_in_chord"])
        for m in ms:
            w.writerow(["%.3f" % m["t"], timecode(m["t"], args.fps, start), m["pitch"],
                        note_name(m["pitch"]), m["hand"], m["velocity"], m["size"]])
    with open(stem + ".markers.edl", "w", newline="\r\n", encoding="utf-8") as fh:
        fh.write("TITLE: %s markers\nFCM: NON-DROP FRAME\n\n" % os.path.basename(stem))
        for n, m in enumerate(ms, 1):
            a = timecode(m["t"], args.fps, start)
            b = timecode(m["t"] + 1.0 / args.fps, args.fps, start)
            fh.write("%03d  001      V     C        %s %s %s %s  \n" % (n, a, b, a, b))
            fh.write(" |C:%s |M:%s %s |D:1\n\n" % (COLORS[m["hand"]], m["hand"], note_name(m["pitch"])))
    print("%d markers -> %s.markers.csv, %s.markers.edl" % (len(ms), stem, stem))
    return 0


if __name__ == "__main__":
    sys.exit(main())
