# Blood server

[Repository layout](../README.md#repository-layout) · [Setup](../README.md#quick-start) · [Usage](../docs/usage.md) · [Production](../docs/production.md)

Start at [`main.blood`](main.blood). The server reads newline-delimited JSON from stdin. Its `process_line` function dispatches validated requests to the live MIDI bridge, the saved-project editor or the audio tools. All four folders share the `fl_mcp` namespace and one [package manifest](../package.blood).

| If you’re working on… | Start here | Tests |
| --- | --- | --- |
| Tool discovery and input validation | [`mcp/`](mcp/) | [Protocol](mcp/protocol_tests.blood) and [stdio](../tests/smoke.py) |
| Live transport, Channel Rack and mixer | [MIDI bridge](../native/port.c) and [controller](../controller/) | [Packets](../tests/packets.c) and [controller](../tests/test_controller.py) |
| Live control search, preset selection and batch receipts | [Parameters](mcp/parameters.blood) and [controller state](../controller/blood_controls.py) | [Controller](../tests/test_controller.py) |
| FLP inspection and arrangement | [`project/`](project/) | [Arrangement](../tests/test_arrangement.py) |
| Changes to notes, sounds, routing and automation | [`edits/`](edits/) | [Edits](../tests/test_edits.py) |
| Rendering, stems and measurements | [`audio/`](audio/) | [Audio](../tests/test_audio.py) and [meters](../tests/test_meter.py) |

## MCP requests

[`protocol.blood`](mcp/protocol.blood) implements [MCP discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover), legacy initialization, ping, tool listing and calls. [`tools.blood`](mcp/tools.blood) defines the tool inventory, argument validation and rhythm generation. Follow the tool name to the relevant argument definitions in [song tools](mcp/song_tools.blood), [edit tools](mcp/edit_tools.blood) or [audio tools](mcp/audio_tools.blood).

## Live control

The native [CoreMIDI bridge](../native/port.c) creates a virtual port pair and reassembles SysEx replies. A per-user Mach message port lets multiple clients share the endpoints. Readiness probes can repeat. The server sends each edit once, with a 2.5-second expiry.

Inside FL Studio, [`device_BloodFL.py`](../controller/device_BloodFL.py) receives the packets, [`blood_fl_actions.py`](../controller/blood_fl_actions.py) calls the [FL Studio MIDI scripting API](https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/midi_scripting.htm), [`blood_mix.py`](../controller/blood_mix.py) handles routing and snapshot recall, and [`blood_controls.py`](../controller/blood_controls.py) tracks plugin instances and readbacks. Keep the compact MIDI row columns in sync with [`parameters.blood`](mcp/parameters.blood). Keep these unauthenticated ports on a trusted Mac and off external MIDI networks.

## Saved projects

- [`project.blood`](project/project.blood) parses [FLP events](https://fileformats.org/audio/music-project/flp/fl26/events/). [`inspect.blood`](project/inspect.blood) dispatches project calls and summarizes the selected Playlist.
- [`score.blood`](project/score.blood) validates [notes](https://fileformats.org/audio/music-project/flp/fl26/notes/) and placements. [`arrange.blood`](project/arrange.blood) writes [Playlist items](https://fileformats.org/audio/music-project/flp/fl26/playlist-items/) and verifies the new arrangement.
- [`blank.blood`](project/blank.blood) generates an empty project. [`confirmation.blood`](project/confirmation.blood) observes file revisions and session changes after FL saves or opens a project.
- [`versions.blood`](project/versions.blood) handles checkpoints and guarded open requests. [`native/project.c`](../native/project.c) reads files, fingerprints revisions and creates new files without overwriting existing ones.

## Saved edits

[`editor.blood`](edits/editor.blood) applies each operation in memory and reparses the result. Preview, audition and write all use this path.

- [Static controls](edits/controls.blood) validate plugin identity before calling [the native state adapters](../native/patch.c). [Pitch conversion](edits/pitch.blood) handles calibrated pitch links. [Sound design tests](../tests/test_sound_design.py) use generated data.
- [Dependencies](edits/dependencies.blood) checks for native references before removal. [Reindexing](edits/reindex.blood) compacts rack IDs at the end of the batch.
- [Library lookup](edits/library.blood) uses the [native catalog](../native/library.c). [Instrument edits](edits/instruments.blood) clone channels and load sounds and effects.
- [Note edits](edits/note_edit.blood) change Piano Roll data. [Playlist edits](edits/playlist_edit.blood) change clip placement.
- [Mixer edits](edits/saved_mix.blood), [automation](edits/automation.blood) and [ducking](edits/duck.blood) change routing or envelopes. FL Studio 26’s [mixer events](https://fileformats.org/audio/music-project/flp/fl26/event-reference/mixer/) and [automation data](https://fileformats.org/audio/music-project/flp/fl26/event-reference/channels/) are version dependent.

## Rendering and analysis

[`audition.blood`](audio/audition.blood) prepares temporary copies, checks source revisions and reports warnings. [`stems.blood`](audio/stems.blood) isolates sources before the [renderer](../native/renderer.c) launches a separate FL Studio process.

[WAV handling](../native/wave.c) provides sample I/O. [Audio conversion](../native/audio.c) uses Apple AudioToolbox for inline previews. [`meter.blood`](audio/meter.blood) calls [`native/metering.c`](../native/metering.c) for loudness, intersample peaks, spectral analysis, overlap and level matching.

Run [`./check.sh`](../check.sh) from the repository root to test the full package. The [live smoke test](../tests/smoke.py) is optional and read-only.
