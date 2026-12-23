"""Explicit, bounded FL Studio MIDI API calls. Indexes match the MCP schemas."""
import arrangement
import channels
import general
import midi
import mixer
import patterns
import playlist
import plugins
import transport
import blood_mix as mix


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def integer(value, low, high, field):
    check(type(value) is int and low <= value <= high,
          f"{field} must be an integer in {low}..{high}")
    return value


def number(value, low, high, field):
    check(type(value) in (float, int) and low <= value <= high,
          f"{field} must be a number in {low}..{high}")
    return float(value)


def boolean(value, field):
    check(type(value) is bool, field + " must be true or false")
    return value


def label(value):
    check(isinstance(value, str) and 1 <= len(value) <= 64
          and value.strip() and value.isprintable(), "Use a printable name of 1 to 64 characters")
    return value


def page(count, start=0, limit=8):
    integer(start, 0, count, "start")
    integer(limit, 1, 16, "limit")
    return range(start, min(start + limit, count))


def channel_id(index):
    return integer(index, 0, channels.channelCount(1) - 1, "channel")


def track_id(index):
    return integer(index, 0, mixer.getTrackCount(), "track")


def slot_count(track):
    return mixer.getSlotCount(track) if hasattr(mixer, "getSlotCount") else 10


def tempo():
    # FL 26 reports millibeats per minute by default (130000 means 130 BPM).
    return mixer.getCurrentTempo() / 1000.0


def status():
    current = patterns.patternNumber()
    return {
        "connected": True, "api_version": general.getVersion(), "session_id": mix.session_id,
        "changed": general.getChangedFlag() if hasattr(general, "getChangedFlag") else None,
        "title": general.getProjectTitle(), "tempo_bpm": tempo(),
        "playing": bool(transport.isPlaying()), "recording": bool(transport.isRecording()),
        "mode": "song" if transport.getLoopMode() else "pattern",
        "position": transport.getSongPos(), "pattern": current,
        "pattern_name": patterns.getPatternName(current), "pattern_count": patterns.patternCount(),
        "pattern_max": patterns.patternMax(),
        "channels": channels.channelCount(1), "mixer_inserts": mixer.getTrackCount(),
        "selected_track": mixer.trackNumber(),
    }


def timeline(start=1, limit=8):
    """Read the loaded timeline without switching modes or moving the cursor."""
    integer(start, 1, 500, "start")
    integer(limit, 1, 16, "limit")
    ppq = general.getRecPPQ()
    per_bar = general.getRecPPB()
    ticks = transport.getSongLength(midi.SONGLENGTH_ABSTICKS)
    # FL 26.2 reports the final inclusive tick (e.g. 3071 for 8 bars at 96 PPQ).
    extent = ticks + 1 if per_bar and ticks > 0 and (ticks + 1) % per_bar == 0 else ticks
    markers = []
    for i in range(256):
        name = arrangement.getMarkerName(i)
        if not name:
            break
        markers.append(name[:64])
    return {
        "mode": "song" if transport.getLoopMode() else "pattern",
        "ppq": ppq, "ticks_per_bar": per_bar, "ticks": ticks,
        "bars_at_current_meter": extent / per_bar if per_bar else None,
        "duration_ms": transport.getSongLength(midi.SONGLENGTH_MS),
        "markers": markers, "tracks": [
            {"track": i, "name": playlist.getTrackName(i), "color": playlist.getTrackColor(i),
             "muted": bool(playlist.isTrackMuted(i))}
            for i in range(start, min(501, start + limit))],
    }


def playback(action):
    if action == "play":
        if not transport.isPlaying():
            transport.start()
    elif action == "stop":
        if transport.isPlaying():
            transport.stop()
    elif action in ("song", "pattern"):
        if bool(transport.getLoopMode()) != (action == "song"):
            transport.setLoopMode()
    else:
        raise ValueError("Expected play, stop, song or pattern")
    return status()


def change_tempo(bpm):
    target = round(number(bpm, 20, 300, "bpm") * 1000)
    before = tempo()
    mixer.setCurrentTempo(target)
    return {"before_bpm": before, "tempo_bpm": tempo()}


def pattern_list(start=1, limit=8):
    current = patterns.patternNumber()
    total = max(current, patterns.patternCount())
    integer(start, 1, total + 1, "start")
    indexes = page(total, start - 1, limit)
    return {"current": current, "last": total,
            "patterns": [{"pattern": i + 1, "name": patterns.getPatternName(i + 1),
                          "empty": bool(patterns.isPatternDefault(i + 1))} for i in indexes]}


