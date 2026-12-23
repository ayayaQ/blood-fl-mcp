# Arranging, listening and live control

[Setup](README.md#quick-start) · [Arrangement scores](#make-a-song) · [Rendering](#verify-a-song-by-ear) · [Live controls](#live-controls-and-rhythm-preview) · [Troubleshooting](#connection-troubleshooting) · [Implementation](#implementation)

Use absolute paths for all saved files. Live commands target the current FL Studio session. Save any changes you want the file tools to see. For advanced mixing, Piano Roll editing, automation and recovery, see the [production guide](PRODUCTION.md).

## Make a song

| Tool | How to use it |
| --- | --- |
| `fl_project` | Pass an absolute `source` path. Inspect file channel IDs, patterns, track names, markers and clips in the selected arrangement. Add `pattern` for its notes. Zero-based `start` and `limit` apply to both clips and notes. The default page holds 64 entries, up to 256. |
| `fl_preview_arrangement` | Supply `source` and either an inline score or `score_file`. Returns the expanded clip layout, duration, section markers and a `preview_id`. Writes nothing. Use `start` and `limit` to page through clips. The default is 128, up to 256. |
| `fl_write_arrangement` | Resubmit the source and score with the returned `preview_id` and an unused absolute `destination` ending in `.flp`. Omit paging options. The server verifies the result, writes a separate FLP and reads it back. |
| `fl_timeline` | After opening the new FLP in FL Studio, check live mode, PPQ, duration, marker names and Playlist tracks. Track `start` defaults to 1 and `limit` to 8, up to 16. |

The new FLP opens in Song mode with a new arrangement selected. Earlier arrangements, patterns, channels, plugin state and mixer settings carry over. An optional `tempo_bpm` changes the starting tempo for the whole copy. The original file stays unchanged. If the source bytes or rendered result change, preview again. The writer refuses existing files and links at the destination.

### Example using a loop

Suppose `fl_project` reports a one-bar Pattern 1 with piano on file channel 5, 808 on 4 and drums on 0–3. These `fl_preview_arrangement` arguments give the piano four bars alone before the bass and drums enter. Substitute the absolute source path and the IDs from your project.

```json
{
  "source": "/absolute/path/Loop.flp",
  "name": "Eight bars",
  "patterns": [
    {"pattern": 2, "name": "Piano", "from_pattern": 1, "channels": [5]},
    {"pattern": 3, "name": "Bass", "from_pattern": 1, "channels": [4]},
    {"pattern": 4, "name": "Drums", "from_pattern": 1, "channels": [0, 1, 2, 3]}
  ],
  "tracks": [
    {"track": 1, "name": "Piano", "color": "#50BCAA"},
    {"track": 2, "name": "808", "color": "#A779C6"},
    {"track": 3, "name": "Drums", "color": "#D47B5C"}
  ],
  "sections": [{"bar": 1, "name": "Intro"}, {"bar": 5, "name": "Hook"}],
  "clips": [
    {"pattern": 2, "track": 1, "bar": 1, "bars": 1, "repeat": 8},
    {"pattern": 3, "track": 2, "bar": 5, "bars": 1, "repeat": 4},
    {"pattern": 4, "track": 3, "bar": 5, "bars": 1, "repeat": 4}
  ]
}
```

### Score format

- Every score needs a `name` and `clips`. Patterns, Playlist tracks and bars start at 1. Get file channel IDs from `fl_project` because they can differ from live rack positions. Mixer routing stays with the instruments.
- A clip needs `pattern`, `track`, `bar` and `bars`. Use `bars` for one playback window from the start of the pattern. Use `repeat` for consecutive copies, e.g. `bars: 1, repeat: 8` plays a one-bar pattern eight times. Place simultaneous clips on different tracks. Scores can reuse nonempty saved patterns directly.
- Give every new pattern an unused ID, a name, optionally a `#RRGGBB` color, and at least one clip. Supply either `from_pattern` or `notes`.
- `from_pattern` copies native note records from a saved pattern. Optional `channels` keeps only the specified instruments. Each listed channel must contain notes. Optional `transpose` shifts pitches by −24 to +24 semitones. Automation events stay in the source pattern.
- Each new note is `[file_channel, step, MIDI_pitch, velocity, length]`. Time starts at 0 in sixteenth notes. There are 16 steps per bar. Pitch is 0–127 and velocity is 1–127. A zero length creates a step hit on the grid. A positive length creates a Piano Roll note. Fractional steps and lengths round to the nearest project tick. Use matching start times with distinct pitches for chords.
- For example, `{"pattern":5,"name":"Fm","notes":[[5,0,65,84,6],[5,0,68,74,6],[5,0,72,77,6],[5,8.5,75,68,1.5]]}` plays an F minor chord and a syncopated E♭.
- Optional `tracks` label and color Playlist rows. Optional `sections` place markers at strictly increasing bar numbers within the song. Optional `tempo_bpm` accepts 20–300.

### Reusable scores

For a larger song, store only the score fields in a UTF-8 `.score.json` file. Pass `source` and `score_file` as absolute paths to `fl_preview_arrangement`. For `fl_write_arrangement`, pass those two paths plus `preview_id` and `destination`. Keep paths, paging and the preview ID outside the score. A score file cannot load other files or issue commands.

The [D minor example](examples/README.md) builds 64 bars from six playable channels at 112 BPM. The score adds 11 patterns, 140 clips on six tracks and eight section markers. The example also includes two optional mixer and automation edits.

### Compatibility and limits

- Use trusted, saved FL Studio 26 project files with modern Playlist records. Tested on build 26.2.3.5744. Scores use whole bars in 4/4. The [existing Playlist editor](PRODUCTION.md#playlist-and-piano-roll) also accepts fractional bars. Duration is estimated from the initial tempo. Tempo automation, changing meter and reverb tails can affect playback time.
- A project must be a regular `.flp` up to 64 MiB. A score file can be up to 1 MiB. Inline MCP messages have a 256 KiB limit. Each score can add up to 128 patterns with up to 4,096 notes each, 500 track labels, 256 markers, 2,048 clip instructions and 8,192 expanded clips across at most 4,096 bars.
- The arrangement writer places pattern clips using existing instruments. To add sounds, effects or automation and change existing clips, use `fl_preview_edit`, `fl_audition_edit` and `fl_write_edit`. Imported samples become Sampler channels. Keep external assets available and save versions beside the source when paths are relative.

## Verify a song by ear

| Tool | Input and result |
| --- | --- |
| `fl_render_audio` | Pass a saved, trusted FL Studio 26 `source`. FL Studio renders a temporary copy of the selected Playlist with its instruments and effects. Supply `pattern` and `pattern_bars` to isolate a saved pattern instead. Optional `repeat` repeats that clip. |
| `fl_listen` | Pass `wav` to hear a section of an existing WAV. Without a length this reads up to eight seconds, starting at the requested point. Use `destination` to keep a sample-exact cut. No FL Studio process is needed. |
| `fl_analyze_audio` | Pass `wav` to inspect the full file or a chosen span. Optional `window_bars` or `window_seconds` divides it into up to 256 measurements. The default uses roughly 32 windows of at least one second. This returns measurements only. |

All three accept a range. Choose `start_bar` and `bars` for a constant 4/4 grid, or `start_seconds` and `seconds` for elapsed time. Bar 1 starts at second 0. For WAV inputs include `tempo_bpm` when working in bars. Time-based selections have a minimum length of 0.01 seconds. Keep both ends inside the source. For changing tempo or meter, use a manual WAV export and select by seconds.

### One quick audition

To hear the first four bars of the hook, use `fl_render_audio` with an absolute path to the saved project. Omit `destination` for an inline-only preview.

```json
{
  "source": "/absolute/path/Demo.flp",
  "start_bar": 9,
  "bars": 4,
  "destination": "/absolute/path/Hook take 1.wav"
}
```

To check a one-bar beat before arranging, set `pattern` to 1, `pattern_bars` to 1 and `repeat` to 4. The tool creates a temporary four-bar Playlist. The source project and its selected arrangement are unchanged.

### A repeatable whole-song check

1. Inspect the exact saved file with `fl_project`. Read the selected arrangement, clips, patterns and `source_sha256`. Unsaved live edits are excluded. To compare a live project with the file, use `fl_timeline` and `fl_status`.
2. Call `fl_render_audio` once with `source`, `expected_sha256` copied from the inspection, and a fresh absolute WAV `destination`. Omit the range for the complete song including any tail FL rendered. Use `include_audio: false` to skip the inline preview when a destination is supplied. A changed project fails the revision check. Each export needs an unused file name.
3. Check `warnings` and run `fl_analyze_audio` on that same WAV. For the D minor example, use `{"wav":"/absolute/path/Review.wav","tempo_bpm":112,"bars":64,"window_bars":1}` to check each musical bar separately from the effect tail.
4. Use `fl_listen` on the rendered WAV to hear the opening, loudest hook, a transition and the ending. For example, `{"wav":"/absolute/path/Review.wav","tempo_bpm":112,"start_bar":47,"bars":4}` crosses the final drop. Reusing one render makes comparisons consistent even when a synth varies between takes.
5. Report what was heard separately from measured levels. If the mix needs changes, adjust a copy and compare the same passages on the next export. A clean meter reading alone cannot establish that the notes sound right or every plugin loaded.

### What the agent receives

Each listening result contains a text report, matching `structuredContent`, and a standard [MCP audio block](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) with `mimeType: audio/wav`. Audio-capable clients can pass the audio block directly to their model. A Codex code-mode client can forward the block with `audio(block)`. Avoid printing base64 text. Clients without audio support can still inspect the report and save a WAV.

The inline preview is up to **eight seconds** of 24 kHz, 16-bit audio with the original channel count. Check `audio.preview_truncated` when the selection is longer. Listen to subsequent windows or save the complete range. `destination` on either audio tool writes the full requested PCM or float samples at the source rate and precision. It omits cue and loop metadata. The saved audio and the measurements use the original rendered samples before preview conversion.

The `audio` object reports exact frame offsets, duration, sample rate, format, sample peak and RMS in dBFS. It includes full-scale and over-range sample counts, leading and trailing quiet time below −60 dBFS, DC offset and, for stereo, left, right and mono RMS plus stereo correlation. A level of `null` means zero amplitude, and correlation is undefined if either side is silent. For integrated LUFS, estimated true peak, spectral energy, low-end overlap and level-matched A/B audio, see [Stems and measurements](PRODUCTION.md#stems-and-measurements).

### Render behavior and limits

- The server calls the local [FL Studio command-line renderer](https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/fformats_save_export.htm) in `/Applications/FL Studio 2026.app`. Use only trusted projects because FL Studio loads their plugins. The tool does not record the microphone, capture other apps, change system volume, or operate transport in the live session.
- FL renders a separate copy before the tool extracts the range. A silent lead-in allows instruments time to load. The default is 32 bars through 80 BPM, 64 through 180 BPM, and 96 above that. Override `warmup_bars` from 0 to 128. The lead-in is excluded from all output times. If available, `signal_at_opening` checks for signal around the first scheduled note in an untrimmed pattern clip. A false value raises a warning. A true value cannot verify every instrument individually.
- The copy uses a private temporary folder and the source folder as working directory. Relative sample paths, plugin dialogs, export preferences and time-synced effects can change a render. If a part is missing or differs from playback, check assets, try longer pre-roll, or use `fl_listen` on a WAV exported directly from the open session.
- One render runs per user at a time. It times out after 45 seconds, rejects incomplete files and closes only its own renderer. The saved project can be up to 30 minutes long. Supported WAVs are regular mono or stereo RIFF files up to 1 GiB at 8–192 kHz, signed 16/24/32-bit PCM or 32-bit float. File paths must be absolute. Existing destinations and final-component symlinks are refused.

## Live controls and rhythm preview

Patterns start at **1**. Live channels, mixer tracks, effect slots, parameters and steps start at **0**. Channel IDs are global across Channel Rack groups. Mixer track 0 is Master. FL's visible Slot 1 has API slot 0. Live pages default to 8 results and accept a `limit` up to 16.

| Tool | What it does |
| --- | --- |
| `fl_status` | Read tempo, mode, position, recording status, current pattern, selected mixer track and project counts. |
| `fl_transport` | Use `action` of `play`, `stop`, `song` or `pattern`. |
| `fl_set_tempo` | Set `bpm` from 20 to 300. FL uses thousandths internally. |
| `fl_patterns` | List pattern slots from `start`, default 1. An empty project may report zero used patterns while Pattern 1 is selected. |
| `fl_select_pattern` | Switch to `pattern`, including an unused slot. |
| `fl_rename_pattern` | Rename the active `pattern` with `name`. |
| `fl_channels` | Read `start` and `limit` channels with their levels, routing and active pattern rows. `offset` and `length` choose a step window. |
| `fl_rhythm` | Generate a rhythm with `hits` over `length` steps, optionally rotated right by `rotate`. This is a text preview. |
| `fl_steps` | Read one `channel` on the current `pattern`, including pitch and velocity for each hit. |
| `fl_set_steps` | Edit a row after checking `pattern` and the exact `expected` segment. See the example below. |
| `fl_set_step` | Change `pitch` (0–127) or `velocity` (1–127) on an existing hit specified by `channel`, `pattern` and `step`. |
| `fl_set_channel` | Change `name`, `volume`, `pan`, `muted` or mixer destination `track` for a `channel`. |
| `fl_mixer` | Read mixer faders, pan, mute, stereo separation and instantaneous stereo peaks. A peak of 1 represents 0 dBFS. |
| `fl_set_mixer` | Change `name`, `volume`, `pan`, `separation` or `muted`. Use `volume_db` or `solo` separately. See [routing and snapshots](PRODUCTION.md#mix-and-route). |
| `fl_effects` | List loaded effects on `track` with their slot, name, enabled state and mix. |
| `fl_set_effect` | Supply `track`, `slot` and the exact `plugin` name to change `enabled` or `mix`. |
| `fl_parameters` | Read parameter IDs, normalized values and display strings. For instruments use `index` = channel and `slot` = -1. For effects use `index` = track and the actual `slot`. |
| `fl_set_parameter` | Use the same location plus `plugin`, `parameter_id` and normalized `value`. Inspect the returned value since a plugin can quantize it. |

Volume, wet mix and plugin values use 0–1. Fader position 1 means maximum level. Unity gain is typically lower. Pan runs from -1 (left) to 1 (right). Stereo separation runs from -1 to 1 with 0 neutral. Meter values show instantaneous peaks.

### Example step edit

Read `fl_channels` first. Suppose it shows an empty 16-step row on channel 0 of Pattern 1. These `fl_set_steps` arguments place a kick every four steps.

```json
{
  "pattern": 1,
  "channel": 0,
  "offset": 0,
  "expected": "................",
  "steps": "x...x...x...x..."
}
```

Use `x` to turn a step on, `.` to clear it and `-` to leave it alone. Both strings cover the same 1–64 steps within positions 0–255. If the pattern or row changed, read it again. Live rows contain step-sequencer data only. Use the saved-project tools for Piano Roll notes and Playlist clips. The controller requests an FL undo point for step edits. Keep a separate save for other changes.

## Connection troubleshooting

- If a chat was already open during registration, start a fresh one. If needed, reopen Codex.
- Keep a client connected during setup. Running `"$HOME/.local/bin/blood-fl-mcp"` with no arguments in a terminal also keeps the virtual ports present until you end it with Control-C. Blank output is normal while it waits for MCP input.
- In FL Studio, enable **Options → Enable MIDI remote control** and **Enable MIDI output**. The second option is global. Keep master sync off for this connection.
- In **Options → MIDI settings**, use **Refresh device list**. Enable the **Blood FL MCP** input, select **Blood FL MCP** as the controller type, and match its port number on the **Blood FL MCP** output. Choose a port number that no other device uses.
- Under **View → Script output**, look for the Blood FL MCP tab and `Paired MIDI output: True`. After updating the three controller files, reload the script or reconnect the ports. Close modal dialogs and wait for project loading to finish.
- In another terminal, run `"$HOME/.local/bin/blood-fl-mcp" --status`. If the tools are available but an effect is missing, check the track and zero-based slot with `fl_effects`. Instrument and effect parameters vary by plugin.

## Implementation

- `editor.blood` applies ordered changes in memory and reparses each result. `instruments.blood`, `note_edit.blood`, `playlist_edit.blood`, `saved_mix.blood`, `automation.blood` and `duck.blood` implement the edit operations. FL Studio 26's [automation data](https://fileformats.org/audio/music-project/flp/fl26/event-reference/channels/) and [mixer events](https://fileformats.org/audio/music-project/flp/fl26/event-reference/mixer/) are version dependent. `native/library.c` searches known sound libraries. `versions.blood` handles verified version copies and guarded open requests.
- `controller/blood_mix.py` handles live routing and snapshot recall. `stems.blood` isolates sources for temporary renders. `meter.blood` calls `native/metering.c` for K-weighted levels, intersample peaks, Accelerate FFT analysis, overlap and matched listening.
- `audio_tools.blood` defines the audio requests and encodes the listening attachment. `audition.blood` prepares the copy, schedules pattern auditions, checks the source revision and reports audio warnings. `native/renderer.c` manages a separate FL process. `native/wave.c` handles bounded sample I/O and exclusive output creation. `native/audio.c` calculates levels and uses Apple AudioToolbox for the inline preview.
- `project.blood` and `inspect.blood` read the [FLP events](https://fileformats.org/audio/music-project/flp/fl26/events/) and selected Playlist. `score.blood` validates [notes](https://fileformats.org/audio/music-project/flp/fl26/notes/) and placements. `arrange.blood` writes [Playlist items](https://fileformats.org/audio/music-project/flp/fl26/playlist-items/) and re-parses the result. `native/project.c` handles bounded file access, the source and result fingerprint and exclusive publication. This file support is independent of Image-Line and may need updates when FL Studio changes its format.
- `main.blood` serves bounded newline-delimited messages, encodes MIDI-safe JSON and checks readiness. `protocol.blood` implements [MCP discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover), legacy initialization, ping, tool discovery and calls. `tools.blood` defines input schemas, validation and rhythm generation.
- `native/port.c` creates a virtual CoreMIDI pair and reassembles framed SysEx replies. Multiple clients on the same Mac share the ports using a per-user Mach message port. The endpoints live only while a server owns them. Readiness probes can repeat. Edits are transmitted once and expire after 2.5 seconds.
- `controller/device_BloodFL.py` handles SysEx inside FL Studio. `controller/blood_fl_actions.py` restricts commands to explicit [FL Studio MIDI scripting API](https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/midi_scripting.htm) calls. No loopback driver, network listener, web service or background login item is required.
- Treat the Mac's local MIDI environment and connected MCP clients as trusted. MIDI packets are unauthenticated. Do not route these ports to external devices or MIDI networks. Tool responses include project and plugin names, which the connected MCP client can pass to its model.
