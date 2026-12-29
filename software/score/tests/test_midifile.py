"""MIDI in/out (fingerlight_score.midifile): fixtures, hands, round trip, edge cases."""

import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from fingerlight_score.midifile import (  # noqa: E402
    lightscore_to_midi, midi_to_lightscore, read_midi_notes)
from fingerlight_score.musicxml import musicxml_to_lightscore  # noqa: E402
from midi_ground_truth import read_midi as ground_truth  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def key(doc, fields=("t", "p", "h")):
    return [tuple(n[f] for f in fields) for n in doc["notes"]]


def test_grand_staff_matches_musicxml_path():
    a = midi_to_lightscore(os.path.join(FIX, "grand-staff.mid"))
    b = musicxml_to_lightscore(os.path.join(FIX, "grand-staff.musicxml"))
    assert key(a) == key(b)
    assert a["meta"]["source"] == "midi"


@pytest.mark.parametrize("name", ["grand-staff", "hard"])
def test_reader_agrees_with_independent_ground_truth(name):
    path = os.path.join(FIX, name + ".mid")
    ours = read_midi_notes(path).notes
    gt = ground_truth(path)
    assert [(n.t_ms, n.pitch) for n in ours] == [(n.t_ms, n.pitch) for n in gt]
    assert [n.d_ms for n in ours] == [max(1, n.d_ms) for n in gt]


def test_tempo_change_is_read():
    rd = read_midi_notes(os.path.join(FIX, "hard.mid"))
    assert [e["bpm"] for e in rd.tempo] == [120.0, 60.0]


@pytest.mark.parametrize("name", ["grand-staff", "hard"])
def test_round_trip_lightscore_midi_lightscore(name):
    doc = musicxml_to_lightscore(os.path.join(FIX, name + ".musicxml"))
    back = midi_to_lightscore(lightscore_to_midi(doc))
    assert key(back, ("t", "d", "p", "h")) == key(doc, ("t", "d", "p", "h"))


def test_fingers_are_written_as_lyrics():
    doc = musicxml_to_lightscore(os.path.join(FIX, "grand-staff.musicxml"))
    data = lightscore_to_midi(doc)
    lyrics = data.count(b"\xff\x05\x02")
    assert lyrics == len(doc["notes"])
    first = doc["notes"][0]
    assert ("%s%d" % (first["h"], first["f"])).encode() in data


def _smf(track_bodies, fmt=1, ppq=480):
    out = b"MThd" + struct.pack(">IHHH", 6, fmt, len(track_bodies), ppq)
    for body in track_bodies:
        body = body + b"\x00\xff\x2f\x00"
        out += b"MTrk" + struct.pack(">I", len(body)) + body
    return out


def test_single_track_falls_back_to_pitch_split_and_drops_drums_and_range():
    # one track: C2 (bass) + C6 (treble) together, a drum hit, and a note above C8
    body = (b"\x00\x90\x24\x50" b"\x00\x90\x54\x50" b"\x00\x99\x24\x50" b"\x00\x90\x7a\x50"
            b"\x83\x60\x80\x24\x00" b"\x00\x80\x54\x00" b"\x00\x89\x24\x00" b"\x00\x80\x7a\x00")
    rd = read_midi_notes(_smf([body], fmt=0))
    assert sorted(n.pitch for n in rd.notes) == [36, 84]
    assert not rd.notes[0].staff_is_explicit
    assert any("outside the 88 keys" in w for w in rd.warnings)
    assert any("percussion" in w for w in rd.warnings)
    doc = midi_to_lightscore(_smf([body], fmt=0))
    hands = {n["p"]: n["h"] for n in doc["notes"]}
    assert hands == {36: "L", 84: "R"}


def test_named_left_track_wins_over_pitch():
    # track 1 named "Left Hand" but sitting higher than track 2: the name decides
    name_l = b"\x00\xff\x03\x09Left Hand"
    t1 = name_l + b"\x00\x90\x48\x50\x83\x60\x80\x48\x00"
    t2 = b"\x00\x91\x40\x50\x83\x60\x81\x40\x00"
    rd = read_midi_notes(_smf([b"", t1, t2]))
    staff = {n.pitch: n.staff for n in rd.notes}
    assert staff == {72: 2, 64: 1}


def test_garbage_is_rejected():
    with pytest.raises(ValueError):
        read_midi_notes(b"not a midi file")
    with pytest.raises(ValueError):
        read_midi_notes(_smf([b""]))            # no notes at all