def choose_pattern(pattern):
    integer(pattern, 1, min(999, patterns.patternMax()), "pattern")
    patterns.jumpToPattern(pattern)
    return status()


def active(pattern):
    integer(pattern, 1, 999, "pattern")
    check(patterns.patternNumber() == pattern, "Pattern changed. Read fl_channels again")


def rename_pattern(pattern, name):
    active(pattern)
    old = patterns.getPatternName(pattern)
    patterns.setPatternName(pattern, label(name))
    return {"pattern": pattern, "before": old, "name": patterns.getPatternName(pattern)}


def grid(index, start, length):
    return "".join("x" if channels.getGridBit(index, step, True) else "."
                   for step in range(start, start + length))


def channel_info(i):
    return {"channel": i, "name": channels.getChannelName(i, True),
            "volume": channels.getChannelVolume(i, 0, True),
            "pan": channels.getChannelPan(i, True),
            "muted": bool(channels.isChannelMuted(i, True)),
            "track": channels.getTargetFxTrack(i, True),
            "type": channels.getChannelType(i, True)}


def channel_list(start=0, limit=8, offset=0, length=16):
    integer(offset, 0, 255, "offset")
    integer(length, 1, min(64, 256 - offset), "length")
    count = channels.channelCount(1)
    rows = []
    for i in page(count, start, limit):
        row = channel_info(i)
        if row["type"] not in (midi.CT_AudioClip, midi.CT_AutoClip):
            row["steps"] = grid(i, offset, length)
        rows.append(row)
    return {"pattern": patterns.patternNumber(), "total": count, "offset": offset, "channels": rows}


def step_target(pattern, channel):
    active(pattern)
    i = channel_id(channel)
    check(channels.getChannelType(i, True) not in (midi.CT_AudioClip, midi.CT_AutoClip),
          "Audio and automation clips do not support step editing")
    return i


def write_steps(pattern, channel, steps, expected, offset=0):
    i = step_target(pattern, channel)
    integer(offset, 0, 255, "offset")
    check(isinstance(steps, str) and 1 <= len(steps) <= min(64, 256 - offset)
          and all(c in "x.-" for c in steps), "Use x for a hit, . for a rest, - to preserve")
    before = grid(i, offset, len(steps))
    check(expected == before, "Grid changed. Read fl_channels again. Current row is " + before)
    after = "".join(old if new == "-" else new for old, new in zip(before, steps))
    if before != after:
        general.saveUndo("Blood FL MCP steps", midi.UF_SS)
        for j, (old, new) in enumerate(zip(before, after)):
            if new != old:
                channels.setGridBit(i, offset + j, int(new == "x"), True)
    actual = grid(i, offset, len(steps))
    check(actual == after, "FL applied only part of the edit. Inspect the grid. Current row is " + actual)
    return {"pattern": pattern, "channel": i, "offset": offset, "before": before, "steps": actual}


def step_values(i, step):
    return {"pitch": channels.getCurrentStepParam(i, step, midi.pPitch, True),
            "velocity": channels.getCurrentStepParam(i, step, midi.pVelocity, True)}


def read_steps(pattern, channel, offset=0, length=16):
    i = step_target(pattern, channel)
    integer(offset, 0, 255, "offset")
    integer(length, 1, min(64, 256 - offset), "length")
    row = grid(i, offset, length)
    return {"channel": i, "pattern": pattern, "offset": offset, "steps": row,
            "hits": [dict(step=offset + j, **step_values(i, offset + j))
                     for j, hit in enumerate(row) if hit == "x"]}


def change_step(pattern, channel, step, **values):
    i = step_target(pattern, channel)
    integer(step, 0, 255, "step")
    check(channels.getGridBit(i, step, True), "Set the step to x first")
    check(values and set(values) <= {"velocity", "pitch"}, "Supply pitch or velocity")
    if "pitch" in values:
        integer(values["pitch"], 0, 127, "pitch")
    if "velocity" in values:
        integer(values["velocity"], 1, 127, "velocity")
    before = step_values(i, step)
    general.saveUndo("Blood FL MCP step properties", midi.UF_SS)
    for key, index in (("pitch", midi.pPitch), ("velocity", midi.pVelocity)):
        if key in values:
            channels.setStepParameterByIndex(i, pattern, step, index, values[key], True)
    return {"pattern": pattern, "channel": i, "step": step,
            "before": before, "after": step_values(i, step)}


