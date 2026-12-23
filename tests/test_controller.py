"""Exercise the installed script's source with a simulated FL project, never the DAW."""
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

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
                         [dict(preset=1,name="Preset 1")])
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
