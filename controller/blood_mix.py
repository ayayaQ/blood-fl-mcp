"""Bounded live mixer operations. Runs inside FL's controller interpreter."""
import time

import channels
import general
import midi
import mixer
import plugins
import transport


def check(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, low, high, name):
    check(type(value) is int and low <= value <= high, name + " is out of range")
    return value


def scalar(v, low, high, name):
    check(type(v) in (int, float) and low <= v <= high, "Invalid " + name)
    return float(v)


def name_ok(name):
    check(type(name) is str and name.isprintable() and name.strip() and len(name) <= 64,
          "Choose a printable name up to 64 characters")
    return name


def stopped():
    check(not transport.isPlaying(), "Stop playback before editing routes, recalls or dB levels")
    check(not transport.isRecording(), "Disarm recording first")
    if hasattr(general, "safeToEdit"):
        check(general.safeToEdit(), "FL Studio is busy. Wait for the current operation to finish")


def track_no(value, master=True):
    return integer(value, 0 if master else 1, mixer.getTrackCount(), "Mixer track")


def db(i):
    value = mixer.getTrackVolume(i, 1)
    return round(value, 4) if -200 < value < 50 and mixer.getTrackVolume(i) > 0 else None


def set_db(i, target):
    """FL exposes its dB conversion only for reading. Fit against the actual fader."""
    stopped()
    target = scalar(target, -60, 5, "volume_db")
    original = mixer.getTrackVolume(i)
    try:
        low, high = 0.0, 1.0
        best_error, best = 1e6, original
        for _ in range(18):
            value = (low + high) * 0.5
            mixer.setTrackVolume(i, value)
            actual = mixer.getTrackVolume(i, 1)
            error = abs(actual - target)
            if error < best_error:
                best_error, best = error, mixer.getTrackVolume(i)
            if error < 0.005:
                break
            if actual < target:
                low = value
            else:
                high = value
        check(best_error <= 0.08, "Requested dB level is unavailable on this fader")
        mixer.setTrackVolume(i, best)
        check(abs(mixer.getTrackVolume(i, 1) - target) <= 0.08, "Fader readback disagrees with requested dB")
    except Exception:
        mixer.setTrackVolume(i, original)
        raise


def route(src, dst):
    enabled = bool(mixer.getRouteSendActive(src, dst))
    return (round(mixer.getRouteToLevel(src, dst), 7) if enabled else None)


def outgoing(src):
    result = {}
    for dst in range(mixer.getTrackCount() + 1):
        if src != dst:
            level = route(src, dst)
            if level is not None:
                result[dst] = level
    return result


def routes(track):
    src = track_no(track)
    edges = {} if src == 0 else outgoing(src)
    incoming = []
    for index in range(1, mixer.getTrackCount()+1):
        if index != src:
            level = route(index, src)
            if level is not None:
                incoming.append({"track": index, "name": mixer.getTrackName(index), "level": level,
                                 "sidechain": level == 0})
    return {"track": src, "name": mixer.getTrackName(src), "inputs": incoming,
            "outputs": [{"track": i, "name": mixer.getTrackName(i), "level": v,
                         "sidechain": v == 0} for i, v in edges.items()]}


def reaches(start, target, audible=False):
    stack, seen = [start], set()
    while stack:
        i = stack.pop()
        if i == target:
            return True
        if i == 0 or i in seen:
            continue
        seen.add(i)
        for dst, value in outgoing(i).items():
            if not audible or value > 0:
                stack.append(dst)
    return False


def switch(src, dst, value):
    current = route(src, dst)
    if value is None:
        if current is not None:
            mixer.setRouteTo(src, dst, 0, False)
    else:
        if current is None:
            mixer.setRouteTo(src, dst, 1, False)
        if current is None or abs(value-current) > 0.00001:
            mixer.setRouteToLevel(src, dst, float(value))


def same_routes(current, expected):
    return current.keys() == expected.keys() and all(abs(current[k]-v)<0.0002 for k,v in expected.items())


def apply_routes(targets):
    now = {i: outgoing(i) for i in targets}
    for i, wanted in targets.items():
        for dst in now[i]:
            if dst not in wanted:
                switch(i, dst, None)
    for i, wanted in targets.items():
        for dst, level in wanted.items():
            if dst not in now[i]:
                check(not reaches(dst, i), "Refusing a mixer feedback loop")
            switch(i, dst, level)
    mixer.afterRoutingChanged()
    for i, wanted in targets.items():
        check(same_routes(outgoing(i), wanted), "Route readback disagrees on insert " + str(i))


