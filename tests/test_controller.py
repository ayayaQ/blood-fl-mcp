"""Exercise the installed script's source with a simulated FL project, never the DAW."""
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controller"))
for name in ("device", "channels", "mixer", "patterns", "midi", "general", "transport", "plugins", "playlist", "arrangement"):
    sys.modules[name] = NS()

import blood_fl_actions as a
import device_BloodFL as driver


class Project(unittest.TestCase):
    def setUp(self):
        self.tempo = 130000
        self.steps = set()
        self.values = {}
        self.output = []
        self.master = {"pan": 0.0, "vol": 0.8, "muted": False, "sep": 0, "name": "Master"}
        self.rack = {"pan": 0.0, "vol": 0.7, "muted": False, "track": 1, "name": "Kick"}
        self.fx = {"enabled": True, "mix": 0.5, "param": 0.0}
        self.recording = self.playing = self.mode = False
        self.pattern = 1
        self.title = "Pattern 1"
        self.loading = False
        a.midi = NS(CT_AudioClip=4, CT_AutoClip=5, UF_SS=2, pPitch=0, pVelocity=1,
                    PIM_None=0, PEAK_L=0, PEAK_R=1)
        a.general = NS(getVersion=lambda: 46, getProjectTitle=lambda: "Test", saveUndo=Mock())
        a.patterns = NS(patternNumber=lambda: self.pattern, patternCount=lambda: 1, patternMax=lambda: 999,
                        getPatternName=lambda n: self.title, isPatternDefault=lambda n: False,
                        jumpToPattern=lambda n: setattr(self, "pattern", n),
                        setPatternName=lambda n, v: setattr(self, "title", v))
        a.transport = NS(isPlaying=lambda: self.playing, isRecording=lambda: self.recording,
                         getLoopMode=lambda: self.mode, getSongPos=lambda: 0.0,
                         setLoopMode=lambda: setattr(self, "mode", not self.mode),
                         start=lambda: setattr(self, "playing", True), stop=lambda: setattr(self, "playing", False))
        a.channels = NS(
            channelCount=lambda g: 2, getChannelType=lambda i,g: 0,
            getGridBit=lambda i,s,g: (i,s) in self.steps, setGridBit=self.set_bit,
            getCurrentStepParam=lambda i,s,p,g: self.values.get((i,s,p), [60,100][p]),
            setStepParameterByIndex=self.set_step,
            getChannelName=lambda i,g: self.rack["name"], setChannelName=lambda i,v,g: self.rack.update(name=v),
            getChannelVolume=lambda i,m,g: self.rack["vol"], setChannelVolume=lambda i,v,m,g: self.rack.update(vol=v),
            getChannelPan=lambda i,g: self.rack["pan"], setChannelPan=lambda i,v,m,g: self.rack.update(pan=v),
            getTargetFxTrack=lambda i,g: self.rack["track"], setTargetFxTrack=lambda i,v,g: self.rack.update(track=v),
            isChannelMuted=lambda i,g: self.rack["muted"], muteChannel=lambda i,v,g: self.rack.update(muted=v))
        a.mixer = NS(
            getCurrentTempo=lambda: self.tempo, setCurrentTempo=lambda v: setattr(self, "tempo", v),
            trackNumber=lambda: 0, getTrackCount=lambda: 2, getSlotCount=lambda i: 10,
            getTrackName=lambda i: self.master["name"], setTrackName=lambda i,v: self.master.update(name=v),
            getTrackVolume=lambda i,mode=0: self.master["vol"], setTrackVolume=lambda i,v: self.master.update(vol=v),
            isTrackSolo=lambda i: False,
            getTrackPan=lambda i: self.master["pan"], setTrackPan=lambda i,v: self.master.update(pan=v),
            getTrackStereoSep=lambda i: self.master["sep"], setTrackStereoSep=lambda i,v: self.master.update(sep=v),
            isTrackMuted=lambda i: self.master["muted"], muteTrack=lambda i,v: self.master.update(muted=v),
            getTrackPeaks=lambda i,m: 0.2, getPluginMixLevel=lambda i,s: self.fx["mix"],
            setPluginMixLevel=lambda i,s,v: self.fx.update(mix=v), getPluginMuteState=lambda i,s: self.fx["enabled"],
            setPluginMuteState=lambda i,s,v: self.fx.update(enabled=v))
        a.plugins = NS(
            isValid=lambda i,s,g=True: s in (-1, 2), getPluginName=lambda i,s,n=0,g=True: "Echo",
            getParamCount=lambda i,s,g: 1, getParamName=lambda p,i,s,g: "Time",
            getParamValue=lambda p,i,s,g: self.fx["param"], getParamValueString=lambda p,i,s,g: "ms",
            setParamValue=lambda v,p,i,s,m,g: self.fx.update(param=v))
        a.mix.mixer, a.mix.plugins, a.mix.channels = a.mixer, a.plugins, a.channels
        a.mix.general, a.mix.transport, a.mix.midi = a.general, a.transport, a.midi
        a.mix.reset_session()
        driver.device = NS(isAssigned=lambda: True, midiOutSysex=self.output.append)
        driver.OnProjectLoad(100)

    def setup_mix(self):
        self.routes = {(1,0):0.8,(2,0):0.8}
        a.mixer.getRouteSendActive = lambda i,j: (i,j) in self.routes
        a.mixer.getRouteToLevel = lambda i,j: self.routes[(i,j)]
        a.mixer.setRouteTo = lambda i,j,x,u: (self.routes.setdefault((i,j),0.8) if x else self.routes.pop((i,j)))
        a.mixer.setRouteToLevel = lambda i,j,x: self.routes.update({(i,j):x})
        a.mixer.afterRoutingChanged = Mock()
        a.mixer.getTrackVolume = lambda i, mode=0: (self.master["vol"]*80-64 if mode else self.master["vol"])
        self.solo = set()
        a.mixer.soloTrack = lambda i,v: self.solo.add(i) if v else self.solo.discard(i)
        a.mixer.isTrackSolo = lambda i: i in self.solo

    def test_mixer_db_solo_and_safety(self):
        self.setup_mix()
        r = a.call("fl_set_mixer", dict(track=2,volume_db=-4.5))
        self.assertAlmostEqual(r["after"]["volume_db"],-4.5,places=2)
        self.assertTrue(a.call("fl_set_mixer",dict(track=1,solo=True))["after"]["solo"])
        with self.assertRaises(ValueError):
            a.call("fl_mix_snapshot",dict(name="bad"))
        self.playing=True
        with self.assertRaises(ValueError):
            a.call("fl_set_mixer",dict(track=1,volume_db=-2))
        self.playing=False
        self.recording=True
        with self.assertRaises(ValueError):
            a.call("fl_set_route",dict(track=1,target=2,mode="send"))

    def test_save_guard_and_command(self):
        a.general.getChangedFlag = lambda: 0
        a.midi.FPT_SaveNew, a.midi.FPT_Save = 100, 101
        a.midi.PME_System, a.midi.GT_All = 2, 8
        a.transport.globalTransport = Mock(return_value=123456789)
        sid = a.mix.session_id
        for session,mode in [('stale','current'),(sid,'unknown')]:
            with self.assertRaises(ValueError):
                a.call("fl_save_project",dict(expected_session=session,mode=mode))
        self.playing=True
        with self.assertRaises(ValueError):
            a.call("fl_save_project",dict(expected_session=sid,mode="current"))
        self.playing=False
        a.transport.globalTransport.assert_not_called()
        for mode,code in [('current',101),('new_version',100)]:
            saved=a.call("fl_save_project",dict(expected_session=sid,mode=mode))
            self.assertEqual(saved['requested'],mode)
            self.assertNotIn("result",saved)
            a.transport.globalTransport.assert_called_with(code,1,2,8)

    def test_loaded_preset_navigation_guards(self):
        a.plugins.getPresetCount=lambda i,s,g: 3
        a.plugins.getName=lambda i,s,k,n,g: "Current" if n<0 else "Preset " + str(n)
        a.plugins.nextPreset=Mock()
        a.plugins.prevPreset=Mock()
        self.assertEqual(a.call("fl_presets",dict(index=0,start=1,limit=1))['presets'],
                         [dict(preset=1,name="Preset 1",preset_id="1:Preset 1")])
        args=dict(index=0,slot=-1,plugin="Echo",direction="next")
        with self.assertRaises(ValueError):
            a.call("fl_change_preset",dict(args,plugin="stale"))
        self.playing=True
        with self.assertRaises(ValueError):
            a.call("fl_change_preset",args)
        self.playing=False
        a.call("fl_change_preset",args)
        a.plugins.nextPreset.assert_called_once_with(0,-1,True)
        a.call("fl_change_preset",dict(args,direction="previous"))
        a.plugins.prevPreset.assert_called_once_with(0,-1,True)

    def test_route_guards_and_rollback(self):
        self.setup_mix()
        a.call("fl_set_route",dict(track=1,target=2,mode="sidechain"))
        self.assertTrue(a.call("fl_routes",dict(track=2))["inputs"][0]["sidechain"])
        self.assertEqual(self.routes[(1,2)],0)
        for src,dst,mode in [(2,1,"send"),(1,1,"bus"),(1,0,"off")]:
            with self.assertRaises(ValueError):
                a.call("fl_set_route",dict(track=src,target=dst,mode=mode))
        a.call("fl_set_route",dict(track=1,target=2,mode="bus",level=.55))
        self.assertEqual(self.routes,{(2,0):.8,(1,2):.55})
        a.mixer.setRouteToLevel = lambda i,j,x: None
        with self.assertRaises(ValueError):
            a.call("fl_set_route",dict(track=1,target=0,mode="send",level=.25))
        self.assertEqual(self.routes,{(2,0):.8,(1,2):.55})

    def test_mix_recall_and_expiration(self):
        self.setup_mix()
        sid = a.call("fl_status",{})["session_id"]
        a.call("fl_mix_snapshot",dict(name="A",include_parameters=True))
        a.call("fl_set_mixer",dict(track=2,volume=.55,pan=-.25))
        a.call("fl_set_route",dict(track=1,target=2,mode="bus"))
        self.fx.update(mix=.33,param=.45)
        a.call("fl_mix_snapshot",dict(name="B",include_parameters=True))
        self.assertGreater(a.call("fl_compare_mix",dict(name="A",other="B"))["total"],3)
        with self.assertRaises(ValueError):
            a.call("fl_recall_mix",dict(name="A",expected_session="other"))
        a.call("fl_recall_mix",dict(name="A",expected_session=sid))
        self.assertEqual(a.call("fl_compare_mix",dict(name="A"))["total"],0)
        self.assertEqual(self.fx["param"],0)
        self.assertEqual(self.routes,{(1,0):.8,(2,0):.8})
        driver.OnProjectLoad(0)
        self.assertFalse(a.call("fl_mix_snapshots",{})["snapshots"])
        self.assertNotEqual(a.mix.session_id,sid)

    def test_timeline_is_read_only_and_bounded(self):
        a.general.getRecPPQ = lambda: 96
        a.general.getRecPPB = lambda: 384
        a.midi.SONGLENGTH_MS = 0
        a.midi.SONGLENGTH_ABSTICKS = 2
        a.transport.getSongLength = lambda unit: {2: 384 * 64 - 1, 0: 118154}[unit]
        a.arrangement = NS(getMarkerName=lambda i: ["Intro", "Hook", ""][i])
        a.playlist = NS(getTrackName=lambda i: f"Track {i}", getTrackColor=lambda i: 0, isTrackMuted=lambda i: i == 500)
        self.recording = True
        info = a.call("fl_timeline", dict(start=500, limit=4))
        self.assertEqual(info["markers"], ["Intro", "Hook"])
        self.assertEqual(info["bars_at_current_meter"], 64)
        self.assertEqual(info["duration_ms"], 118154)
        self.assertEqual(info["tracks"], [dict(track=500, name="Track 500", color=0, muted=True)])
        self.assertTrue(self.recording)
        for invalid in (0, 501):
            with self.assertRaises(ValueError):
                a.call("fl_timeline", dict(start=invalid))

    def set_bit(self, channel, step, value, use_global):
        self.assertTrue(use_global)
        (self.steps.add if value else self.steps.discard)((channel, step))

    def set_step(self, i, pattern, step, key, value, use_global):
        self.assertTrue(use_global)
        self.assertEqual(pattern, self.pattern)
        self.values[i, step, key] = value

    def packets(self, name, args, expires=None):
        obj = dict(name=name, arguments=args, expires=expires or int(time.time() * 1000) + 2000)
        raw = json.dumps(obj, ensure_ascii=True).encode()
        chunks = [raw[i:i+192] for i in range(0, len(raw), 192)]
        for i, data in enumerate(chunks):
            last = b"." if i == len(chunks) - 1 else b"+"
            yield b"\xf0\x7dBF1Qabdcef12" + ("%04x" % i).encode() + last + data + b"\xf7"

    def message(self, name, args, expires=None):
        self.output.clear()
        for part in self.packets(name, args, expires):
            event = NS(sysex=part, handled=False)
            driver.OnSysEx(event)
            self.assertTrue(event.handled)
        self.assertTrue(self.output)
        for i, data in enumerate(self.output):
            self.assertEqual(data[:18], b"\xf0\x7dBF1Rabdcef12" + ("%04x" % i).encode())
            self.assertEqual(data[18:19], b"." if i == len(self.output) - 1 else b"+")
            self.assertEqual(data[-1], 247)
            self.assertLess(max(data[1:-1]), 128)
        return json.loads(b"".join(part[19:-1] for part in self.output))

    def call(self, tool, **args):
        result = self.message(tool, args)
        self.assertTrue(result["ok"], result)
        return result["data"]

    def test_tempo_transport_and_patterns(self):
        self.assertEqual(self.call("fl_status")["tempo_bpm"], 130)
        self.assertEqual(self.call("fl_set_tempo", bpm=102.25)["tempo_bpm"], 102.25)
        self.assertEqual(self.tempo, 102250)
        for action in ["play", "play", "song", "song"]:
            self.assertTrue(self.call("fl_transport", action=action)["playing"])
        self.assertTrue(self.mode)
        self.assertFalse(self.call("fl_transport", action="stop")["playing"])
        self.call("fl_select_pattern", pattern=2)
        self.call("fl_rename_pattern", pattern=2, name="🥁" * 50)
        self.assertEqual(self.call("fl_patterns")["patterns"][1]["name"], "🥁" * 50)

    def test_step_sequence_and_edit(self):
        self.steps = {(0, 5), (0, 8)}
        opts = dict(pattern=1, channel=0)
        self.assertEqual(self.call("fl_channels", offset=4, length=4)["channels"][0]["steps"], ".x..")
        self.call("fl_set_steps", offset=4, steps="x-.x", expected=".x..", **opts)
        self.assertEqual(self.steps, {(0, 4), (0, 5), (0, 7), (0, 8)})
        self.call("fl_set_step", step=5, pitch=48, velocity=91, **opts)
        hits = self.call("fl_steps", **opts)["hits"]
        self.assertEqual(hits[1], dict(step=5, pitch=48, velocity=91))
        self.assertEqual(a.general.saveUndo.call_count, 2)

    def test_stale_grid_and_wrong_pattern(self):
        for pattern, expected in [(1, "xxxx"), (2, "....")]:
            result = self.message("fl_set_steps", dict(channel=0, pattern=pattern, steps="x...", expected=expected))
            self.assertFalse(result["ok"])
        self.assertFalse(self.steps)
        a.general.saveUndo.assert_not_called()

    def test_mixer_and_channel(self):
        self.call("fl_set_channel", channel=0, track=2, volume=0.82, muted=True, pan=-0.1, name="Bass")
        self.assertEqual(self.rack, dict(track=2, vol=0.82, muted=True, pan=-0.1, name="Bass"))
        self.call("fl_set_mixer", track=0, volume=0.2, pan=0.3, separation=0.6, muted=True, name="Mix")
        self.assertEqual(self.master, dict(vol=0.2, pan=0.3, sep=0.6, muted=True, name="Mix"))
        self.assertEqual(len(self.call("fl_mixer")["tracks"]), 3)

    def test_deferred_readback_consistency_and_single_write(self):
        self.fx["param"] = 0
        a.plugins.getPluginName = lambda *args: "Fruity parametric EQ 2"
        a.plugins.getParamValueString = lambda *args: "35Hz"
        a.plugins.setParamValue = Mock()
        target = dict(index=0, slot=2, plugin="Fruity Parametric EQ 2", parameter_id=0, value=.079)
        reading = a.call("fl_parameters", dict(index=0, slot=2))
        with patch.object(a.controls.time, "monotonic", side_effect=[0, .1, .2, .3, .4]):
            receipt = a.call("fl_set_parameter", dict(target, instance_id=reading["instance_id"]))
            self.assertEqual(receipt["state"], "pending")
            poll = dict(receipt=receipt["receipt"])
            for _ in range(2):
                self.assertIsNone(a.call("fl_parameter_status", poll)["after"])
            self.fx["param"] = .0789947509765625
            self.assertFalse(a.call("fl_parameter_status", poll)["confirmed"])
            result = a.call("fl_parameter_status", poll)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["after"]["value"], self.fx["param"])
        self.assertEqual(result["after"]["display"], "35Hz")
        a.plugins.setParamValue.assert_called_once()
        a.mix.reset_session()
        with self.assertRaisesRegex(ValueError, "expired"):
            a.call("fl_parameter_status", poll)
        with self.assertRaisesRegex(ValueError, "Stale"):
            a.call("fl_set_parameter", dict(target, instance_id=reading["instance_id"]))
        a.plugins.setParamValue.assert_called_once()

    def test_instance_change_and_macro_guards(self):
        a.plugins.getPluginName = lambda *args: "FLEX"
        a.plugins.getName = lambda i, *args: ["808 Astronomic", "LED Analogia"][i]
        a.plugins.getParamCount = lambda *args: 45
        a.plugins.getParamName = lambda p, i, *args: ["Tone", "Filter"][i] if p == 10 else "Knob"
        a.plugins.getParamValueString = lambda *args: "40%"
        a.plugins.setParamValue = Mock()
        info = a.call("fl_find_parameters", dict(index=1,slot=-1,query="fil",group="macro",unit="%"))
        self.assertEqual([row["parameter_id"] for row in info["parameters"]], [10])
        self.assertEqual(info["macros"][0]["name"], "Filter")
        guarded = dict(index=1, slot=-1, plugin="FLEX", parameter_id=10,
                       expected_preset="LED Analogia", expected_name="Filter", value=.3)
        for override in [dict(index=0), dict(index=0,expected_preset="808 Astronomic"),
                         dict(expected_name="Tone")]:
            with self.assertRaises(ValueError):
                a.call("fl_set_parameter", dict(guarded, **override))
        a.plugins.setParamValue.assert_not_called()
        a.call("fl_set_parameter", guarded)
        driver.OnRefresh(4096)
        self.assertEqual(a.call("fl_parameters", dict(index=1,slot=-1))["instance_id"],info["instance_id"])
        driver.OnRefresh(16384)
        with self.assertRaisesRegex(ValueError, "Stale"):
            a.call("fl_set_parameter", dict(guarded,instance_id=info["instance_id"]))
        a.plugins.setParamValue.assert_called_once()

    def test_compact_batch_guards_survive_the_midi_bridge(self):
        a.plugins.setParamValue = Mock()
        info = a.call("fl_parameters", dict(index=0, slot=2))
        row = [0, 2, "Echo", info["instance_id"], None, info["parameters"][0]["name"], 0, .7]
        result = self.message("fl_set_parameters", dict(dry_run=True, changes=[row]))
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["changes"][0]["requested"], .7)
        for invalid in (row[:-1], row+[1], row[:3]+["stale"]+row[4:],
                        row[:4]+["different"]+row[5:], row[:5]+["wrong"]+row[6:]):
            self.assertFalse(self.message("fl_set_parameters", dict(changes=[invalid]))["ok"])
        a.plugins.setParamValue.assert_not_called()

    def test_batch_preflight_and_midflight_failure(self):
        a.plugins.getParamCount = lambda *args: 4
        a.plugins.setParamValue = Mock(side_effect=[None, RuntimeError("rejected")])
        args = dict(index=0, slot=2, plugin="Echo",
                    changes=[dict(parameter_id=i, value=.2) for i in range(3)])
        for last in [dict(parameter_id=2,value=.1), dict(parameter_id=3,value=1.5),
                     dict(parameter_id=3,value=.2,expected_name="Wrong")]:
            with self.assertRaisesRegex(ValueError, "before writing"):
                a.call("fl_set_parameters", dict(args, changes=args["changes"]+[last]))
        self.assertEqual(a.call("fl_set_parameters", dict(args,dry_run=True))["state"], "dry_run")
        a.plugins.setParamValue.assert_not_called()
        result = a.call("fl_set_parameters", args)
        self.fx["param"] = .2
        with patch.object(a.controls.time, "monotonic", side_effect=[1, 1.1]):
            for _ in range(2):
                report = a.call("fl_parameter_status", dict(receipt=result["receipt"]))
        self.assertEqual(report["state"], "partial")
        self.assertEqual([c["state"] for c in report["changes"]], ["confirmed","failed","skipped"])
        self.assertEqual(a.plugins.setParamValue.call_count, 2)

    def test_same_slot_replacement_and_stale_receipt(self):
        loc = dict(index=0, slot=2)
        a.mixer.getTrackPluginId = lambda *args: 123
        old = a.call("fl_effects", dict(track=0))["effects"][0]
        info = a.call("fl_parameters", loc)
        self.assertEqual(old["instance_id"], info["instance_id"])
        edit = dict(loc, parameter_id=0, plugin="Echo", value=.2, instance_id=info["instance_id"])
        a.plugins.setParamValue = Mock()
        issued = a.call("fl_set_parameter", edit)
        a.mixer.getTrackPluginId = lambda *args: 456
        receipt = a.call("fl_parameter_status", dict(receipt=issued["receipt"]))
        self.assertEqual(receipt["state"], "stale")
        self.assertIsNone(receipt["after"])
        with self.assertRaisesRegex(ValueError, "Stale"):
            a.call("fl_set_parameter", edit)
        a.plugins.getPluginName = lambda *args: "Other"
        with self.assertRaisesRegex(ValueError, "Plugin changed"):
            a.call("fl_set_parameter", edit)
        a.plugins.setParamValue.assert_called_once()

    def test_reordered_inserts_with_same_plugin_and_numeric_slot_id(self):
        a.mixer.getTrackPluginId = lambda *args: 100
        a.mixer.getTrackName = lambda i: "Cymbals"
        loc = dict(index=0, slot=2)
        info = a.call("fl_parameters", loc)
        a.mixer.getTrackName = lambda i: "Percussion"
        new = a.call("fl_parameters", loc)
        self.assertNotEqual(info["instance_id"], new["instance_id"])
        a.plugins.setParamValue = Mock()
        with self.assertRaisesRegex(ValueError, "Stale"):
            a.call("fl_set_parameter", dict(loc, instance_id=info["instance_id"],
                   plugin=info["plugin"], parameter_id=0, value=.3))
        a.plugins.setParamValue.assert_not_called()
        driver.OnRefresh(2)
        self.assertNotEqual(new["instance_id"], a.call("fl_parameters", loc)["instance_id"])

    def test_unstable_value_timeout_and_adjustment(self):
        data = dict(index=0, slot=2, plugin="Echo", parameter_id=0, value=.3)
        a.plugins.setParamValue = Mock()
        with patch.object(a.controls.time, "monotonic", side_effect=[0, .03, .25, 4, 4.1, 7.25]):
            first = a.call("fl_set_parameter", data)
            self.fx["param"] = .3125
            poll = dict(receipt=first["receipt"])
            self.assertEqual(a.call("fl_parameter_status", poll)["state"], "pending")
            result = a.call("fl_parameter_status", poll)
            self.assertEqual(result["state"], "adjusted")
            self.assertFalse(result["confirmed"])
            self.assertEqual(result["after"]["value"], .3125)
            poll = dict(receipt=a.call("fl_set_parameter", data)["receipt"])
            a.call("fl_parameter_status", poll)
            self.fx["param"] = .25
            unresolved = a.call("fl_parameter_status", poll)
            self.assertEqual(unresolved["state"], "unconfirmed")
            self.assertIsNone(unresolved["after"])
        self.assertEqual(a.plugins.setParamValue.call_count, 2)

    def test_preset_ids_and_ambiguous_bank(self):
        names = ["Bass", "Keys", "Bell"]
        a.plugins.getPresetCount = lambda *args: len(names)
        a.plugins.getName = lambda i, s, k, n, g: names[1] if n < 0 else names[n]
        a.plugins.nextPreset = Mock()
        a.plugins.prevPreset = Mock()
        loc = dict(index=0, slot=-1)
        info = a.call("fl_presets", dict(loc, query="be"))
        self.assertEqual(info["presets"], [dict(preset=2, name="Bell", preset_id="2:Bell")])
        args = dict(loc, plugin="Echo", instance_id=info["instance_id"], preset_id="2:Bell")
        plan = a.call("fl_select_preset", args)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["path"], ["Bell"])
        self.assertEqual(a.call("fl_select_preset", dict(args, preset_id="0:Bass"))["direction"], "previous")
        with self.assertRaisesRegex(ValueError, "not available"):
            a.call("fl_select_preset", dict(args, preset_id="2:Not available"))
        names[0] = names[1]
        with self.assertRaisesRegex(ValueError, "uniquely"):
            a.call("fl_select_preset", args)
        a.plugins.nextPreset.assert_not_called()
        a.plugins.prevPreset.assert_not_called()

    def test_search_and_pitch_ranges(self):
        a.plugins.getPluginName = lambda *args: "Sytrus"
        a.plugins.getParamCount = lambda *args: 597
        a.plugins.getParamName = lambda p, *args: "Main - Delay" if p in (0, 300, 596) else "Envelope"
        a.plugins.getParamValueString = lambda *args: "125 ms"
        args = dict(index=0, slot=-1, group="main", query="delay", unit="ms", limit=2)
        first = a.call("fl_find_parameters", args)
        self.assertEqual(first["pitch_range_semitones"], 48)
        self.assertEqual([p["parameter_id"] for p in first["parameters"]], [0, 300])
        self.assertEqual(first["next_start"], 596)
        last = a.call("fl_find_parameters", dict(args, start=596))
        self.assertIsNone(last["next_start"])
        self.assertIsNone(last["parameters"][0]["step"])
        self.assertIsNone(a.controls._unit("4 voices"))
        a.channels.getChannelPitch = lambda *args: 2
        a.plugins.getPluginName = lambda *args: "Unknown"
        row = a.channel_info(0)
        self.assertIsNone(row["pitch_range_semitones"])
        self.assertEqual(row["pitch_knob_range_semitones"], 2)

    def test_inclusive_timeline_at_144(self):
        self.tempo = 144000
        a.general.getRecPPQ = lambda: 96
        a.general.getRecPPB = lambda: 384
        a.midi.SONGLENGTH_MS, a.midi.SONGLENGTH_ABSTICKS = 0, 2
        a.transport.getSongLength = lambda unit: 6911 if unit else 29996
        a.arrangement = NS(getMarkerName=lambda i:"")
        a.playlist = NS(getTrackName=lambda i:"",getTrackColor=lambda i:0,isTrackMuted=lambda i:False)
        t = a.call("fl_timeline", {})
        self.assertEqual((t["last_tick"],t["total_ticks"],t["last_tick_ms"],
                          t["duration_ms_at_current_tempo"]),(6911,6912,29996,30000))

    def test_loaded_effect_and_instrument(self):
        self.assertEqual(self.call("fl_effects", track=0)["effects"][0]["slot"], 2)
        self.call("fl_set_effect", track=0, slot=2, enabled=False, mix=0.2, plugin="Echo")
        self.assertEqual(self.fx["mix"], 0.2)
        self.assertFalse(self.fx["enabled"])
        for slot in [-1, 2]:
            self.assertEqual(self.call("fl_parameters", index=0, slot=slot)["plugin"], "Echo")
            self.call("fl_set_parameter", index=0, slot=slot, parameter_id=0, plugin="Echo", value=0.35)
            self.assertEqual(self.fx["param"], 0.35)

    def test_invalid_edits_do_not_apply_partial_changes(self):
        for name, args in [
            ("fl_set_channel", dict(channel=0, name="Bad", track=7)),
            ("fl_set_mixer", dict(track=1, volume=0.7, muted=1)),
            ("fl_set_mixer", dict(track=-1, muted=True)),
            ("fl_set_mixer", dict(track=2, name="Oops", pan=3)),
            ("fl_set_effect", dict(track=1, slot=2, plugin="Wrong", mix=0.2)),
            ("fl_set_effect", dict(track=1, slot=2, plugin="Echo", mix=0.2, enabled=None)),
            ("fl_set_parameter", dict(index=1, slot=-1, plugin="Echo", parameter_id=1, value=1)),
            ("fl_set_parameter", dict(index=1, slot=2, plugin="Echo", parameter_id=0, value=-0.1)),
            ("fl_set_tempo", dict(bpm=True)), ("exec", dict(source=""))]:
            self.assertFalse(self.message(name, args)["ok"], name)
        self.assertEqual(self.rack["name"], "Kick")
        self.assertEqual(self.master["name"], "Master")
        self.assertEqual(self.master["vol"], 0.8)
        self.assertEqual(self.fx, dict(param=0, enabled=True, mix=0.5))

    def test_recording_interlock(self):
        self.recording = True
        for name in a.WRITE:
            self.assertIn("Recording", self.message(name, {})["error"])
        self.assertTrue(self.call("fl_status")["recording"])

    def test_expiration_and_loading(self):
        self.assertIn("expired", self.message("fl_set_tempo", {"bpm": 99}, 1)["error"])
        driver.OnProjectLoad(0)
        self.assertFalse(self.message("fl_set_tempo", {"bpm": 99})["ok"])
        self.assertEqual(self.tempo, 130000)

    def test_unpaired_or_bad_midi_does_nothing(self):
        frame = next(self.packets("fl_set_tempo", {"bpm": 200}))
        unrelated = NS(sysex=b"\xf0\x7dother\xf7", handled=False)
        driver.OnSysEx(unrelated)
        self.assertFalse(unrelated.handled)
        for bad in [frame[:-1], frame.replace(b"0000.", b"0001."), b"\xf0\x7dBF1Q\xf7"]:
            driver.OnSysEx(NS(sysex=bad))
        driver.device.isAssigned = lambda: False
        driver.OnSysEx(NS(sysex=frame))
        self.assertEqual(self.tempo, 130000)
        self.assertEqual(self.output, [])


if __name__ == "__main__":
    unittest.main()
