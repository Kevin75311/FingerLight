# Contributing to Finger Light

Thanks for looking. Small, focused changes are easiest to review.

## Before you open a pull request

```
python -m pytest firmware/tests software/score/tests software/app/tests -q
python software/tools/check_vault.py          # if you touched docs/
```

Both must pass on a plain PC — no Pi, strip or piano needed. New behaviour comes with a
test next to the code it changes (`firmware/tests`, `software/score/tests`,
`software/app/tests`).

## Ground rules

- **Stdlib first on the Pi.** The app, firmware and import service run on the system
  Python with no pip installs; heavy tools (OMR, transcription) are called as separate
  processes and may be missing.
- **Mark claims.** In code and docs, say VERIFIED only when a check that could have failed
  was run; otherwise UNVERIFIED or ASSUMED. Hardware paths not yet run on a Pi stay
  UNVERIFIED until someone runs them and says so in `docs/log.md`.
- **Generated files are generated.** `firmware/config/led_map.*` comes from
  `software/tools/gen_map.py`; change the input and re-run.
- **docs/log.md is append-only.**
- Hardware changes: include the editable CAD and the exported STL
  together, and note print material and tolerances.

## Where things live

See the layout in `README.md`. In short: `hardware/` (mechanical, electrical), `firmware/`
(runs on the Pi, touches hardware), `software/` (app, import service, score compiler,
simulation, tools), `docs/` (the note vault).
