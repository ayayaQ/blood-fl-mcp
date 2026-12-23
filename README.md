# Blood FL MCP

Control FL Studio from an MCP client such as Codex. Ask it to lay out a song, route a drum bus, or play back the same four bars before and after a mix change.

**v0.5.0** · **54 tools** · **Apple Silicon** · [Apache-2.0](LICENSE)

[Quick start](#quick-start) · [64-bar demo](examples/README.md) · [Arranging and listening](docs/usage.md) · [Sound design](docs/sound-design.md) · [Mixing and production](docs/production.md) · [Troubleshooting](docs/usage.md#connection-troubleshooting) · [Repository layout](#repository-layout)

| What you want to do | How it works |
| --- | --- |
| Play and edit live | A Python controller inside FL Studio talks to the [Blood](https://github.com/anomalyco/blood) server over virtual CoreMIDI ports. Inspect the Channel Rack, edit steps, change plugin parameters and recall mix snapshots. |
| Design sounds | Find controls by name or unit. Preview preset changes, check FLEX macro names and verify batches of up to 64 live parameters. Audition supported patch edits before writing a new project. |
| Arrange a saved project | Start with a blank FLP or inspect existing patterns and file channel IDs. Preview a score or edits, audition changes and write a separate FLP. Add notes, instruments, buses, sidechains and automation. |
| Hear the result | FL Studio renders a temporary copy. An audio-capable client can listen to inline WAV excerpts, compare level-matched versions, check loudness and investigate kick/bass overlap. |

## Quick start

Use an Apple Silicon Mac with macOS 15 or newer, Xcode Command Line Tools, Python 3 and [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19) on your `PATH`. Blood is pre-alpha, so start with the tested compiler version. The test suite runs without FL Studio.

Live control requires FL Studio and the MIDI controller below. Saved-project editing targets **FL Studio 26** with a 4/4 project. Tested with build 26.2.3.5744 and MIDI API 46. Opening projects and rendering use the standard `/Applications/FL Studio 2026.app` location. Windows and Intel Macs are unsupported.

### 1. Build and test

```sh
git clone https://github.com/ayayaQ/blood-fl-mcp.git
cd blood-fl-mcp
blood --version
./check.sh
mkdir -p "$HOME/.local/bin"
install -m 755 bin/blood-fl-mcp "$HOME/.local/bin/blood-fl-mcp"
```

To work only with saved files and WAVs, skip the controller setup. Register the binary with `--offline` as its only argument. This disables MIDI and launching FL Studio. File writes, library search and audio analysis remain available.

### 2. Set up live control

Open FL Studio at least once so its user data folder exists. If you use a custom folder, set `FL_USER_DIR` to the directory containing `Settings/Hardware` before running the installer.

```sh
./install-controller.sh
"$HOME/.local/bin/blood-fl-mcp"
```

Leave the server running in that terminal while setting up MIDI. It waits quietly for input and keeps the ports available.

1. In FL Studio, enable **Options → Enable MIDI remote control** and **Enable MIDI output**. The output switch affects all MIDI devices.
2. Open **Options → MIDI settings** and refresh the device list. Enable the **Blood FL MCP** input and choose **Blood FL MCP** as the controller type.
3. Assign the same unused port number to the **Blood FL MCP** input and output. Leave master sync off.
4. In a second terminal, run `"$HOME/.local/bin/blood-fl-mcp" --status`. Look for `"connected":true`, the tempo and the current pattern. If it fails, check the [connection guide](docs/usage.md#connection-troubleshooting).

### 3. Connect Codex

```sh
codex mcp add fl-studio -- "$HOME/.local/bin/blood-fl-mcp"
codex mcp get fl-studio
```

Stop the setup server with Control-C and start a fresh Codex chat. Codex starts its own server. For another MCP client, use the absolute binary path as a stdio command with no arguments. No network listener or login item is required.

Start with a read-only request.

> Use fl-studio to show my tempo, the active pattern and the Channel Rack. Leave the project unchanged.

Then try a preview.

> Show me a 16-step groove for the drum channels in this project. Wait for my approval before editing any rows.

> Inspect my saved loop and preview an arrangement with an intro, verse and hook. Show me the section map and save a separate version only after I approve.

> Compare bars 9–12 of these two WAVs at matched loudness. Let me hear the difference, then report the measured peaks.

## Before editing

- **Live edits affect the open project immediately.** Save a version first. A plugin may reject part of an edit. If a call times out, inspect the target before retrying. `fl_save_project` in `current` mode can overwrite your current save.
- **File tools see the last saved revision.** For an arrangement or edit, supply an unused destination and a matching preview ID. `fl_new_project` creates a blank file directly. Confirm the result in FL Studio. Its file format is version dependent. Keep the source, samples and plugins available.
- **Use trusted projects, plugins, MIDI sources and clients.** Opening or rendering an FLP can run its plugins. MIDI packets are unauthenticated. Keep these virtual ports off external MIDI networks. Tool responses can include names, paths and audio that your MCP client may send to a model.

## Learn the workflows

- [Try the six-channel demo](examples/README.md) to arrange 64 bars, group the drums and duck the bass.
- [Make a song](docs/usage.md#make-a-song) from existing patterns or a JSON score. [Listen to a render](docs/usage.md#verify-a-song-by-ear) or [edit live steps](docs/usage.md#live-controls-and-rhythm-preview).
- [Design a sound](docs/sound-design.md) with preset checks, parameter search, batch writes, pitch bends and verified saves.
- [Mix and route](docs/production.md#mix-and-route), [edit sounds and notes](docs/production.md#sounds-and-notes), [write automation](docs/production.md#automation), [export stems](docs/production.md#stems-and-measurements) and [recover a version](docs/production.md#save-and-recover).

## Repository layout

| Directory | What’s inside |
| --- | --- |
| [`src/`](src/) | Blood server. Start at [`main.blood`](src/main.blood) or follow the [source guide](src/README.md) to a specific tool. |
| [`controller/`](controller/) | Python scripts that run inside FL Studio for live control. |
| [`native/`](native/) | C code for macOS MIDI, file access, rendering and audio analysis. |
| [`tests/`](tests/) | Offline fixtures, installer checks and the optional live smoke test. |
| [`docs/`](docs/) | User guides for arranging, rendering previews and mixing. |
| [`examples/`](examples/) | A 64-bar demo score and reusable mixer and automation edits. |

## Maintenance

`./check.sh` builds the server and runs Blood, native C, Python and stdio checks. For an optional live read-only check, run `python3 -B tests/smoke.py --live` from this directory.

To upgrade, rebuild and repeat the binary installation. Run `./install-controller.sh` to install all four Python files. In **View → Script output**, choose **Blood FL MCP** and **Reload script**. Restart your MCP client and check that `fl_status` reports `controller_version` `0.5.0`. Keep your existing registration if the executable path is unchanged.

To uninstall, run `codex mcp remove fl-studio`, close the clients and disable the MIDI input. Remove the installed binary and the dedicated `Blood FL MCP` controller folder under `~/Documents/Image-Line/FL Studio/Settings/Hardware` or your custom user data folder.

## License

Blood FL MCP is licensed under the [Apache License, Version 2.0](LICENSE). This independent project is unaffiliated with Image-Line. FL Studio, third-party plugins and sample libraries are separate products and are not included.
