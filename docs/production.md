# Producing a song with Blood FL MCP

See the [setup instructions](../README.md#quick-start), [arrangement and rendering guide](usage.md) and [sound design guide](sound-design.md). The following workflows use saved FL Studio 26 projects and the live FL Studio controller on macOS.

## Preview, listen and publish

To start fresh, `fl_new_project` creates an empty FLP at an unused `destination`. To simplify an existing project, check `fl_dependencies` before removing any channels or arrangements. [Creating and cleaning projects](sound-design.md#start-or-clean-a-project) covers both workflows.

1. Call `fl_project` and `fl_saved_mixer` with the absolute path of a trusted saved project in `source`. Check file channel IDs, pattern numbers, mixer inserts, occupied effects and the selected Playlist. FL can assign different IDs to the live and saved Channel Rack.
2. Read `fl_edit_guide` for examples of every operation. Call `fl_preview_edit` with `source` plus `operations`. It returns the resulting project summary, changes in order and a `preview_id` without publishing an FLP.
3. Call `fl_audition_edit` with the same source and operations. Use a section, an isolated stem or a pattern loop. FL Studio renders a temporary copy. Listen to the inline WAV, check warnings, and keep the returned `preview_id`. A file chosen as `destination` here is a new **WAV**.
4. Call `fl_write_edit` with `source`, the same operations, the `preview_id` and a fresh **FLP** `destination`. It rechecks the proposal, publishes the new file without replacement and verifies the saved digest. Inspect the result with `fl_project`, `fl_saved_mixer` and `fl_automation`.
5. To load it into FL Studio, follow [Save and recover](#save-and-recover). When testing variants, start each from the same saved source.

For reusable changes, put the array alone in a UTF-8 file ending in `.edits.json` and supply its absolute path in `edits_file` instead of `operations`. Each program supports 1–64 operations, sequentially applied. Large projects may need smaller batches. The file limit is 1 MiB and a single inline MCP message is limited to 256 KiB. All output paths must be unused. New sample files are referenced by path and included in preview change detection. Keep dependencies in place. The digest of an FLP alone does not cover external samples or future plugin changes.

The [worked example](../examples/README.md) includes a [drum bus and level adjustments](../examples/demo-mix.edits.json) and [kick-triggered ducking](../examples/demo-duck.edits.json). Confirm the IDs and routing on your own project before using either file.

## Mix and route

### Live mixer

| Tool | How to use it |
| --- | --- |
| `fl_status` | Read `session_id`, `changed`, transport and recording status first. |
| `fl_mixer` and `fl_set_mixer` | Read and set live faders, pan, mute, separation and names. Set `volume_db` alone from −60 to +5 dB while stopped. The controller fits and verifies the value against FL's fader readback. Set `solo` alone on non-Master inserts. |
| `fl_routes` | Inspect incoming and outgoing connections for one `track`. Active zero-level sends carry sidechain signals. |
| `fl_set_route` | Use `track`, `target` and `mode` while stopped. A `send` keeps dry routes. A `bus` removes the source's direct Master send and keeps other sends. A `sidechain` sends a detector signal at zero audible level. `off` removes one connection. Optional `level` applies to bus and send. |
| `fl_mix_snapshot` | Give the snapshot a unique `name`. Optional `include_parameters` also captures exposed effect parameters. Clear solos first. |
| `fl_mix_snapshots` | List snapshots and their current controller session. |
| `fl_compare_mix` | Compare `name` with the current state or a second snapshot in `other`. Read the returned field labels. Page with `start` and `limit`. |
| `fl_recall_mix` | Supply `name` and `expected_session` from the current session. Stop, disarm recording and clear solos. The controller verifies the result and attempts rollback after an error. |

Track 0 is Master. Volume and send level use normalized FL values, with 0.8 at unity on the tested build. Pan and separation run from −1 to 1. Effect slot numbers start at zero. Routing checks reject feedback and disconnection of a source's last audible path. Check for already muted destinations or additional parallel sends separately.

A snapshot holds channel levels, pans, mutes and mixer assignments, insert names, levels, pan, width, mutes, sends, effect switches and mix controls. It can include up to 2,048 normalized effect parameter values. A session holds up to 32 snapshots with up to 128 inserts and 512 channels. A project load or controller restart can clear them. For durable recovery, save a project version. Snapshot recall requires matching channels and effect slots. Active automation can move a recalled fader again on playback.

### Audition a proposed mixer change

The following `operations` group drum inserts, route a key from the kick on insert 1 to the bass on 5, and send the clap and snare to a shared room. Verify the inserts and slots in `fl_saved_mixer` first.

```json
[
  {"op":"route","sources":[1,2,3,4],"insert":7,"mode":"bus"},
  {"op":"mix","insert":7,"name":"Drums","volume":0.8},
  {"op":"sidechain","trigger":1,"insert":5,"slot":0,"threshold":0.32,"ratio":0.7,"attack":0,"release":0.55},
  {"op":"load_effect","insert":8,"slot":0,"path":"/Applications/FL Studio 2026.app/Contents/Resources/FL/Data/Patches/Plugin database/Effects/Delay reverb/Fruity Reeverb 2.fst","wet_only":true},
  {"op":"mix","insert":8,"name":"Shared room","slot":0,"enabled":true,"mix":1,"volume":0.78},
  {"op":"route","sources":[2,4],"insert":8,"mode":"send","level":0.44}
]
```

- `route` accepts up to 64 mixer sources and uses the same modes as `fl_set_route`. `mix` can also set `pan` and `separation`. Keep the slot mix at 1 for a wet-only return. `wet_only` clears the dry signal in supported Fruity Reeverb 2 presets.
- `sidechain` creates the route and loads the stock Fruity Limiter in an empty slot. Its detector selects the trigger as the sole incoming mixer source. The target must have no other mixer inputs. Use a compatible stock preset with a v6 or v7 state. The defaults above read back as −16.8 dB, 2.5 to 1, 0 ms and about 118 ms. These arguments are normalized. Inspect `fl_parameters` after opening.
- Live `fl_set_route` in sidechain mode creates just the connection. A receiving processor must use that input. The `duck` edit described below offers an editable, note-driven envelope.

## Sounds and notes

Use `fl_library` to search `instrument`, `effect`, `sample`, `installed`, `pack` or `all`. The optional `query` matches text in the path. Use `next_start` as the next page's `start`. The search reads FL Studio 2026 factory packs and plugin presets, the default user FL Studio Presets and Audio folders, and system and user Audio Plug-Ins directories. Searching does not instantiate plugins. FLEX packs and raw AU or VST bundles are browse-only. Use a trusted FL Studio single-plugin `.fst` in a `Generators` or `Effects` directory to load saved plugin state. Some wrappers, multi-plugin presets and older state formats are incompatible. Confirm the loaded sound by ear.

For the live project, `fl_presets` lists exposed presets for a plugin at `index` and `slot`. Use a global channel ID and `slot: -1` for an instrument. `fl_select_preset` previews a change by ID. To move one step, `fl_change_preset` requires a matching `plugin` name and `direction` of `next` or `previous`. It changes the open plugin and can replace unsaved settings. The MCP sends the edit once and polls for a name change. Some plugins leave names blank. Check `name_change_confirmed` and reread `fl_parameters` before trying anything else.

In a saved project, `clone`, `load_instrument` and `load_sample` create new channels above the largest file channel ID. A new instrument or sample needs a `name` and a `path`. An optional `insert` routes it to the mixer. Samples can use WAV, AIFF or FLAC up to 1 GiB. The Sampler references the audio file on disk. The project must already contain a supported Sampler or instrument channel for the native layout. Add material to the new channel using `notes` or `remap`. Audition with `scope` set to `channel` and `ids` containing the new file channel ID.

In the [demo score](../examples/demo.score.json), patterns 9 and 10 play chords on channel 5. On a six-channel template with IDs 0–5 and mixer insert 9 free, these operations put the chords on a second instrument and introduce subtle timing and velocity variation. Run them before adding automation so the new channel gets ID 6.

```json
[
  {"op":"clone","channel":5,"name":"Piano chords","insert":9},
  {"op":"remap","channel":5,"to_channel":6,"patterns":[9,10]},
  {"op":"humanize","patterns":[9,10],"channel":6,"timing_ticks":1,"velocity":4,"seed":21}
]
```

### Playlist and Piano Roll

- `clip` changes the active Playlist in the new version. Its zero-based `clip` index is the page's `start` plus the index in `clips`. Specify `mode` of `move`, `copy`, `update` or `delete`. Change `bar`, `track` or `muted`. Pattern clips also allow `pattern` and `bars` changes. `add_clip` places another pattern. Bars and track numbers begin at 1. Fractional bars round to the nearest tick. New placements must have free space. Clip indices can shift after each edit.
- `notes` changes an existing pattern wherever it plays. Modes are `append`, `replace` and `delete`. On replace or delete, select existing note starts by optional file `channel`, `pitch`, inclusive `start_step` and exclusive `end_step`. With no selection the entire pattern is affected. Omit `notes` on delete. For a new pattern use [the arrangement writer](usage.md#make-a-song).
- Each note is `[channel, step, pitch, velocity, length, slide, fine_cents, pan]`. The first five values are required. Steps count 16ths from 0, and lengths are in 16ths. Use 0 length only on the step grid. A slide flag of 1 needs a positive length, a compatible FL instrument and an overlapping sounding note. Fine pitch uses 10-cent increments from −1200 to +1200. Pan runs from 0 to 128 with 64 centered. Read `notes` and `note_details` together in `fl_project`.
- `humanize` accepts `patterns` with optional `channel`, `seed`, timing jitter in `timing_ticks`, velocity jitter in `velocity`, `transpose` in semitones, and `swing` from 0 to 1. Swing delays odd 16ths by up to half a step. An off-grid step becomes a short Piano Roll note. `remap` moves notes to another channel, with optional `copy: true` or `transpose`.

Try the following replacement in a scratch pattern to hear an 808 glide. The slide begins two 16ths after the bass note.

```json
[{"op":"notes","pattern":1,"mode":"replace","channel":4,"notes":[[4,0,53,96,4],[4,2,60,96,1,1]]}]
```

## Automation

`automation` creates a linked FL Studio automation channel and an editable Playlist clip. Place it using `bar` and `track`. The point list uses `[quarter-note beats from the start, normalized value]`. The first beat must be zero. The last beat defines clip length. Use 2–4,096 increasing points. For a delayed throw or a pitch bend, return the level to its neutral value at the final point.

| Target | Address |
| --- | --- |
| `mixer_volume`, `mixer_pan`, `stereo_separation` | `insert` |
| `effect_mix` | `insert`, `slot` |
| `effect_parameter` | `insert`, `slot` and `parameter` |
| `channel_volume`, `channel_pan`, `pitch`, `cutoff`, `resonance` | file `channel` |
| `instrument_parameter` | file `channel` and `parameter` |

Use `fl_find_parameters` to look up a synth or effect control. For FLEX macros, include `expected_name` and `expected_preset` on both new links and curve edits. See [static patch edits](sound-design.md#audition-a-saved-patch) for the supported layouts and live lookup option. Channel cutoff and resonance address FL's channel controls. The instrument must respond to the chosen control. Pitch center is 0.5 in normalized units or zero with `unit` set to `semitones` or `cents`. [Check pitch range](sound-design.md#write-a-pitch-bend) before auditioning. These envelopes affect the Playlist and will be absent from an isolated pattern render.

```json
[
  {"op":"automation","target":"mixer_volume","insert":6,"name":"Piano fade","track":10,"bar":61,"points":[[0,0.8],[12,0.62],[16,0]]},
  {"op":"automation","target":"effect_mix","insert":6,"slot":0,"name":"Reverb throw","track":11,"bar":60,"points":[[0,0.2],[3,0.2],[3.2,0.9],[4,0.2]]}
]
```

Read `fl_automation` with a type 5 file channel ID to inspect a native v3 point list, length and links. To revise it, use `{"op":"curve","channel":7,"points":[[0,0.7],[128,0.8],[256,0.7]]}` with the original length. This replaces the primary curve with linear points and keeps the secondary curve, links and clip placements. It applies to all uses of the channel.

`duck` generates a mixer-volume envelope from trigger note starts in the saved Playlist. It uses the saved fader as its resting position. `depth` is the fraction of that normalized position to pull down and `release_beats` is the recovery time in quarter notes. The trigger is a **file channel**. The compressor edit uses a **mixer insert** as its trigger. Regenerate the envelope from the source if the drum pattern changes.

## Save and recover

| Tool | Result |
| --- | --- |
| `fl_save_project` | Stop playback and supply `expected_session` from `fl_status`. `mode: "new_version"` requests FL's numbered save. `mode: "current"` can overwrite the open project. For a current save you can also pass its pre-save `expected_sha256` with `verify_path`. An untitled project can prompt for a location. |
| `fl_checkpoint` | Copies a saved FLP and verifies the copy. Use optional `expected_sha256` or `destination`. Without a destination the next free `checkpoint 001` through `checkpoint 999` is used. |
| `fl_restore_checkpoint` | Supply the checkpoint as `source` and its digest as `expected_sha256`. Publishes a separate restored file and returns its path. |
| `fl_open_project` | Supply a trusted `source`, its `expected_sha256` and the current `expected_session`. Refuses a dirty project, playback or armed recording. Waits for a new clean session with a stable channel count, PPQ and tempo matching the file, then checks its digest. Inspect `confirmed` and `last_observed` before further work. |

**FL chooses where it saves.** `verify_path` tells the MCP which file to observe. It cannot redirect a save. For `new_version`, use an unused path where you expect the numbered file. For `current`, use the actual existing path. Both modes check for a changed revision and a clean session. With no path a clean save reports `clean_unverified`.

For saves and opens, check `confirmed`, `state`, `session_id`, `observed_sha256` and `last_observed`. After a timeout or session change, inspect the FL window and use `fl_status` and `fl_project` before retrying. The controller cannot report the absolute path of the active project. Even a confirmed result has `active_path_verified: false`. Check the open file in FL before overwriting anything.

A project checkpoint copies the FLP alone. Keep the associated samples, presets and plugin installations available.

## Stems and measurements

Use `fl_render_stem` for one aligned export per call. Pass `source`, `scope`, an array of `ids` and an optional fresh WAV `destination`. Use identical `start_bar` and `bars` selections across stems. The output passes through applicable effects and the Master. Master processing and nonlinear effects can prevent isolated files summing exactly to the full mix.

| Scope | What is heard |
| --- | --- |
| `channel` | The selected file channel IDs. Other sound generators are muted. |
| `insert` | Rack channels routed directly to the specified mixer inserts. |
| `playlist` | The specified one-based Playlist rows, including their shared instruments. Automation clips stay active. |
| `bus` | Only the selected direct sends to Master. Upstream audio, sidechain triggers and effects remain active. Use this for a drum group, wet-only return or sidechained bass. |

In the [demo](../examples/README.md), the drum bus is insert 7 and the bass is insert 5. To check for overlap, export one stem with `scope: "channel"` and `ids: [0]` for the kick and another with `ids: [4]` for bass. If you add a sidechain compressor on the bass as in the mixer example, use `scope: "bus"` and `ids: [5]` to keep its trigger active.

All three analysis tools take `wav` and optional `start_seconds` and `seconds` or 4/4 `tempo_bpm`, `start_bar` and `bars`. Use up to an hour of finalized mono or stereo WAV audio. For a pair, specify the second absolute WAV path as `reference`. Use `reference_start_seconds` to align a different section. Otherwise both start at the same time. Without a duration, the shorter remaining selection determines the comparison length.

- `fl_meter_audio` reports integrated loudness in LUFS, maximum 400 ms and 3 s loudness, sample peak, estimated true peak in dBTP, dominant frequencies and RMS by band. It uses [ITU-R BS.1770-5](https://www.itu.int/dms_pubrec/itu-r/rec/bs/R-REC-BS.1770-5-202311-I!!PDF-E.pdf) K weighting, overlapping 400 ms gates, a −70 LUFS absolute gate, a relative gate 10 LU below the first pass and a 4× interpolation filter. The [De Man filter formulation](https://github.com/csteinmetz1/pyloudnorm/blob/master/pyloudnorm/iirfilter.py) adapts weighting to the file rate. Null results indicate silence, a closed gate, or too little audio to complete that measurement.
- `fl_compare_audio` applies attenuation to match integrated levels, retaining at least 1 dB of estimated true-peak headroom. The stereo preview plays A then the reference. Check `switch_seconds`. `listen_seconds` is per side, up to four. Level matching uses the entire selection. `include_audio: false` returns measurements alone. Positive values in `matched_reference_minus_a_db` indicate more energy in the reference after matching. Neither WAV is modified.
- `fl_check_masking` compares aligned, same-rate stems in 25–160 Hz by default. Specify `min_hz` and `max_hz` within 10–400 Hz to change the band. Each overlapping Hann window contributes the smaller power in each shared bin, summed across frequencies and time. The overlap percentage is twice the shared energy divided by the sum of active energies. A −65 dBFS floor excludes inaudible frames. Check `hotspots` for the strongest shared frequencies and offsets from the selection start. Listen to the full mix at those times before deciding to attenuate, retime, EQ or sidechain either source.

For a quick review, render the same bars from two versions, pass the WAVs to `fl_compare_audio`, then listen to the returned audio block. Recheck the loudest section and transitions after any change.