def set_route(track, target, mode, level=None):
    stopped()
    src, dst = track_no(track, False), track_no(target)
    check(src != dst, "Cannot route an insert to itself")
    check(mode in ("bus", "send", "sidechain", "off"), "Use bus, send, sidechain or off")
    check(mode in ("send", "bus") or level is None, "Only bus or send accepts level")
    check(dst != 0 or mode in ("send","off"), "Use send or off for the Master route")
    before = outgoing(src)
    wanted = before.copy()
    if mode == "off":
        wanted.pop(dst, None)
    else:
        check(not reaches(dst, src), "Refusing a mixer feedback loop")
        if mode == "sidechain":
            wanted[dst] = 0.0
        else:
            wanted[dst] = 0.8 if level is None else scalar(level, 0.0001, 1, "send level")
        if mode == "bus":
            check(reaches(dst, 0, True), "Connect the bus to Master before sending tracks to it")
            wanted.pop(0, None)
    check(any(v > 0 and reaches(i, 0, True) for i, v in wanted.items()),
          "This would disconnect the last audible path to Master")
    prior = routes(src)
    try:
        apply_routes({src: wanted})
    except Exception as exc:
        try:
            apply_routes({src: before})
        except Exception as restore:
            raise ValueError("Route edit and rollback failed. Inspect fl_routes. " + str(restore))
        raise ValueError("Route edit reverted. " + str(exc))
    return {"before": prior, "after": routes(src), "mode": mode}


_snapshots = {}
session_id = ""


def reset_session():
    global session_id
    _snapshots.clear()
    session_id = str(int(time.time()*1000000))


reset_session()


def session(expected_session):
    check(expected_session == session_id, "The session changed. Inspect fl_status again")


def capture(params):
    count = mixer.getTrackCount()
    check(count <= 128 and channels.channelCount(1) <= 512, "Snapshot limit is 128 inserts and 512 channels")
    tracks, routes_data, racks, fx, values = {}, {}, {}, {}, {}
    for i in range(count+1):
        tracks[i] = (mixer.getTrackName(i), mixer.getTrackVolume(i), mixer.getTrackPan(i),
                     mixer.getTrackStereoSep(i), bool(mixer.isTrackMuted(i)))
        if i:
            routes_data[i] = outgoing(i)
        for j in range(mixer.getSlotCount(i) if hasattr(mixer,"getSlotCount") else 10):
            if not plugins.isValid(i,j):
                continue
            fx[(i,j)] = (plugins.getPluginName(i,j), mixer.getPluginMixLevel(i,j),
                         bool(mixer.getPluginMuteState(i,j)))
            if params:
                n = plugins.getParamCount(i,j,True)
                check(len(values)+n <= 2048, "Snapshot has too many effect parameters. Omit include_parameters")
                for k in range(n):
                    v = plugins.getParamValue(k,i,j,True)
                    if 0 <= v <= 1:
                        values[(i,j,k)] = v
    for c in range(channels.channelCount(1)):
        racks[c] = (channels.getChannelName(c,True), channels.getChannelVolume(c,False,True),
                    channels.getChannelPan(c,True), bool(channels.isChannelMuted(c,True)),
                    channels.getTargetFxTrack(c,True))
    return {"tracks":tracks, "routes":routes_data, "channels":racks, "effects":fx, "params":values}


def summary(key):
    state, optional = _snapshots[key]
    return {"name": key, "tracks":len(state["tracks"]), "channels":len(state["channels"]),
            "effects":len(state["effects"]), "connections":sum(len(m) for m in state["routes"].values()),
            "include_parameters":optional, "effect_parameters":len(state["params"])}


def snapshots():
    return {"session_id":session_id, "snapshots":[summary(k) for k in _snapshots]}


def snapshot(name, include_parameters=False):
    name_ok(name)
    check(type(include_parameters) is bool, "include_parameters must be boolean")
    check(name not in _snapshots, "Snapshot already exists. Choose a different name")
    check(len(_snapshots) < 32, "Snapshot limit reached for this session")
    check(not any(mixer.isTrackSolo(i) for i in range(mixer.getTrackCount()+1)),
          "Clear solos before capturing a mix")
    _snapshots[name] = (capture(include_parameters), include_parameters)
    return summary(name)


def get_snapshot(name):
    check(name in _snapshots, "Unknown snapshot for this session. Read fl_mix_snapshots")
    return _snapshots[name]


