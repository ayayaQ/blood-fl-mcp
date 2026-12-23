#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p bin
blood test
blood check
blood lint
blood build -o bin/blood-fl-mcp
clang -Wall -Wextra -Werror -fsyntax-only native/project.c native/patch.c native/audio.c native/wave.c native/renderer.c native/library.c native/metering.c
clang -Wall -Wextra -Werror tests/packets.c -framework CoreMIDI -framework CoreFoundation -o bin/test-packets
bin/test-packets
python3 -B tests/test_installer.py
python3 -B tests/test_controller.py
python3 -B tests/test_arrangement.py
python3 -B tests/test_edits.py
python3 -B tests/test_sound_design.py
python3 -B tests/test_audio.py
python3 -B tests/test_meter.py
python3 -B tests/smoke.py
