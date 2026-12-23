#!/usr/bin/env python3
"""Standard-library stdio smoke test. --live uses read-only FL Studio tools."""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2026-07-28"
CLIENT = {"name": "blood-fl-test", "version": "1.0"}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--server", default=str(ROOT / "bin" / "blood-fl-mcp"))
    options = parser.parse_args()
    cmd = [options.server] if options.live else [options.server, "--offline"]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    stream = bytearray()
    counter = 0

    def read():
        while b"\n" not in stream:
            if not select.select([proc.stdout], [], [], 10)[0]:
                raise TimeoutError("No reply from MCP server")
            part = os.read(proc.stdout.fileno(), 65536)
            if not part:
                raise EOFError("Server closed stdout")
            stream.extend(part)
        row, _, rest = stream.partition(b"\n")
        stream[:] = rest
        reply = json.loads(row)
        assert reply["jsonrpc"] == "2.0", reply
        return reply

    def rpc(method, params, modern=False):
        nonlocal counter
        counter += 1
        if modern:
            params = dict(params, _meta={"io.modelcontextprotocol/protocolVersion": VERSION,
                                         "io.modelcontextprotocol/clientInfo": CLIENT,
                                         "io.modelcontextprotocol/clientCapabilities": {}})
        msg = encode({"jsonrpc": "2.0", "id": counter, "method": method, "params": params})
        proc.stdin.write(msg[:7])
        proc.stdin.write(msg[7:])
        reply = read()
        assert reply["id"] == counter, reply
        assert "result" in reply, reply
        if modern:
            assert reply["result"]["resultType"] == "complete"
        return reply["result"]

    def tool(name, args=None):
        reply = rpc("tools/call", {"name": name, "arguments": args or {}})
        assert not reply["isError"], reply
        data = reply["structuredContent"]
        assert json.loads(reply["content"][0]["text"]) == data
        return data

    try:
        hello = rpc("initialize", dict(protocolVersion="2025-11-25", capabilities={}, clientInfo=CLIENT))
        assert hello["protocolVersion"] == "2025-11-25"
        proc.stdin.write(encode(dict(jsonrpc="2.0", method="notifications/initialized")))
        assert rpc("ping", {}) == {}
        tools = rpc("tools/list", {})["tools"]
        assert len({t["name"] for t in tools}) == len(tools) >= 54
        assert {"fl_new_project", "fl_dependencies", "fl_find_parameters", "fl_select_preset",
                "fl_parameter_status", "fl_set_parameters"} <= {t["name"] for t in tools}
        assert {"fl_preview_edit","fl_write_edit","fl_audition_edit","fl_library","fl_render_stem",
                "fl_meter_audio","fl_compare_audio","fl_check_masking","fl_saved_mixer","fl_automation",
                "fl_checkpoint","fl_open_project","fl_restore_checkpoint"} <= {t["name"] for t in tools}
        assert {"mix","route","sidechain","clone","automation","duck","notes","clip","humanize",
                "parameter","remove_channel","remove_arrangement"} <= {
            op["op"] for op in tool("fl_edit_guide")["operations"]}
        assert {"fl_mixer","fl_routes","fl_set_route","fl_compare_mix","fl_recall_mix","fl_mix_snapshot","fl_presets","fl_save_project"} <= {t["name"] for t in tools}
        assert all(t["inputSchema"]["additionalProperties"] is False for t in tools)
        assert VERSION in rpc("server/discover", {}, True)["supportedVersions"]
        assert tools == rpc("tools/list", {}, True)["tools"]
        assert tool("fl_rhythm", {"length": 16, "hits": 4})["steps"] == "x..." * 4
        if options.live:
            state = tool("fl_status")
            assert state["connected"]
            assert state["controller_version"] == hello["serverInfo"]["version"]
            timeline = tool("fl_timeline", {"limit": 4})
            assert timeline["mode"] == state["mode"] and timeline["ppq"] > 0
            assert timeline["total_ticks"] == (timeline["last_tick"] or -1) + 1
            assert [t["track"] for t in timeline["tracks"]] == [1, 2, 3, 4]
            tool("fl_patterns")
            rack = tool("fl_channels")
            for row in rack["channels"]:
                if "steps" in row:
                    args = dict(pattern=rack["pattern"], channel=row["channel"])
                    assert tool("fl_steps", args)["steps"] == row["steps"]
                    break
            tool("fl_mixer", {"limit": 16})
            snapshots = tool("fl_mix_snapshots")
            assert snapshots["session_id"] == state["session_id"]
            if state["mixer_inserts"] > 0:
                assert tool("fl_routes", {"track": 1})["track"] == 1
            effects = tool("fl_effects", {"track": 0})["effects"]
            if effects:
                location = {"index": 0, "slot": effects[0]["slot"]}
                page = tool("fl_parameters", location)
                search = tool("fl_find_parameters", dict(location, limit=1))
                assert effects[0]["instance_id"] == page["instance_id"] == search["instance_id"]
            print("Live reads passed at", state["tempo_bpm"], "BPM")
        else:
            proc.stdin.write(b"[\n\xff\n")
            for _ in range(2):
                assert read()["error"]["code"] == -32700
            for _ in range(65):
                proc.stdin.write(b"a" * 4096)
            proc.stdin.write(b"\n")
            assert read()["error"]["code"] == -32600
            assert rpc("ping", {}) == {}
            rejected = rpc("tools/call", {"name": "fl_set_tempo", "arguments": {"bpm": 999}})
            assert rejected["isError"] and "bpm" in rejected["content"][0]["text"]
            offline = rpc("tools/call", {"name": "fl_status"})
            assert offline["isError"] and "offline" in offline["content"][0]["text"]
        print("MCP stdio checks passed for", len(tools), "tools")
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
            raise
        assert proc.returncode == 0


if __name__ == "__main__":
    main()