def levels(values, extra):
    check(values and set(values) <= {"name", "pan", "volume", "muted", extra},
          "Supply at least one supported setting")
    if "name" in values:
        label(values["name"])
    if "volume" in values:
        number(values["volume"], 0, 1, "volume")
    if "pan" in values:
        number(values["pan"], -1, 1, "pan")
    if "muted" in values:
        boolean(values["muted"], "muted")


def change_channel(channel, **values):
    i = channel_id(channel)
    levels(values, "track")
    if "track" in values:
        track_id(values["track"])
    before = channel_info(i)
    if "name" in values:
        channels.setChannelName(i, values["name"], True)
    if "track" in values:
        channels.setTargetFxTrack(i, values["track"], True)
    if "volume" in values:
        channels.setChannelVolume(i, float(values["volume"]), midi.PIM_None, True)
    if "pan" in values:
        channels.setChannelPan(i, float(values["pan"]), midi.PIM_None, True)
    if "muted" in values:
        channels.muteChannel(i, int(values["muted"]), True)
    return {"before": before, "after": channel_info(i)}


def track_info(i):
    return {"track": i, "name": mixer.getTrackName(i), "volume": mixer.getTrackVolume(i),
            "volume_db": mix.db(i), "solo": bool(mixer.isTrackSolo(i)),
            "pan": mixer.getTrackPan(i), "muted": bool(mixer.isTrackMuted(i)),
            "separation": mixer.getTrackStereoSep(i), "slots": slot_count(i)}


def mixer_list(start=0, limit=8):
    count = mixer.getTrackCount() + 1
    rows = []
    for i in page(count, start, limit):
        row = track_info(i)
        row["peak_left"] = mixer.getTrackPeaks(i, midi.PEAK_L)
        row["peak_right"] = mixer.getTrackPeaks(i, midi.PEAK_R)
        rows.append(row)
    return {"total": count, "tracks": rows}


def change_track(track, **values):
    i = track_id(track)
    if "solo" in values:
        boolean(values["solo"], "solo")
        check(i > 0 and len(values) == 1, "Set solo alone on a non-Master insert")
        before = track_info(i)
        if values["solo"] != before["solo"]:
            mixer.soloTrack(i, int(values["solo"]))
        after = track_info(i)
        check(after["solo"] == values["solo"], "Solo readback failed. Inspect fl_mixer")
        return {"before": before, "after": after}
    if "volume_db" in values:
        check(len(values) == 1, "Set volume_db separately")
        before = track_info(i)
        mix.set_db(i, values["volume_db"])
        return {"before":before,"after":track_info(i)}
    levels(values, "separation")
    if "separation" in values:
        number(values["separation"], -1, 1, "separation")
    before = track_info(i)
    if "name" in values:
        mixer.setTrackName(i, values["name"])
    if "volume" in values:
        mixer.setTrackVolume(i, float(values["volume"]))
    if "pan" in values:
        mixer.setTrackPan(i, float(values["pan"]))
    if "separation" in values:
        mixer.setTrackStereoSep(i, float(values["separation"]))
    if "muted" in values:
        mixer.muteTrack(i, int(values["muted"]))
    return {"before": before, "after": track_info(i)}


def effect(i, slot):
    return {"slot": slot, "plugin": plugins.getPluginName(i, slot),
            "mix": mixer.getPluginMixLevel(i, slot),
            "enabled": bool(mixer.getPluginMuteState(i, slot))}


def effects(track):
    i = track_id(track)
    return {"track": i, "effects": [effect(i, s) for s in range(slot_count(i))
                                    if plugins.isValid(i, s)]}


def plugin_info(index, slot):
    integer(slot, -1, 255, "slot")
    if slot == -1:
        channel_id(index)
    else:
        integer(slot, 0, slot_count(track_id(index)) - 1, "slot")
    check(plugins.isValid(index, slot, True), "No loaded plugin at this location")
    return plugins.getPluginName(index, slot, 0, True)


def change_effect(track, slot, plugin, **values):
    integer(slot, 0, 255, "slot")
    check(plugin_info(track, slot) == plugin, "Plugin changed. Read fl_effects again")
    check(values and set(values) <= {"enabled", "mix"}, "Supply enabled or mix")
    if "mix" in values:
        number(values["mix"], 0, 1, "mix")
    if "enabled" in values:
        boolean(values["enabled"], "enabled")
    before = effect(track, slot)
    if "mix" in values:
        mixer.setPluginMixLevel(track, slot, float(values["mix"]))
    if "enabled" in values:
        mixer.setPluginMuteState(track, slot, int(values["enabled"]))
    return {"before": before, "after": effect(track, slot)}