def different(a, b):
    if type(a) is float and type(b) in (int,float):
        return abs(a-b) > 0.0001
    return a != b


def changes(a, b, include_params=True):
    result = []
    labels = {"tracks":["name","volume","pan","separation","muted"],
              "effects":["plugin","mix","enabled"], "channels":["name","volume","pan","muted","track"]}
    for group in ("tracks","channels","effects","routes","params"):
        if group == "params" and not include_params:
            continue
        for key in sorted(set(a[group]) | set(b[group])):
            x, y = a[group].get(key), b[group].get(key)
            if x is None or y is None or group == "params":
                if different(x,y):
                    result.append([group,key,"value",x,y])
            elif group == "routes":
                for dst in sorted(set(x) | set(y)):
                    if different(x.get(dst),y.get(dst)):
                        result.append([group,key,dst,x.get(dst),y.get(dst)])
            else:
                for n,field in enumerate(labels[group]):
                    if different(x[n],y[n]):
                        result.append([group,key,field,x[n],y[n]])
    return result


def compare_mix(name, other=None, start=0, limit=32):
    a, p = get_snapshot(name)
    b, q = get_snapshot(other) if other is not None else (capture(p), p)
    diff = changes(a,b,p and q)
    integer(start,0,1000000,"start")
    integer(limit,1,64,"limit")
    return {"a": name,"b": other or "current", "total":len(diff), "start":start,
            "fields":["group","index","property_or_destination","a","b"],"changes":diff[start:start+limit]}


def apply_state(s, old):
    check(s["tracks"].keys() == old["tracks"].keys() and s["channels"].keys()==old["channels"].keys(),
          "Project structure changed. Cannot recall this mix")
    check({k:v[0] for k,v in s["effects"].items()} == {k:v[0] for k,v in old["effects"].items()},
          "Effect slots changed. Cannot recall this mix")
    check(all(v[0] == old["channels"][i][0] for i,v in s["channels"].items()),
          "Channel identities changed. Cannot recall this mix")
    check(s["params"].keys() == old["params"].keys(), "Effect parameters changed")
    if s["routes"] != old["routes"]:
        apply_routes(s["routes"])
    for i,(name,vol,pan,sep,muted) in s["tracks"].items():
        prior = old["tracks"][i]
        if name != prior[0]: mixer.setTrackName(i,name)
        if different(vol,prior[1]): mixer.setTrackVolume(i,vol)
        if different(pan,prior[2]): mixer.setTrackPan(i,pan)
        if different(sep,prior[3]): mixer.setTrackStereoSep(i,sep)
        if muted != prior[4]: mixer.muteTrack(i,int(muted))
    for c,(_,vol,pan,muted,track) in s["channels"].items():
        prior = old["channels"][c]
        if track != prior[4]: channels.setTargetFxTrack(c,track,True)
        if different(vol,prior[1]): channels.setChannelVolume(c,vol,midi.PIM_None,True)
        if different(pan,prior[2]): channels.setChannelPan(c,pan,midi.PIM_None,True)
        if muted != prior[3]: channels.muteChannel(c,int(muted),True)
    for (i,j),(name,mix,enabled) in s["effects"].items():
        before = old["effects"][(i,j)]
        if different(mix,before[1]): mixer.setPluginMixLevel(i,j,mix)
        if enabled != before[2]: mixer.setPluginMuteState(i,j,int(enabled))
    for (i,j,k),v in s["params"].items():
        if different(v,old["params"][(i,j,k)]):
            plugins.setParamValue(v,k,i,j,midi.PIM_None,True)


def recall_mix(name, expected_session):
    session(expected_session)
    stopped()
    target, params = get_snapshot(name)
    check(not any(mixer.isTrackSolo(i) for i in range(mixer.getTrackCount()+1)), "Clear solos before recall")
    before = capture(params)
    try:
        apply_state(target,before)
        after = capture(params)
        remaining = changes(target,after)
        check(not remaining, "Mixer did not accept all values. First mismatch " + str(remaining[:1]))
    except Exception as exc:
        try:
            apply_state(before,capture(params))
            check(not changes(before,capture(params)), "Rollback readback failed")
        except Exception as err:
            raise ValueError("Recall incomplete. Inspect mix before retrying. " + str(err))
        raise ValueError("Recall cancelled. Previous mix intact. " + str(exc))
    return {"recalled":name, "changed":len(changes(before,after)), "verified":True}
