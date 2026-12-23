#!/usr/bin/env python3
"""Exercise audio responses over stdio without launching FL Studio."""
import base64
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
SERVER = os.environ.get("FL_MCP_TEST_SERVER", ROOT / "bin" / "blood-fl-mcp")


def riff(tag, bits, channels, rate, data, junk=b""):
    def chunk(k, x):
        return k + struct.pack("<I", len(x)) + x + b"\0" * (len(x) % 2)
    align = channels * bits // 8
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate*align, align, bits)
    body = b"WAVE" + chunk(b"JUNK", junk) + chunk(b"fmt ", fmt) + chunk(b"data", data)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def call(name, args, fail=False, modern=False):
    params = {"name": name, "arguments": args}
    if modern:
        params["_meta"] = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
    msg = json.dumps(dict(jsonrpc="2.0", id=7, method="tools/call", params=params)) + "\n"
    p = subprocess.run([SERVER, "--offline"], input=msg, text=True, stdout=subprocess.PIPE,
                       check=True, timeout=10)
    reply = json.loads(p.stdout)
    assert reply["id"] == 7 and "result" in reply, reply.get("error")
    r = reply["result"]
    if modern:
        assert r["resultType"] == "complete"
    text = r["content"][0]["text"]
    assert r["isError"] == fail, text[:400]
    if fail:
        assert "structuredContent" not in r and len(r["content"]) == 1
        return text
    data = r["structuredContent"]
    assert json.loads(text) == data
    if name == "fl_analyze_audio":
        assert len(r["content"]) == 1
        return data
    assert len(r["content"]) == 2
    media = r["content"][1]
    assert media["type"] == "audio" and media["mimeType"] == "audio/wav"
    raw = base64.b64decode(media["data"], validate=True)
    assert raw[:4] == b"RIFF" and struct.unpack_from("<I", raw, 4)[0] == len(raw)-8
    with wave.open(io.BytesIO(raw)) as f:
        assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (24000, 2, data["audio"]["channels"])
        assert 0 < f.getnframes() <= 8*24000
        assert abs(f.getnframes()/24000 - data["audio"]["preview_seconds"]) < 0.000001
        frames = f.readframes(f.getnframes())
        assert len(frames) == f.getnframes()*f.getnchannels()*2
    return data, frames


