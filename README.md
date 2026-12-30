# Finger Light

![Two hands play a digital piano in a dark room; the light bar behind the keys glows over the key being pressed](docs/assets/etude-recital.jpg)
*A 3D render from the project film,* Etude for Light.

An LED bar behind the keys of a Casio Privia PX-S1100 that shows which key to press and
**which finger to use** — colour encodes the finger. It reads a score, lights the way
through it, and listens back over MIDI (or a microphone) to know what you actually played.

Drop sheet music, a MIDI file or a recording onto `http://<pi>.local:8080/import` from a
phone, and a minute later it is a fingered, two-hand lesson in the touchscreen's Library.

- **Hardware** — 176 WS2812B LEDs on a 1240 mm rail, a Raspberry Pi 5 with a 5" DSI
  touchscreen, and the *Duet bar* case (MJF nylon, printed by JLC3DP).
- **Firmware** — the Pi-side library: note → LED map, finger colours, the practice state
  machine, MIDI and mic input, the SPI LED driver, screen sleep, bring-up tests.
- **Software** — the touchscreen app and its import service, the score compiler
  (MusicXML / MIDI / OMR / audio → hands → fingering → light-score), a MuJoCo simulation,
  and tools.

Built on [onlaj/Piano-LED-Visualizer](https://github.com/onlaj/Piano-LED-Visualizer) (MIT).
What comes from there, what comes from ScoreForge, and what is new: [provenance](docs/provenance.md).

> **Building one? Start at [build](docs/build.md)** — staged bring-up where every step has a test
> (`firmware/hw/preflight.py`, then `firmware/hw/led_test.py stages`).
> **Setting up the Pi and its touchscreen: [pi-setup](docs/pi-setup.md).**

## Repository layout

```
Finger_Light/
├── hardware/
│   ├── mechanical/      manufacture/ (print-ready STL), cad/ (LED strip STEP), measurements/
│   ├── electrical/      wiring diagram (PNG/SVG)
│   └── bom.csv          parts list with prices (sponsored parts marked)
├── docs/                the note vault — start at docs/index.md (Obsidian or plain Markdown)
├── software/
│   ├── app/             touchscreen app + import service   server.py engine.py importer.py static/ deploy/ tests/
│   ├── score/           score compiler                     src/fingerlight_score/ tests/
│   ├── lightscore/      the firmware <-> compiler contract  schema/ examples/
│   ├── sim/             MuJoCo scene built from hardware/mechanical/cad/
│   ├── tools/           compile_score, gen_map, midi_to_markers, preview_bar, check_vault, bench_audio
│   ├── scoreforge/      ScoreForge, vendored (audio transcription path)
│   └── external/        upstream reference material (not tracked, see .gitignore)
├── firmware/
│   ├── src/fingerlight/ the Pi-side library                notemap colors practice freeplay midi audio screen …
│   ├── config/          generated note -> LED map + settings overlay
│   ├── hw/              bring-up: setup_pi.sh, setup_screen_sleep.sh, smoke, preflight, led/midi/mic tests, SPI driver
│   └── tests/
├── LICENSE              MIT (vendored folders keep their own licences)
└── CONTRIBUTING.md
```

## State

| Part | State |
|---|---|
| **Bar** — 176 LEDs, power, wiring | Built. The guided smoke test passed on the Pi (2026-10-30). [hardware](docs/hardware.md), [build](docs/build.md) |
| **Case** — *Duet bar* v3, three printed parts | Printed by JLC3DP in MJF PA12 nylon; print-ready STL in [hardware/](hardware/README.md) |
| **Firmware** — note map, colour, practice, free play, calibration, MIDI (+ sustain pedal), audio, screen sleep | Runs on the Pi. The fix for LED flicker (300 µs latch) still needs its A/B on the real bar. [firmware](docs/firmware.md), [screen-sleep](docs/screen-sleep.md) |
| **App** — Library, Play, Session, Free play, Settings, per-key Calibrate | Runs on the Pi's 5" touchscreen. The phone import page and screen sleep are tested on a PC only. [app](docs/app.md), [importer](docs/importer.md) |
| **Score compiler** — MusicXML / MIDI / OMR → hands → fingering → light-score, and MIDI out | Complete; the PDF/photo and audio paths are unverified on a Pi. [score](docs/score.md) |
| **Simulation** — piano + bar in MuJoCo, lit by the firmware | 16 of 16 checks. [simulation](docs/simulation.md) |

```
python -m pytest firmware/tests software/score/tests software/app/tests -q   ->  310 passed
python software/tools/check_vault.py                                         ->  0 broken links
python software/sim/verify_scene.py                                          ->  16 checks, 0 failed
python firmware/hw/smoke.py                                                  ->  the build-day gate, on the Pi
```

The tests run on a PC with no Pi, no LED strip, no piano and no MIDI interface.

## Quick start

On a PC (Python 3.10+, nothing to install):

```
python software/app/server.py --preview
# open http://127.0.0.1:8080/preview for the app with a simulated bar,
# and http://127.0.0.1:8080/import to add music
python software/tools/compile_score.py piece.musicxml --midi   # light-score + fingered MIDI
```

On the Pi 5 (Raspberry Pi OS 64-bit):

```
bash firmware/hw/setup_pi.sh --apply              # packages, SPI, groups
bash software/app/deploy/install_app.sh --apply    # service + kiosk
bash firmware/hw/setup_screen_sleep.sh --apply     # optional: backlight off when idle
bash software/app/deploy/install_importer.sh --apply   # optional: audio / link import tools
```

## Three things that will bite you

**Key geometry is not uniform.** A0–B0 share two white-key widths, C8 gets a full one, and
everything between sits on a 13.7333 mm pitch. A note→LED map built on one uniform pitch
drifts. See [hardware](docs/hardware.md).

**The shelf behind the keys is a capacitive touch surface.** Power, volume and six touch
buttons sit directly above the keys; grounded metal millimetres away detunes them.

**Written but unverified**: the BLE MIDI adapter, the
audio benchmark on real hardware, Audiveris and basic-pitch on the Pi, and the panel's
backlight control. Each is labelled UNVERIFIED where it lives.

> **Mains voltage.** The case holds a 5 V / 10 A supply with exposed 110 V screw terminals. The
> lid opens by hand, the design has no protective-earth path, no mains fuse and no fuse on the
> 5 V side. Treat it as a prototype for people who already work with mains wiring; do not leave
> it plugged in unattended, and never open the lid while it is plugged in.

## Quick reference

| | |
|---|---:|
| M1, measured octave span | 164.8 mm |
| Playing width (A0 left edge – C8 right edge) | 1224.23 mm |
| White-key pitch | 23.5429 mm |
| Note pitch at the key-tail line, inside an octave | 13.7333 mm |
| Strip | 176 × WS2812B/SK6812 @ 144 LED/m, rail 10 × 20 × 1240 mm |
| LED pitch | 6.9444 mm (≈2 per key) |
| Worst key-centre error, generated map | 3.45 mm, 0 mismatches (centred tape) |
| Diffuser gap / blur | 7 mm → σ 3.15 mm; below 7 mm the dots show through |
| Controller | Raspberry Pi 5 + 5" DSI touchscreen 800×480 (ER-TFTV050A3-1) |
| LED data pin | SPI0 / GPIO10 — `rpi_ws281x` cannot drive a Pi 5 |
| Inputs | USB-MIDI from the piano (primary); USB mic (backup) |
| First-build parts | ≈ $376 at list price, of which $118 is the sponsored case — [bom.csv](hardware/bom.csv) |

## The docs

Start at [index](docs/index.md). Links are plain relative Markdown, so they work on GitHub and
in Obsidian alike. In Obsidian, add `software/scoreforge` and `software/external` to *Files &
Links → Excluded files*.

[hardware](docs/hardware.md) · [firmware](docs/firmware.md) · [score](docs/score.md) · [app](docs/app.md) · [importer](docs/importer.md) · [screen-sleep](docs/screen-sleep.md) ·
[simulation](docs/simulation.md) · [pi-setup](docs/pi-setup.md) · [build](docs/build.md) · [decisions](docs/decisions.md) · [provenance](docs/provenance.md) ·
[log](docs/log.md)

## License

MIT — see `LICENSE`; how to contribute: [CONTRIBUTING](CONTRIBUTING.md). Vendored and reference folders (`software/scoreforge/`,
`software/external/`) keep their own licences. The case design files are released under
the same MIT terms unless a later decision says otherwise ([decisions](docs/decisions.md)).

Sponsored: the Duet bar case parts were provided by [JLC3DP / JLCPCB](https://jlc3dp.com).