def parameter(i, slot, p):
    return {"parameter_id": p, "name": plugins.getParamName(p, i, slot, True),
            "value": plugins.getParamValue(p, i, slot, True),
            "display": plugins.getParamValueString(p, i, slot, True)}


def parameters(index, slot, start=0, limit=8):
    name = plugin_info(index, slot)
    count = plugins.getParamCount(index, slot, True)
    return {"index": index, "slot": slot, "plugin": name, "total": count,
            "parameters": [parameter(index, slot, p) for p in page(count, start, limit)]}


def set_parameter(index, slot, plugin, parameter_id, value):
    check(plugin_info(index, slot) == plugin, "Plugin changed. Read fl_parameters again")
    p = integer(parameter_id, 0, plugins.getParamCount(index, slot, True) - 1, "parameter_id")
    target = number(value, 0, 1, "value")
    before = parameter(index, slot, p)
    plugins.setParamValue(target, p, index, slot, midi.PIM_None, True)
    return {"plugin": plugin, "before": before, "after": parameter(index, slot, p)}


def presets(index, slot=-1, start=0, limit=8):
    plugin = plugin_info(index, slot)
    count = max(0, plugins.getPresetCount(index, slot, True))
    flag = getattr(midi, "FPN_Preset", 6)
    def title(n):
        try:
            return plugins.getName(index,slot,flag,n,True)
        except Exception:
            return ""
    return {"plugin":plugin, "index":index, "slot":slot, "session_id":mix.session_id,
            "current":title(getattr(midi,"GPN_GetCurrentPreset",-1)),
            "total":count, "presets":[{"preset":n,"name":title(n)} for n in page(count,start,limit)]}


def change_preset(index, slot, plugin, direction):
    mix.stopped()
    check(plugin_info(index,slot)==plugin, "Plugin changed. Inspect fl_presets")
    check(direction in ("next","previous"), "Use next or previous")
    before = presets(index,slot)
    func = plugins.nextPreset if direction == "next" else plugins.prevPreset
    func(index,slot,True)
    # FL loads presets asynchronously, after this MIDI callback returns.
    # The server polls only fl_presets and never retransmits the change.
    return {"plugin":plugin, "before":before["current"], "session_id":mix.session_id,
            "requested":direction}


def save_project(expected_session, mode):
    mix.session(expected_session)
    mix.stopped()
    check(mode in ("new_version", "current"), "Choose new_version or current")
    cmd = midi.FPT_SaveNew if mode == "new_version" else midi.FPT_Save
    result = transport.globalTransport(cmd, 1, midi.PME_System, midi.GT_All)
    check(result != -1, "FL Studio declined the save request")
    return {"requested":mode, "changed":general.getChangedFlag(),
            "verify":"Confirm the saved path with fl_project. Untitled projects may show Save As."}


READ = {"fl_status": status, "fl_timeline": timeline, "fl_steps": read_steps, "fl_patterns": pattern_list, "fl_channels": channel_list,
        "fl_routes":mix.routes, "fl_mix_snapshots":mix.snapshots, "fl_compare_mix":mix.compare_mix, "fl_presets":presets,
        "fl_mixer": mixer_list, "fl_effects": effects, "fl_parameters": parameters}
WRITE = {"fl_transport": playback, "fl_set_tempo": change_tempo,
         "fl_set_route":mix.set_route, "fl_mix_snapshot":mix.snapshot, "fl_recall_mix":mix.recall_mix,
         "fl_change_preset":change_preset, "fl_save_project":save_project,
         "fl_select_pattern": choose_pattern, "fl_rename_pattern": rename_pattern,
         "fl_set_steps": write_steps, "fl_set_step": change_step, "fl_set_channel": change_channel,
         "fl_set_mixer": change_track, "fl_set_effect": change_effect, "fl_set_parameter": set_parameter}


def call(name, args):
    check(type(args) is dict, "Expected an arguments object")
    if name in READ:
        return READ[name](**args)
    check(name in WRITE, "Unknown tool")
    check(not transport.isRecording(), "Recording is armed or active. Disarm recording before editing")
    return WRITE[name](**args)
