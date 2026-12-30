# software/

| Folder | What | Runs on |
|---|---|---|
| `app/` | Touchscreen app (stdlib HTTP + SSE), the `/import` service, deploy scripts | Pi (and a PC with `--preview`) |
| `score/` | Score compiler: MusicXML, MIDI, OMR → hands → fingering → light-score; MIDI out | PC and Pi |
| `lightscore/` | The light-score v1 JSON schema and examples — the contract with `firmware/` | — |
| `sim/` | MuJoCo simulation of piano + bar, driven by the firmware | PC |
| `tools/` | `compile_score.py`, `gen_map.py`, `midi_to_markers.py`, `preview_bar.py`, `check_vault.py`, `bench_audio.py` | PC |
| `scoreforge/` | Vendored ScoreForge (audio transcription path) | PC |
| `external/` | Upstream reference clones, not tracked | — |
