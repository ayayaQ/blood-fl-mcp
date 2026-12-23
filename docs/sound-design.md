# Sound design in FL Studio

Start with `fl_status` and save a version before editing live. For a saved FLP, use the [preview, audition and write workflow](production.md#preview-listen-and-publish). Live rack indexes and saved channel IDs can differ. Look up the IDs for your project before using these examples.

## Find a control

Use `fl_find_parameters` with a live instrument channel as `index` and `slot: -1`. For an effect, use the mixer insert as `index` and the effect's zero-based `slot`. This example finds the unison controls on a Sytrus channel.

```json
{"index": 3, "slot": -1, "group": "Main", "query": "unison"}
```

- `query` and `group` match part of a name. `unit` matches the current display unit, such as `Hz` or `dB`. A control displaying “Off” may have no unit. Searches ignore case. Use `next_start` as the next `start` until it is null.
- Each control includes `parameter_id`, `name`, normalized `value`, `display` and a normalized range. A null `step` or `automatable` means unknown. For a short contiguous page use `fl_parameters` with a starting ID and a limit of 1–16.
- Copy the current `instance_id`, `plugin` and exact control name. Plugin matching ignores capitalization. Control and preset names must match exactly. For FLEX, read the preset and its eight macro names together. ID 10 is **Tone** on 808 Astronomic and **Filter** on LED Analogia.

An instance ID belongs to one controller session and location. It can expire on a project or preset change, rack or mixer refresh, rename or replacement. FL exposes no persistent plugin instance UUID through this interface. A replacement with identical reported properties and no refresh signal can be indistinguishable. Read again after changing the rack or mixer.

## Change multiple controls

Call `fl_set_parameters` with a dry run first. Replace the example ID with the one just read.

```json
{
  "index": 2, "slot": -1, "plugin": "FLEX",
  "instance_id": "replace-with-live-id", "expected_preset": "LED Analogia",
  "dry_run": true,
  "changes": [
    {"parameter_id": 10, "expected_name": "Filter", "value": 0.38},
    {"parameter_id": 11, "expected_name": "Tape", "value": 0.12}
  ]
}
```

Supply 1–64 distinct targets. Each row may override the shared location, plugin, instance and preset. FLEX macros require an instance ID or both expected names. Include all three when possible. Check every row, then set `dry_run` to `false` to apply. The controller checks the whole batch before the first write. A live failure can leave earlier changes applied. Inspect the failed and skipped rows before attempting recovery.

For a single change, call `fl_set_parameter` with the target fields, `parameter_id`, `expected_name` and `value` at the top level. Both tools send each edit once and poll fresh observations.

| Result | Next action |
| --- | --- |
| `confirmed` | Use `after.value` and `after.display`. Two stable reads matched the request within 1/65536. |
| `adjusted` | Compare the observed value with the request. FL may have rounded a stepped control. |
| `pending` | Call `fl_parameter_status` with the returned `receipt`. Keep waiting for a settled reading. Never resend the edit while waiting. |
| `partial`, `failed`, `stale`, `skipped` or `unconfirmed` | Inspect the rows and re-read the affected targets. A batch has no automatic rollback. |

The controller retains the latest 32 write receipts for the current session. A receipt records what was observed after a write. Subsequent automation or manual edits can change the sound.

## Select a preset

1. Call `fl_presets` with the location and an optional `query`. Copy the returned `instance_id` and the desired row's `preset_id`. IDs include the bank position and preset name. Refresh the list after a bank change.
2. While stopped, call `fl_select_preset` with `index`, `slot`, `plugin`, `instance_id` and `preset_id`. The default previews the path. Check `current`, `target`, `steps` and the warning.
3. **Changing a preset discards unsaved patch edits.** Save a version first. Repeat with `allow_replace: true` to step through the exposed bank. Each step is checked. If `selected` is false, inspect `last_observed` and re-read the plugin. An intermediate preset may be active.

The current name must identify one entry. Unreadable or ambiguous paths and jumps over 64 steps are refused. Some generators expose no usable preset bank. To find Sytrus Bach, use `fl_library` with `{"kind":"instrument","query":"Bach"}`, choose the trusted Sytrus `.fst` and use [`load_instrument`](production.md#sounds-and-notes) on a saved copy. `kind: "pack"` lists local `.flexpack` and `.flex2pack` files for reference. It cannot install a pack or select content in another bank.

## Audition a saved patch

Pass the following array as `operations` with an absolute `source` to `fl_preview_edit`. Use the same proposal with `fl_audition_edit`. For `fl_write_edit`, add the matching `preview_id` and an unused FLP `destination`.

```json
[
  {"op":"parameter","target":"effect_parameter","insert":0,"slot":6,
   "plugin":"Fruity Parametric EQ 2","parameter":7,"expected_name":"Band 1 freq","value":0.079},
  {"op":"parameter","target":"instrument_parameter","channel":2,
   "plugin":"FLEX","parameter":10,"expected_preset":"LED Analogia","expected_name":"Filter","value":0.38}
]
```

Saved edits use `parameter`. Live calls use `parameter_id`. Check `before`, `requested`, `after` and any `linked` warning. A linked controller may override the saved value during playback.

| Supported FL Studio 26 state | Static parameter IDs |
| --- | --- |
| Fruity Parametric EQ 2 | 0–35 |
| Sytrus Main | 0–19 except 2 (master pitch) |
| FLEX macros | 10–17 with verified preset and control names |

Other layouts are rejected. Use live controls for other parameters exposed by the plugin. For FLEX, `fl_project` recognizes Core 808s / 808 Astronomic and Core Synths / LED Analogia offline. When the saved preset is known but the macro names are missing, load that preset in FL. Include `live_index` and `instance_id` from the corresponding live instrument alongside `expected_preset` and `expected_name`. Verify the matching pack yourself. The MCP checks the live preset and label again on preview, audition and write. This option requires the live bridge. Apply the same guards to FLEX macro automation and single-link curve replacements.

## Write a pitch bend

Read `pitch_range_semitones` from `fl_channels`, instrument `fl_parameters` or the saved `fl_project`. The calibrated FL 26 channel-pitch range for Sytrus and FLEX is ±48 semitones. The smaller pitch knob range is a separate setting. The example bends down a whole tone, holds, then returns to center.

```json
[
  {"op":"automation","name":"Whole tone","channel":3,"target":"pitch",
   "track":8,"bar":1,"unit":"semitones","points":[[0,0],[1,-2],[3,-2],[4,0]]}
]
```

Times are quarter-note beats. With `unit: "cents"` use −200 for the same bend. The normalized equivalent is `0.5 + semitones / (2 × range)`. If the range is null, use normalized points or supply a measured one-sided `pitch_range_semitones` on the operation. `fl_automation` always returns normalized points. A single calibrated pitch link also returns `semitone_points`. A `curve` edit can use musical units on a single standard pitch link when the length stays the same.

## Start or clean a project

`fl_new_project` writes a fresh 4/4 FL Studio 26 project without opening it. The default is 130 BPM, 96 PPQ and 16 mixer inserts. Choose 1–125 inserts. The file contains one empty Sampler and an empty arrangement. Add instruments, then [arrange a score](usage.md#make-a-song).

```json
{"destination":"/absolute/path/Sketch.flp","name":"Sketch","tempo_bpm":124,"mixer_inserts":24}
```

For an existing file, call `fl_dependencies` with `source` and an optional file `channel` or zero-based `arrangement`. Inspect `removable` and `blockers`. The check includes notes, clips across arrangements, links, controller events and layer or loop references. Private plugin data cannot be inspected.

- Preview `{"op":"remove_channel","channel":0}` only for unused Samplers or generators. Keep at least one playable channel. Use original file IDs throughout the batch. The preview's `channel_map` gives surviving `[old,new]` IDs for audition filters and the next edit.
- Preview `{"op":"remove_arrangement","arrangement":0}` only for an empty, unselected arrangement without markers, named tracks or custom bindings. Higher arrangement IDs shift after each removal.

Write to a new file. Follow [Save and recover](production.md#save-and-recover) to check the revision, session and timeline before further live work.
