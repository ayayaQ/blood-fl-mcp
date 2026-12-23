"""Live parameter identity and deferred readback for FL Studio's MIDI thread.

A setter can return the new display string before the numeric value catches
up. The server polls receipts in later callbacks. No setter sleeps or retries.
"""
import time
import blood_mix as mix

check = mix.check
integer = mix.integer
_instances = {}
_receipts = {}
_serial = 0
_session = None
identity_epoch = 0
_EPS = 1.0 / 65536


def _token(kind):
    global _serial
    _serial += 1
    return f"{mix.session_id}-{kind}{_serial}"


def invalidate(flags=None):
    global identity_epoch
    # FL has no per-load plugin UUID. A name or rack rebuild can include
    # replacing a plugin with another of the very same kind.
    if flags is None or flags & (getattr(mix.midi, "HW_Dirty_Names", 16384) |
                                  getattr(mix.midi, "HW_Dirty_ChannelRack", 262144)):
        _instances.clear()
        identity_epoch += 1
    elif flags & getattr(mix.midi, "HW_Dirty_Mixer_Display", 2):
        for location in list(_instances):
            if location[1] >= 0:
                del _instances[location]
        identity_epoch += 1


def _sync():
    global _session
    if _session != mix.session_id:
        _session = mix.session_id
        _instances.clear()
        _receipts.clear()


def _preset(i, s, n=None):
    if n is None:
        n = getattr(mix.midi, "GPN_GetCurrentPreset", -1)
    try:
        return mix.plugins.getName(i, s, getattr(mix.midi, "FPN_Preset", 6), n, True) or ""
    except Exception:
        return ""


def _location(index, slot):
    integer(slot, -1, 255, "slot")
    if slot == -1:
        integer(index, 0, mix.channels.channelCount(1) - 1, "channel")
    else:
        mix.track_no(index)
        count = mix.mixer.getSlotCount(index) if hasattr(mix.mixer, "getSlotCount") else 10
        integer(slot, 0, count - 1, "slot")
    if not mix.plugins.isValid(index, slot, True):
        _instances.pop((index, slot), None)
        raise ValueError("No loaded plugin at this location")


def pitch_range(plugin):
    # Observed in FL 26 on native channel pitch automation. This is
    # independent of the pitch knob's smaller scroll range.
    return 48 if (plugin or "").casefold() in ("sytrus", "flex") else None


def identity(index, slot):
    _sync()
    _location(index, slot)
    plug = mix.plugins
    name = plug.getPluginName(index, slot, 0, True)
    title = plug.getPluginName(index, slot, 1, True)
    count = plug.getParamCount(index, slot, True)
    preset = _preset(index, slot)
    macros = ()
    if name.casefold() == "flex":
        macros = tuple(plug.getParamName(p, index, slot, True) for p in range(10, min(18, count)))
    location = (index, slot)
    # On some FL builds this ID encodes only the location. It is an
    # extra invalidation signal, never sufficient evidence of identity.
    native_id = None
    if slot >= 0 and hasattr(mix.mixer, "getTrackPluginId"):
        try:
            native_id = mix.mixer.getTrackPluginId(index, slot)
        except (RuntimeError, TypeError, ValueError):
            pass
    # Reordering mixer inserts can leave both the numeric ID and the
    # reported plugin name unchanged. Include the owner in the guard.
    owner = (mix.mixer.getTrackName(index) if slot >= 0
             else mix.channels.getChannelName(index, True))
    key = (owner, native_id, name.casefold(), title, count, preset, macros)
    prev = _instances.get(location)
    if prev is None or prev[0] != key:
        _instances[location] = key, _token("i")
    result = dict(index=index, slot=slot, plugin=name, owner=owner, session_id=mix.session_id,
                  instance_id=_instances[location][1], preset=preset or None, total=count)
    if slot == -1:
        result["pitch_range_semitones"] = pitch_range(name)
    if macros:
        result["macros"] = [dict(parameter_id=n, name=m) for n, m in enumerate(macros, 10)]
    return result


def _same(info, plugin, instance_id=None, expected_preset=None):
    check(isinstance(plugin, str) and info["plugin"].casefold() == plugin.casefold(),
          "Plugin changed. Read fl_parameters again")
    if instance_id is not None:
        check(info["instance_id"] == instance_id, "Stale plugin instance. Read fl_parameters again")
    if expected_preset is not None:
        check(info["preset"] == expected_preset, "Preset changed or unavailable. Read fl_parameters again")