class AudioTools(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.src = self.root / "Écouté 🎵.wav"
        self.dst = self.root / "clip.wav"
        self.args = dict(wav=str(self.src))
        self.samples = struct.pack("<hhhh", 16384, 8192, -16384, -8192)*24000
        self.src.write_bytes(riff(1, 16, 2, 48000, self.samples, b"odd"))

    def test_pcm_cut_is_exact_and_stereo(self):
        before = self.src.read_bytes()
        obj, frames = call("fl_listen", dict(self.args, start_seconds=0.125, seconds=0.25,
                                             destination=str(self.dst)), modern=True)
        data = obj["audio"]
        self.assertEqual(data["start_frame"], 6000)
        self.assertEqual((data["frames"], data["sample_rate_hz"]), (12000, 48000))
        self.assertTrue(obj["written"])
        self.assertEqual(obj["destination"], str(self.dst))
        self.assertEqual(len(frames), 6000 * 4)
        self.assertAlmostEqual(data["peak_dbfs"], -6.021, 3)
        self.assertAlmostEqual(data["rms_dbfs"], 10*math.log10((0.25+0.0625)/2), 3)
        self.assertEqual(data["stereo_correlation"], 1)
        self.assertEqual(data["full_scale_samples"], 0)
        self.assertEqual(obj["warnings"], [])
        self.assertEqual(self.src.read_bytes(), before)
        with wave.open(str(self.dst)) as f:
            self.assertEqual(f.readframes(f.getnframes()), self.samples[6000*4:18000*4])

    def test_bar_rounding_and_windows(self):
        rate = 44100
        sr = struct.pack("<h", 2500) * (rate * 24)
        self.src.write_bytes(riff(1, 16, 1, rate, sr))
        for start in [1, 2, 3, 5, 7, 9]:
            args = dict(self.args, tempo_bpm=130, start_bar=start, bars=4, window_bars=1)
            a = call("fl_analyze_audio", args)["audio"]
            first = round((start-1)*rate*240/130)
            last = round((start+3)*rate*240/130)
            self.assertEqual((a["start_frame"], a["frames"]), (first, last-first))
            self.assertEqual([win["bar"] for win in a["windows"]], list(range(start, start+4)))
            self.assertAlmostEqual(sum(win["seconds"] for win in a["windows"]), a["seconds"], places=5)

    def test_preview_cap_never_truncates_saved_range(self):
        rate = 8000
        content = struct.pack("<hhhh", 6000, 3000, -6000, -3000) * (rate*10//2)
        self.src.write_bytes(riff(1, 16, 2, rate, content))
        r, raw = call("fl_listen", dict(self.args, seconds=9.5, destination=str(self.dst)))
        self.assertTrue(r["audio"]["preview_truncated"])
        self.assertEqual(len(raw), 8*24000*4)
        with wave.open(str(self.dst)) as w:
            self.assertEqual(w.getnframes(), int(9.5*rate))
        second, _ = call("fl_listen", dict(self.args, start_seconds=9))
        self.assertFalse(second["audio"]["preview_truncated"])
        self.assertFalse(second["written"])
        self.assertEqual(second["audio"]["seconds"], 1)
        no_range, _ = call("fl_listen", self.args)
        self.assertEqual(no_range["audio"]["seconds"], 8)

    def test_silence_and_clipping(self):
        samples = bytes(24000) + struct.pack("<hh", -32768, 32767)*6000 + bytes(48000)
        self.src.write_bytes(riff(1, 16, 1, 24000, samples))
        r = call("fl_analyze_audio", dict(self.args, window_seconds=.5))
        a = r["audio"]
        self.assertEqual(a["peak_dbfs"], 0)
        self.assertEqual(a["full_scale_samples"], 12000)
        self.assertEqual(a["leading_quiet_seconds"], .5)
        self.assertEqual(a["trailing_quiet_seconds"], 1.0)
        self.assertEqual([w["below_minus_60_dbfs"] for w in a["windows"]], [True, False, True, True])
        self.assertIn("full scale", " ".join(r["warnings"]))
        r, raw = call("fl_listen", dict(self.args, seconds=.5))
        self.assertIsNone(r["audio"]["peak_dbfs"])
        self.assertIsNone(r["audio"]["rms_dbfs"])
        self.assertTrue(r["audio"]["silent"])
        self.assertIn("silence", " ".join(r["warnings"]))
        self.assertEqual(len(raw), 24000)

    def test_float_and_phase(self):
        data = struct.pack("<ffff", 1.125, -1.125, -0.25, 0.25) * 2400
        self.src.write_bytes(riff(3, 32, 2, 48000, data))
        r, _ = call("fl_listen", dict(self.args, destination=str(self.dst)))
        self.assertEqual(r["audio"]["over_full_scale_samples"], 4800)
        self.assertEqual(r["audio"]["stereo_correlation"], -1)
        self.assertIsNone(r["audio"]["mono_rms_dbfs"])
        self.assertEqual(r["audio"]["format"], "float")
        self.assertIn("mono", " ".join(r["warnings"]))
        self.assertIn("exceed", " ".join(r["warnings"]))
        self.assertIn(data, self.dst.read_bytes())
        self.assertEqual(call("fl_analyze_audio", dict(wav=str(self.dst)))["audio"]["frames"], 4800)

    def test_24bit_and_32bit_pcm(self):
        for bits in [24, 32]:
            value = -(1 << (bits-2))
            pcm = value.to_bytes(bits//8, "little", signed=True) * 4801
            self.src.write_bytes(riff(1, bits, 1, 96000, pcm))
            dest = self.root / (str(bits) + ".wav")
            r, raw = call("fl_listen", dict(self.args, destination=str(dest)))
            self.assertEqual(r["audio"]["frames"], 4801)
            self.assertAlmostEqual(r["audio"]["peak_dbfs"], -6.021, 3)
            self.assertAlmostEqual(r["audio"]["max_dc_offset"], .5)
            self.assertIn(pcm, dest.read_bytes())
            self.assertGreater(len(raw), 0)

    def test_unchanged_paths(self):
        source = self.src.read_bytes()
        for option in ["regular", "symlink", "dangling", "hardlink"]:
            dst = self.root / (option + ".wav")
            if option == "regular":
                dst.write_bytes(b"Do not overwrite")
            elif option == "hardlink":
                os.link(self.src, dst)
            else:
                dst.symlink_to(self.src if option == "symlink" else self.dst)
            self.assertIn("exists", call("fl_listen", dict(self.args, destination=str(dst)), True))
        self.assertEqual((self.root / "regular.wav").read_bytes(), b"Do not overwrite")
        self.assertEqual(self.src.read_bytes(), source)
        self.assertFalse(self.dst.exists())
        self.assertFalse(list(self.root.glob(".blood-wav-*")))
        call("fl_listen", dict(wav=str(self.root / "symlink.wav")), True)
        call("fl_listen", dict(self.args, destination=str(self.src)), True)

    def test_invalid_arguments_and_audio(self):
        for diff in [dict(wav="relative.wav"), dict(destination="/tmp/test.flp"), dict(tempo_bpm=0),
                     dict(start_bar=0), dict(bars=1), dict(seconds=0), dict(start_seconds=1),
                     dict(seconds=4), dict(tempo_bpm=130, bars=1, seconds=1), dict(start_seconds=-1),
                     dict(unknown="x"), dict(wav=str(self.src)+"\0.wav")]:
            with self.subTest(diff=diff):
                call("fl_listen", dict(self.args, **diff), True)
        for diff in [dict(window_seconds=0), dict(window_seconds=.2, window_bars=1, tempo_bpm=80),
                     dict(window_bars=1), dict(destination=str(self.dst))]:
            call("fl_analyze_audio", dict(self.args, **diff), True)
        self.src.write_bytes(riff(1,16,1,8000,bytes(16000*3)))
        call("fl_analyze_audio", dict(self.args,window_seconds=0.01), True)
        for blob in [b"short",bytes(65),riff(1,16,1,44100,bytes(51)),riff(1,16,2,24000,bytes(40))[:-1],
                     riff(1,8,1,8000,bytes(800)),riff(1,16,6,44100,bytes(480)),
                     riff(3,32,1,44100,struct.pack("<ff", float("inf"),float("nan")))]:
            self.src.write_bytes(blob)
            call("fl_listen", dict(self.args,destination=str(self.dst)), True)
            self.assertFalse(self.dst.exists())

    def test_offline_never_launches_a_renderer(self):
        args = dict(source=str(self.root/"test.flp"))
        for diff in [dict(pattern=1), dict(pattern_bars=1), dict(repeat=2), dict(include_audio=False),
                     dict(destination=str(self.src)+".flp"), dict(warmup_bars=129)]:
            self.assertNotIn("offline", call("fl_render_audio", dict(args, **diff), True))
        self.assertIn("offline", call("fl_render_audio",args,True))


if __name__ == "__main__":
    unittest.main()
