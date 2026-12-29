---
name: importer
description: The import service on the Pi — PDF/photo, MusicXML, MIDI, audio or a link in; fingered light-score and MIDI out; setup, limits, what is verified
date: 2026-12-13
aliases: [import, import service, music input, midi output, upload]
tags: [software, app]
---

# Import service — any music in, a lesson out

Entrance: [index](index.md) · Where the result is played: [app](app.md) · How music becomes light:
[score](score.md)

The Pi serves an upload page to the local network. Anyone on the same Wi-Fi opens
`http://<pi-hostname>.local:8080/import` on a phone or laptop, drops a file or pastes a
link, and the piece appears in the touchscreen Library a moment later — hands split,
fingered, ready to practise — with a downloadable MIDI file that carries the fingering.

Code: `software/app/importer.py` (jobs, pipeline), `software/app/static/import.html|js`
(the page), `software/score/src/fingerlight_score/midifile.py` (MIDI in/out). Routes are
listed at the top of `software/app/server.py`.

## Pipeline

```
upload / link ──► sniff type ──► convert ─────────────────────► light-score ──► Library
                                  │                                   │
   .musicxml .xml .mxl ───────────┤ musicxml_to_lightscore            ├──► <title>.mid
   .mid .midi ────────────────────┤ midi_to_lightscore                │    (R/L tracks,
   .pdf .png .jpg .tif ── Audiveris OMR ──► MusicXML ──► as above      │     fingers as lyrics)
   .mp3 .wav .flac .m4a ── ffmpeg ──► basic-pitch ──► .mid ──► as MIDI │
   http(s) link ── download a file, or yt-dlp a page to audio ─► as above
```

Every result passes the player's own reader (`fingerlight.lightscore.parse`) before it is
written to `~/.fingerlight/scores/`, so a job that says *ready* is always playable. MIDI
results go to `~/.fingerlight/midi/`; working files to `~/.fingerlight/imports/<job>/`.

## What each input needs

| Input | Extra software on the Pi | Status |
|---|---|---|
| MusicXML / .mxl | none (stdlib) | **VERIFIED** — tests in `software/app/tests/test_sleep_import.py` run the real fixtures end to end, over HTTP |
| MIDI | none (stdlib) | **VERIFIED** — reader cross-checked against the independent test reader and the MusicXML path (`software/score/tests/test_midifile.py`) |
| Audio | `ffmpeg`, `basic-pitch` (`software/app/deploy/install_importer.sh`) | Plumbing **VERIFIED** with stubbed tools; basic-pitch install and speed on a Pi 5 **UNVERIFIED** |
| PDF / photo | Audiveris (Java OMR) | **UNVERIFIED on the Pi** — and `run_audiveris` itself is still unverified (see [score](score.md), OMR). Fallback: convert on the PC with `software/tools/compile_score.py`, upload the result |
| Link to a file | none | **VERIFIED** with a stubbed download |
| Link to a page (video) | `yt-dlp` | **UNVERIFIED**; only for recordings you have the right to use |

A missing tool fails that one job with an install hint on the page; the app keeps running.
Set `FINGERLIGHT_TRANSCRIBE="mytool {in} {out_dir}"` to use another audio transcriber
(it must leave one `.mid` in `{out_dir}`), and `FINGERLIGHT_AUDIVERIS=/path/to/audiveris`
to point at an Audiveris install.

## Hands from MIDI

MIDI rarely says which hand plays what. `midifile.py` decides, in order: two note tracks
(or two channels) → the higher-sounding one is the right hand, unless a track is *named*
like "Left"/"LH"/"Bass"; anything else (one track, a band arrangement, transcribed
audio) → the pitch-split Viterbi in `hands.py` (`hand_mode="auto"`). Percussion (channel
10) and notes outside the 88 keys are dropped with a warning, never clamped.

## MIDI out

`lightscore_to_midi` writes SMF type 1: a tempo track, then *Right hand* (channel 1) and
*Left hand* (channel 2). Each note's finger rides along as a MIDI lyric (`R3` = right
middle finger), so notation apps and DAWs that show lyrics show the fingering.
Times are absolute; a single-tempo score keeps its tempo, a multi-tempo one is written
on a 120 bpm grid (exact in ms, the bar lines will not match). From the PC:
`python software/tools/compile_score.py song.mid --midi`.

## Safety and limits

- Uploads are accepted only from private, loopback or link-local addresses — never from
  a forwarded port. There is no login: anyone on your Wi-Fi can add music.
- 60 MB per file; audio is cut at 15 min; OMR and transcription have timeouts.
- One job at a time (each heavy stage wants the whole Pi). The page polls while busy;
  the touchscreen shows a toast when a job finishes or fails.
- Imports wake the screen (see [screen-sleep](screen-sleep.md)).

## Try it on a PC

```
python software/app/server.py --preview --port 8080
# then open http://127.0.0.1:8080/import and drop software/score/tests/fixtures/grand-staff.mxl
curl --data-binary @song.mid -H "X-Filename: song.mid" http://127.0.0.1:8080/api/import
```
