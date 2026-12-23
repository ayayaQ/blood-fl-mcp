# name=Blood FL MCP
# supportedDevices=Blood FL MCP
# version=1.3
"""Local FL Studio controller. Only accepts the Blood FL MCP SysEx format."""
import json
import time
import device
import blood_fl_actions as actions

REQUEST = b"\xf0\x7dBF1Q"
RESPONSE = b"\xf0\x7dBF1R"
END = b"\xf7"
CHUNK = 192
_pending = b""
_tag = None
_next = 0
_loading = False


def _reset():
    global _pending, _tag, _next
    _pending, _tag, _next = b"", None, 0


def OnInit():
    global _loading
    _loading = False
    actions.mix.reset_session()
    actions.controls.invalidate()
    _reset()
    print("Blood FL MCP 0.5.0 ready. Paired MIDI output:", bool(device.isAssigned()))


def OnRefresh(flags):
    actions.controls.invalidate(flags)


def OnProjectLoad(status):
    global _loading
    _loading = status == 0
    if _loading:
        actions.mix.reset_session()
    _reset()


def _reply(line):
    try:
        request = json.loads(line.decode("ascii"))
        expires = request["expires"]
        if type(expires) is not int or not 0 < expires - time.time() * 1000 <= 5000:
            raise ValueError("Request expired before FL Studio was ready")
        if _loading:
            raise ValueError("Wait for the project to finish loading")
        data = actions.call(request["name"], request["arguments"])
        response = json.dumps({"ok": True, "data": data}, allow_nan=False,
                              ensure_ascii=True, separators=(",", ":"))
        if len(response) > 65535:
            raise ValueError("Response too large. Request a smaller page")
    except Exception as exc:
        response = json.dumps({"ok": False, "error": str(exc)[:500] or type(exc).__name__})
    return response.encode("ascii")


def _send(tag, payload):
    for seq, i in enumerate(range(0, len(payload), CHUNK)):
        frame = RESPONSE + tag + ("%04x" % seq).encode("ascii")
        frame += b"." if i + CHUNK >= len(payload) else b"+"
        device.midiOutSysex(frame + payload[i:i + CHUNK] + END)


def OnSysEx(event):
    global _pending, _tag, _next
    packet = bytes(event.sysex)
    if not packet.startswith(REQUEST):
        return
    event.handled = True
    if not device.isAssigned() or not 21 <= len(packet) <= 20 + CHUNK:
        return
    if packet[-1:] != END or packet[18:19] not in (b".", b"+"):
        return
    tag = packet[6:14]
    if any(b not in b"0123456789abcdef" for b in packet[6:18]):
        return
    seq = int(packet[14:18], 16)
    if seq == 0:
        _reset()
        _tag = tag
    if tag != _tag or seq != _next:
        return
    _pending += packet[19:-1]
    _next += 1
    if len(_pending) > 32768 or _next > 171:
        _reset()
        return
    if packet[18:19] == b".":
        payload = _pending
        _reset()
        _send(tag, b"ready" if payload == b"?" else _reply(payload))
