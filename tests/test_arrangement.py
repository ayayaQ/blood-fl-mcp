#!/usr/bin/env python3
"""Black-box, offline song tests. No FL Studio installation or personal FLP needed."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER = os.environ.get("FL_MCP_TEST_SERVER", ROOT / "bin" / "blood-fl-mcp")
EXAMPLE = ROOT / "examples" / "demo.score.json"
PREVIEW = "fl_preview_arrangement"
WRITE = "fl_write_arrangement"
PROJECT = "fl_project"


def variable_size(n):
    data = bytearray()
    while n >= 128:
        data.append(128 | (n & 127))
        n >>= 7
    return data + bytes([n])


def event(code, payload):
    prefix = bytes([code]) if code < 256 else b"\xac" + struct.pack("<I", code)
    if type(payload) is int:
        return prefix + payload.to_bytes(1 << (code // 64), "little")
    if type(payload) is str:
        payload = (payload + "\0").encode("utf-16-le")
    return prefix + variable_size(len(payload)) + payload


PLUGIN = event(213, bytes(range(256)) * 75)
EXTENDED = event(0xC0000101, "Preserve me")
SEED_NOTE = event(224, struct.pack("<IHHIHH8B", 0, 16384, 0, 0, 60, 0, 120, 0, 0, 64, 64, 100, 128, 128))
OLD_ARR = (event(99, 0) + event(241, "Original") + event(36, 0) + event(233, b"")
           + event(238, bytes(70)) + event(43, 0) + event(242, bytes(28)))


def fixture(ppq=96, version=b"26.2.3.5744\0", numerator=4, suffix=b""):
    # Sparse file IDs deliberately differ from the six visible instruments.
    channels = [0, 1, 2, 3, 4, 5, 12, 18]
    data = (event(199, version) + event(169, 15) + event(9, 0) + event(156, 130000)
            + event(17, numerator) + event(18, 4) + event(67, 1) + event(216, b"")
            + event(65, 1) + SEED_NOTE)
    for ch in channels:
        kind = 4 if ch == 18 else (2 if ch >= 4 else 0)
        data += event(64, ch) + event(21, kind)
        if kind == 2:
            data += event(201, "Generator")
        data += event(203, "Keys" if ch == 12 else f"Ch {ch}")
    data += PLUGIN + EXTENDED + OLD_ARR + event(100, 0) + suffix
    return b"FLhd" + struct.pack("<IHHH", 6, 0, len(channels), ppq) + b"FLdt" + struct.pack("<I", len(data)) + data


def call(name, arguments, failure=False):
    # A new process for every call ensures a preview can be checked across sessions.
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": name, "arguments": arguments}}
    p = subprocess.run([SERVER, "--offline"], input=json.dumps(req) + "\n", text=True,
                       stdout=subprocess.PIPE, timeout=15, check=True)
    reply = json.loads(p.stdout)
    assert reply["id"] == 1 and "result" in reply, reply
    r = reply["result"]
    body = r["content"][0]["text"]
    assert r["isError"] == failure, (name, body[:350])
    if failure:
        assert body and "structuredContent" not in r
        return body
    assert r["structuredContent"] == json.loads(body)
    return r["structuredContent"]


class Arrangement(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.src = self.root / "Original 🎧.flp"
        self.dst = self.root / "New song.flp"
        self.src.write_bytes(fixture())
        self.clip = dict(pattern=2, bar=1, track=3, bars=2, repeat=2)
        self.notes = [[12, 0, 65, 83, 3.5], [12, 0, 68, 75, 3.5], [0, 4, 60, 91, 0], [12, 7.5, 72, 76, 1.25]]
        self.args = dict(source=str(self.src), name="Château 🎹", tempo_bpm=104.375,
                         patterns=[dict(pattern=2, name="Piano", notes=self.notes, color="#44aaBB")],
                         tracks=[dict(track=3, name="Lead", color="#4981C1")],
                         clips=[self.clip, dict(pattern=1, bar=3, track=2, bars=1, repeat=2)],
                         sections=[dict(bar=1, name="Start"), dict(bar=3, name="B")])

    def write_args(self, args):
        preview = call(PREVIEW, args)
        self.assertFalse(preview["written"])
        self.assertRegex(preview["preview_id"], "^[0-9a-f]{64}$")
        return dict(args, destination=str(self.dst), preview_id=preview["preview_id"])

    def test_native_roundtrip(self):
        self.src.write_bytes(fixture(ppq=192))
        orig = call(PROJECT, dict(source=str(self.src), pattern=1))
        self.assertEqual(orig["notes"], [[0, 0, 60, 100, 0]])
        self.assertEqual(orig["channels"][-2], dict(channel=12, type=2, name="Keys", plugin="Generator", pitch_range_semitones=None))
        self.assertFalse(orig["song_mode"])
        write = self.write_args(self.args)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        result = call(WRITE, write)
        self.assertTrue(result["written"])
        self.assertEqual(result["new_patterns"], [2])
        self.assertEqual(self.src.read_bytes(), fixture(ppq=192))
        data = self.dst.read_bytes()
        self.assertEqual(len(data) - 22, struct.unpack_from("<I", data, 18)[0])
        for preserved in [PLUGIN, EXTENDED, OLD_ARR, SEED_NOTE]:
            self.assertIn(preserved, data)
        # Test native offsets independently of the reader.
        self.assertIn(struct.pack("<IHHIHH", 360, 16384, 12, 60, 72, 0), data)
        self.assertIn(struct.pack("<IHHIH", 1536, 20480, 20482, 1536, 497), data)
        self.assertIn(event(150, 0xBBAA44), data)
        read = call(PROJECT, dict(source=str(self.dst), pattern=2))
        self.assertEqual(read["notes"], self.notes)
        self.assertEqual(read["arrangement"], self.args["name"])
        self.assertEqual(read["tracks"], [dict(track=3, name="Lead")])
        self.assertEqual(read["arrangement_count"], 2)
        self.assertTrue(read["song_mode"])
        self.assertEqual(read["tempo_bpm"], 104.375)
        self.assertEqual(read["bars_4_4"], 4)
        self.assertAlmostEqual(read["seconds_at_initial_tempo"], 960 / 104.375)
        self.assertEqual([m["bar"] for m in read["sections"]], [1, 3])
        self.assertEqual([c["bar"] for c in read["clips"]], [1, 3, 3, 4])
        page = call(PROJECT, dict(source=str(self.dst), pattern=2, start=1, limit=2))
        self.assertEqual(page["notes"], self.notes[1:3])
        self.assertEqual(page["clips"], read["clips"][1:3])
        # Build a third arrangement from the finished second one.
        variant = dict(source=str(self.dst), name="Encore", clips=[self.clip])
        encore = call(PREVIEW, variant)
        self.assertEqual((encore["arrangement_count"], encore["new_patterns"]), (3, []))
        self.assertEqual(encore["tempo_bpm"], 104.375)

    def test_split_and_transpose(self):
        # The expressive fields outside the compact five-number format must survive.
        keys = struct.pack("<IHHIHH8B", 11, 16384, 12, 64, 69, 0, 126, 0, 3, 64, 55, 93, 90, 85)
        blob = fixture().replace(SEED_NOTE, event(224, SEED_NOTE[2:] + keys))
        self.src.write_bytes(blob[:18] + struct.pack("<I", len(blob) - 22) + blob[22:])
        part = dict(pattern=2, name="Keys only", from_pattern=1, channels=[12])
        args = dict(self.args, patterns=[part, dict(part, pattern=3, transpose=-12),
                                        dict(pattern=4, name="All", from_pattern=1)],
                    clips=[dict(self.clip, pattern=i, track=i) for i in (2, 3, 4)])
        call(WRITE, self.write_args(args))
        raw = self.dst.read_bytes()
        self.assertIn(event(224, keys), raw)
        self.assertIn(event(224, keys[:12] + bytes([57]) + keys[13:]), raw)
        for p, count in [(1, 2), (2, 1), (3, 1), (4, 2)]:
            notes = call(PROJECT, dict(source=str(self.dst), pattern=p))["notes"]
            self.assertEqual(len(notes), count)
            self.assertEqual(notes[-1][2], 57 if p == 3 else 69)
        for diff in [dict(channels=[1]), dict(channels=[0, 5]), dict(channels=[0, 0]),
                     dict(channels=[]), dict(channels=[18]), dict(notes=self.notes),
                     dict(transpose=25), dict(transpose=1.5), dict(from_pattern=3)]:
            call(PREVIEW, dict(self.args, patterns=[dict(part, **diff)]), True)

    def test_no_replace(self):
        write = self.write_args(self.args)
        for dst in ["regular", "symlink", "hardlink", "dangling"]:
            path = self.root / (dst + ".flp")
            if dst == "regular":
                path.write_bytes(b"Keep")
            elif dst == "hardlink":
                os.link(self.src, path)
            else:
                path.symlink_to(self.src if dst == "symlink" else self.dst)
            self.assertIn("exists", call(WRITE, dict(write, destination=str(path)), True))
        call(WRITE, dict(write, destination=str(self.src)), True)
        call(WRITE, dict(write, destination=str(self.root / "bad.txt")), True)
        call(WRITE, dict(write, destination=str(self.root / "missing" / "nested.flp")), True)
        self.assertEqual(self.src.read_bytes(), fixture())
        self.assertEqual((self.root / "regular.flp").read_bytes(), b"Keep")
        self.assertFalse(list(self.root.glob(".blood-flp-*")))
        self.assertFalse(self.dst.exists())

    def test_stale_changes(self):
        write = self.write_args(self.args)
        for diff in [dict(tempo_bpm=130), dict(name="Revised"), dict(clips=[self.clip]),
                     dict(preview_id="0" * 64)]:
            self.assertIn("stale", call(WRITE, dict(write, **diff), True))
        self.src.write_bytes(fixture(suffix=event(200, "unrelated change")))
        self.assertIn("stale", call(WRITE, write, True))
        self.assertFalse(self.dst.exists())

    def test_invalid_layouts(self):
        for diff in [dict(clips=[]), dict(tempo_bpm=420), dict(name=" "), dict(unknown=True),
                     dict(patterns=[]), dict(patterns=self.args["patterns"] * 2),
                     dict(tracks=self.args["tracks"] * 2), dict(sections=self.args["sections"][::-1]),
                     dict(sections=[dict(bar=5, name="Past end")]), dict(clips=[self.clip] * 2),
                     dict(clips=[dict(self.clip, pattern=1)]), dict(clips=[dict(self.clip, bar=4096)]),
                     dict(clips=[dict(self.clip, pattern=7)]), dict(clips=[dict(self.clip, track=0)]),
                     dict(clips=[dict(self.clip, extra=0)]), dict(clips=[dict(self.clip, repeat=0)]),
                     dict(tracks=[dict(track=2, name="Bad", color="#gg0000")])]:
            with self.subTest(diff=diff):
                call(PREVIEW, dict(self.args, **diff), True)
        for notes in [[[6, 0, 60, 85, 0]], [[18, 0, 60, 85, 0]], [[0, 0.5, 60, 85, 0]],
                      [[0, 0, 60, 0, 1]], [[0, 0, 128, 88, 0]], [[0, 0, 60, 77, -1]],
                      [[0, 0, 60, 97, 0.0001]], [[0, 0, 60, 80, 1]] * 2, [[0, 0, 60, 66]]]:
            with self.subTest(notes=notes):
                call(PREVIEW, dict(self.args, patterns=[dict(pattern=2, name="Invalid", notes=notes)]), True)
        call(PREVIEW, dict(self.args, patterns=[dict(pattern=1, name="Exists", notes=self.notes)]), True)

    def test_invalid_sources(self):
        for content in [b"", bytes(90), fixture()[:-2], fixture(ppq=0), fixture(version=b"25.1\0"),
                        fixture(suffix=b"\xac\x01"), fixture(suffix=b"\xe0\xff\xff\xff\xff\xff"),
                        fixture(suffix=b"\xee\x7f"), fixture(suffix=event(100, 0))]:
            self.src.write_bytes(content)
            call(PROJECT, dict(source=str(self.src)), True)
        self.src.write_bytes(fixture(numerator=3))
        call(PREVIEW, self.args, True)
        link = self.root / "link.flp"
        link.symlink_to(self.src)
        for s in [str(link), "relative.flp", "/tmp/test.txt", str(self.src) + "\0.flp"]:
            call(PROJECT, dict(source=s), True)

    def test_score_file(self):
        score = self.root / "seed.score.json"
        args = dict(source=str(self.src), score_file=str(score))
        inline = {k: v for k, v in self.args.items() if k != "source"}
        score.write_text(json.dumps(inline))
        self.assertEqual(call(PREVIEW, args), call(PREVIEW, self.args))
        write = self.write_args(args)
        score.write_text(json.dumps(dict(inline, tempo_bpm=99)))
        self.assertIn("stale", call(WRITE, write, True))
        self.assertFalse(self.dst.exists())
        call(PREVIEW, dict(self.args, **args), True)
        call(PREVIEW, dict(source=str(self.src)), True)
        for value in [self.args, dict(inline, destination=str(self.dst)), dict(inline, score_file=str(score)),
                      dict(inline, tempo_bpm=1), dict(inline, clips=[]), dict(inline, name=None)]:
            score.write_text(json.dumps(value))
            call(PREVIEW, args, True)
        for invalid in [b"not JSON", b"\xff\xfe", b" " * (1024 * 1024 + 1)]:
            score.write_bytes(invalid)
            call(PREVIEW, args, True)

    def test_full_song_example(self):
        args = dict(source=str(self.src), score_file=str(EXAMPLE))
        full = call(PREVIEW, dict(args, limit=256))
        inline = dict(source=str(self.src), limit=256, **json.loads(EXAMPLE.read_text()))
        self.assertEqual(full, call(PREVIEW, inline))
        self.assertEqual((full["bars_4_4"], full["clip_count"], len(full["tracks"])), (64, 140, 6))
        self.assertEqual((len(full["sections"]), len(full["new_patterns"])), (8, 11))
        self.assertEqual(sum(p["note_count"] for p in full["patterns"] if p["pattern"] > 1), 133)
        first = call(PREVIEW, args)
        self.assertEqual(len(first["clips"]), 128)
        page = call(PREVIEW, dict(args, start=128, limit=22))
        self.assertEqual(first["clips"] + page["clips"], full["clips"])
        self.assertEqual(page["preview_id"], full["preview_id"])
        call(WRITE, dict(args, preview_id=page["preview_id"], destination=str(self.dst)))
        saved = call(PROJECT, dict(source=str(self.dst), limit=256))
        self.assertEqual(saved["clips"], full["clips"])
        self.assertEqual(saved["sections"], full["sections"])


if __name__ == "__main__":
    unittest.main()
