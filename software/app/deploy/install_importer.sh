#!/usr/bin/env bash
# Tools for the import service (http://<pi>.local:8080/import).
#
#   bash software/app/deploy/install_importer.sh            # show what it would do
#   bash software/app/deploy/install_importer.sh --apply    # do it
#
# MusicXML / .mxl / MIDI import needs nothing extra (stdlib).  The rest is optional and
# each piece only enables one input type:
#   ffmpeg       decodes MP3/M4A/FLAC/OGG for transcription           (apt, small)
#   basic-pitch  audio -> MIDI transcription model (Spotify, Apache-2.0)  (pip, ~300 MB with its runtime)
#   yt-dlp       turns a video/streaming page link into audio          (pip)
#   Audiveris    PDF / photo of sheet music -> MusicXML (OMR, AGPL, Java) -- manual, see docs/importer.md
#
# UNVERIFIED on a Pi 5: basic-pitch's install and speed on aarch64, and Audiveris on
# aarch64 Java.  Both are run as separate processes, so a failure only fails that job.

set -euo pipefail
APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1
say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
do_()  { if [[ $APPLY == 1 ]]; then echo "+ $*"; eval "$@"; else echo "  would run: $*"; fi; }

say "1. ffmpeg"
command -v ffmpeg >/dev/null && echo "  ffmpeg present" || do_ "sudo apt-get install -y ffmpeg"

say "2. basic-pitch and yt-dlp, in their own venv (keeps the system Python clean, PEP 668)"
VENV="$HOME/.fingerlight/venv-import"
[[ -x $VENV/bin/python ]] || do_ "python3 -m venv '$VENV'"
do_ "'$VENV/bin/pip' install --upgrade pip"
do_ "'$VENV/bin/pip' install basic-pitch yt-dlp"
do_ "mkdir -p '$HOME/.local/bin'"
for exe in basic-pitch yt-dlp; do
  do_ "ln -sf '$VENV/bin/$exe' '$HOME/.local/bin/$exe'"
done
echo "  the service finds them on PATH via ~/.local/bin (see fingerlight.service)"

say "3. Audiveris (PDF / photo import) -- not automated"
if command -v audiveris >/dev/null || [[ -n "${FINGERLIGHT_AUDIVERIS:-}" ]]; then
  echo "  Audiveris found"
else
  cat <<TXT
  Not installed.  Either install Audiveris on the Pi (docs/importer.md, "Sheet music
  on the Pi"), or keep PDF conversion on a PC: software/tools/compile_score.py scan.pdf,
  then upload the .lightscore.json / MusicXML from the phone page.
TXT
fi

say "Next"
echo "  sudo systemctl restart fingerlight, then open http://$(hostname).local:8080/import on a phone"