def check_plugin(index, slot, plugin, instance_id=None, expected_preset=None):
    info = identity(index, slot)
    _same(info, plugin, instance_id, expected_preset)
    return info


def _read(i, s, p):
    plug = mix.plugins
    name = plug.getParamName(p, i, s, True)
    value = plug.getParamValue(p, i, s, True)
    display = plug.getParamValueString(p, i, s, True)
    return dict(parameter_id=p, name=name, value=value, display=display)


def parameters(index, slot, start=0, limit=8):
    info = identity(index, slot)
    integer(start, 0, info["total"], "start")
    integer(limit, 1, 16, "limit")
    info["parameters"] = [_read(index, slot, p)
                          for p in range(start, min(start + limit, info["total"]))]
    return info


def _unit(display):
    # Units describe the current reading. A label like "off" has no unit.
    s = (display or "").strip()
    if not any(c.isdigit() for c in s):
        return None
    for unit in ("semitones", "cents", "kHz", "Hz", "dB", "ms", "BPM", "%", "°", "s"):
        if s.casefold().endswith(unit.casefold()) and s[:-len(unit)].strip()[-1:].isdigit():
            return unit
    return None


def find_parameters(index, slot, query="", group="", unit="", start=0, limit=32):
    info = identity(index, slot)
    integer(start, 0, info["total"], "start")
    integer(limit, 1, 64, "limit")
    check(all(type(s) is str and len(s) <= 128 for s in (query, group, unit)), "Invalid search")
    rows = []
    more = None
    for p in range(start, min(info["total"], start + 2048)):
        name = mix.plugins.getParamName(p, index, slot, True)
        if query.casefold() not in name.casefold():
            continue
        family = name.rsplit(" - ", 1)[0] if " - " in name else ""
        if info["plugin"].casefold() == "flex" and 10 <= p < 18:
            family = "Macros"
        if name.startswith("Band ") and len(name.split()) > 2:
            family = " ".join(name.split()[:2])
        if group.casefold() not in family.casefold():
            continue
        row = _read(index, slot, p)
        suffix = _unit(row["display"])
        if unit and unit.casefold() != (suffix or "").casefold():
            continue
        if len(rows) == limit:
            more = p
            break
        step, automatable = None, None
        if info["plugin"].casefold() == "fruity parametric eq 2" and p < 36:
            step = 1 / (3600 if p == 35 else (3600, 65536, 65536, 7, 6)[p // 7])
            automatable = True
        if info["plugin"].casefold() == "flex" and 10 <= p < 18:
            step, automatable = 1 / 65536, True
        if info["plugin"].casefold() == "sytrus" and p < 20 and family == "Main":
            divisions = (160, 256, 48, 256, 256, 256, 256, 256, 256, 256,
                         256, 8, 128, 112, 256, 96, 128, 192, 512, 512)
            step = 1 / divisions[p]
        row.update(group=family or None, unit=suffix, normalized_range=[0, 1],
                   step=step, automatable=automatable)
        rows.append(row)
    if more is None and start + 2048 < info["total"]:
        more = start + 2048
    info.update(parameters=rows, next_start=more)
    return info


def _prepare(item):
    check(type(item) is dict and set(item) <= {
        "index", "slot", "plugin", "instance_id", "expected_preset",
        "parameter_id", "expected_name", "value"
    }, "Unknown field in parameter change")
    check(all(k in item for k in ("index", "slot", "plugin", "parameter_id", "value")),
          "Each change needs a target, parameter_id and value")
    i, s = item["index"], item["slot"]
    info = check_plugin(i, s, item["plugin"], item.get("instance_id"), item.get("expected_preset"))
    p = integer(item["parameter_id"], 0, info["total"] - 1, "parameter_id")
    requested = mix.scalar(item["value"], 0, 1, "value")
    before = _read(i, s, p)
    check("expected_name" not in item or item["expected_name"] == before["name"],
          f"Parameter {p} is {before['name']!r}. Read fl_parameters again")
    if info["plugin"].casefold() == "flex" and 10 <= p < 18:
        check(item.get("instance_id") or (item.get("expected_preset") and item.get("expected_name")),
              "FLEX macros require instance_id or both expected_preset and expected_name")
    return dict(index=i, slot=s, parameter_id=p, plugin=info["plugin"], preset=info["preset"],
                instance_id=info["instance_id"], requested=requested, before=before,
                after=None, state="validated")


def _snapshot(receipt, job):
    rows = job["rows"]
    states = [x["state"] for x in rows]
    good = sum(s in ("confirmed", "adjusted") for s in states)
    pending = states.count("pending")
    if job["dry_run"]:
        state = "dry_run"
    elif pending:
        state = "pending"
    elif good == len(rows):
        state = "confirmed" if "adjusted" not in states else "adjusted"
    elif good:
        state = "partial"
    else:
        state = "failed"
    out = dict(session_id=job["session"], receipt=receipt, state=state,
               confirmed=state == "confirmed")
    if job["single"]:
        out.update(rows[0])
    else:
        out.update(changes=rows, verified_count=good, pending_count=pending, dry_run=job["dry_run"])
    if pending:
        out["verify"] = "Poll fl_parameter_status with this receipt. Do not resend edits."
    return out


def _start(changes, dry_run, single):
    check(type(dry_run) is bool, "dry_run must be boolean")
    check(type(changes) is list and 1 <= len(changes) <= 64, "Supply 1 to 64 changes")
    rows = []
    seen = set()
    for number, item in enumerate(changes, 1):
        try:
            row = _prepare(item)
            addr = (row["index"], row["slot"], row["parameter_id"])
            check(addr not in seen, "Duplicate parameter target")
            seen.add(addr)
            rows.append(row)
        except Exception as exc:
            raise ValueError(f"Change {number} rejected before writing. {exc}")
    job = dict(rows=rows, single=single, session=mix.session_id, dry_run=dry_run,
               samples={}, started=time.monotonic())
    # A dry run must reject the same oversized response as a real edit.
    if not single:
        import json
        check(len(json.dumps(rows, ensure_ascii=True)) < 30000,
              "Batch response could exceed the bridge limit. Split the changes.")
    if dry_run:
        return _snapshot(None, job)
    while len(_receipts) >= 32:
        del _receipts[next(iter(_receipts))]
    receipt = _token("w")
    _receipts[receipt] = job
    failed = False
    for row in rows:
        if failed:
            row["state"] = "skipped"
            continue
        try:
            i, s, p = row["index"], row["slot"], row["parameter_id"]
            check_plugin(i, s, row["plugin"], row["instance_id"])
            check(mix.plugins.getParamName(p, i, s, True) == row["before"]["name"],
                  "Control mapping changed during batch")
            mix.plugins.setParamValue(row["requested"], p, i, s, mix.midi.PIM_None, True)
            row["state"] = "pending"
        except Exception as exc:
            row.update(state="failed", error=str(exc)[:180] or "Plugin refused the write")
            failed = True
    return _snapshot(receipt, job)


def set_parameter(**item):
    return _start([item], False, True)


_COLUMNS = ("index", "slot", "plugin", "instance_id", "expected_preset",
            "expected_name", "parameter_id", "value")


def set_parameters(changes, dry_run=False, **defaults):
    check(type(changes) is list and 1 <= len(changes) <= 64, "Supply 1 to 64 changes")
    if type(changes[0]) is list:
        check(not defaults and all(type(c) is list and len(c) == len(_COLUMNS) for c in changes),
              "Malformed parameter rows")
        changes = [{k: v for k, v in zip(_COLUMNS, row) if v is not None} for row in changes]
    check(all(type(c) is dict for c in changes), "Expected parameter changes")
    check(set(defaults) <= {"index", "slot", "plugin", "instance_id", "expected_preset"}, "Invalid batch target")
    return _start([dict(defaults, **c) for c in changes], dry_run, False)


def parameter_status(receipt):
    _sync()
    check(type(receipt) is str and receipt in _receipts, "Receipt expired or session changed")
    job = _receipts[receipt]
    now = time.monotonic()
    for n, row in enumerate(job["rows"]):
        if row["state"] != "pending":
            continue
        try:
            i, s, p = row["index"], row["slot"], row["parameter_id"]
            check_plugin(i, s, row["plugin"], row["instance_id"])
            observed = _read(i, s, p)
            check(observed["name"] == row["before"]["name"], "Control changed after write")
            previous = job["samples"].get(n)
            if previous is None or previous[1] != observed:
                if now - job["started"] > 3:
                    row.update(state="unconfirmed", error="Value did not settle. Read fl_parameters before retrying.")
                    continue
                job["samples"][n] = (now, observed)
                continue
            if now - previous[0] < 0.02:
                continue
            matched = abs(observed["value"] - row["requested"]) <= _EPS
            moved = observed["value"] != row["before"]["value"]
            if matched or (moved and now - previous[0] >= 0.15):
                row.update(after=observed, state="confirmed" if matched else "adjusted")
            elif now - job["started"] > 3:
                row.update(state="unconfirmed", error="Value did not settle. Read fl_parameters before retrying.")
        except Exception as exc:
            row.update(state="stale", error=str(exc)[:180])
    return _snapshot(receipt, job)


def _catalog(index, slot):
    info = identity(index, slot)
    count = max(0, mix.plugins.getPresetCount(index, slot, True))
    info["total"] = count
    info["current"] = info["preset"] or ""
    return info


def _preset_row(index, slot, n):
    name = _preset(index, slot, n)
    # An ordinal alone can silently address another patch after changing packs.
    return dict(preset=n, name=name, preset_id=f"{n}:{name}" if name else None)


def presets(index, slot=-1, start=0, limit=8, query=""):
    info = _catalog(index, slot)
    count = info["total"]
    integer(start, 0, count, "start")
    integer(limit, 1, 64, "limit")
    check(type(query) is str and len(query) <= 128, "Invalid preset query")
    rows, more = [], None
    for n in range(start, min(start + 2048, count)):
        entry = _preset_row(index, slot, n)
        if query.casefold() not in entry["name"].casefold():
            continue
        if len(rows) == limit:
            more = n
            break
        rows.append(entry)
    if more is None and start + 2048 < count:
        more = start + 2048
    info.update(presets=rows, next_start=more, available=bool(count),
                selection_supported=bool(info["current"] and count and count <= 2048))
    return info


def select_preset(index, slot, plugin, instance_id, preset_id, allow_replace=False):
    """Return a plan. The server must verify each asynchronous step separately."""
    mix.stopped()
    info = _catalog(index, slot)
    _same(info, plugin, instance_id)
    check(isinstance(instance_id, str) and type(allow_replace) is bool, "Bad preset selection")
    check(0 < info["total"] <= 2048 and info["current"],
          "Cannot identify current preset. Use a trusted .fst in a saved project instead.")
    check(isinstance(preset_id, str) and ":" in preset_id, "Use preset_id from fl_presets")
    key = preset_id.split(":", 1)[0]
    check(key.isdigit() and len(key) <= 5, "Invalid preset ID")
    target = integer(int(key), 0, info["total"] - 1, "preset index")
    wanted = _preset_row(index, slot, target)
    check(wanted["preset_id"] == preset_id, "Preset not available in the current bank")
    matches = [n for n in range(info["total"]) if _preset(index, slot, n) == info["current"]]
    check(len(matches) == 1, "Cannot identify current preset uniquely")
    distance = target - matches[0]
    step = 1 if distance >= 0 else -1
    check(abs(distance) <= 64, "More than 64 preset steps. Choose a closer preset or load an .fst")
    path = [_preset(index, slot, n) for n in range(matches[0] + step, target + step, step)]
    check(all(path) and len(set([info["current"]] + path)) == len(path) + 1,
          "Preset path contains unreadable or ambiguous names")
    return dict(info, target=wanted["name"], preset_id=preset_id, steps=len(path),
                direction="next" if step == 1 else "previous", path=path,
                allow_replace=allow_replace, selected=not path, dry_run=not allow_replace,
                warning="Selecting a preset discards unsaved patch settings. Save a version first.")


def change_preset(index, slot, plugin, direction, instance_id=None, expected_preset=None):
    mix.stopped()
    check(direction in ("next", "previous"), "Use next or previous")
    info = check_plugin(index, slot, plugin, instance_id, expected_preset)
    if direction == "next":
        mix.plugins.nextPreset(index, slot, True)
    else:
        mix.plugins.prevPreset(index, slot, True)
    _instances.pop((index, slot), None)
    return dict(plugin=info["plugin"], before=info["preset"] or "", session_id=mix.session_id,
                requested=direction)
