# Build the D minor demo

This example starts with your own instruments. The three JSON files contain note data, Playlist placements and mixer instructions. You can run the offline tests with `./check.sh` to exercise all three files against a synthetic project without installing FL Studio.

## Prepare a template

In FL Studio 26, create a 4/4 project and save it as `Template.flp`. Leave patterns 2–12 unused. Use the following layout for the [score](demo.score.json) and both optional edits.

| File channel | Sound | Mixer insert |
| --- | --- | --- |
| 0 | Kick | 1 |
| 1 | Clap | 2 |
| 2 | Closed hi-hat | 3 |
| 3 | Snare | 4 |
| 4 | Pitched bass | 5 |
| 5 | Piano or keys | 6 |

Check `fl_project` and `fl_saved_mixer` before starting. Rack positions can differ from saved channel IDs. Start with inserts 1–6 routed directly to Master and insert 7 free and routed to Master. If your setup differs, adjust the IDs in copies of the JSON files. The arrangement plays the chords and melody on the same keys channel.

## Preview and write

Give `fl_preview_arrangement` both absolute paths, replacing the placeholders below.

```json
{
  "source": "/absolute/path/Template.flp",
  "score_file": "/absolute/path/blood-fl-mcp/examples/demo.score.json"
}
```

Check for 64 bars at 112 BPM, 11 new patterns, six Playlist tracks and 140 clips. The first page holds 128 clips. Add `"start": 128` to inspect the remainder. Expect hooks at bars 9 and 49 with a break at bar 33.

To write a separate project, call `fl_write_arrangement` with the original two paths, the returned `preview_id` and an unused absolute `destination` such as `/absolute/path/Demo.flp`. Omit paging fields. Inspect the result with `fl_project`.

## Try the mix

1. Preview [demo-mix.edits.json](demo-mix.edits.json) using `fl_preview_edit`, with the new `Demo.flp` as `source` and the absolute JSON path as `edits_file`. This routes the drums through insert 7 and sets levels for the hats, bass and keys.
2. To hear the proposed change, use `fl_audition_edit` with the same arguments plus `start_bar` 9 and `bars` 2. This step uses FL Studio's renderer. Skip it in offline mode.
3. Use `fl_write_edit` with `source`, `edits_file`, `preview_id` and a new `destination` such as `Mixed.flp`. Confirm the drum routes with `fl_saved_mixer`.
4. Repeat with `Mixed.flp` as the source and [demo-duck.edits.json](demo-duck.edits.json) as the edit. This places an envelope on Playlist track 7 that lowers the bass fader on 140 kick hits, recovering over half a beat. Use a new destination and compare the same bars.

For more detail see the [score format](../docs/usage.md#score-format) and [production guide](../docs/production.md).
