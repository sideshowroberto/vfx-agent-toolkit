"""nuke_bridge_call - run a script FILE in the Nuke on the MCP bridge, result through a file.

    python nuke_bridge_call.py my_step.py [--params params.json] [--wait 300]

    from nuke_bridge_call import call
    out = call("my_step.py", params={"frame": 1001}, wait=300)

Why not send the script text itself:
  - A bridge from before the 2026-12-30 fix reads one request with a single
    recv of 8192 bytes. A longer request arrives cut and comes back as
    "Invalid JSON: Unterminated string"; nothing ran. This sends a few lines
    that exec the file, whatever its size, so it works on old and new bridges.
  - In a GUI Nuke the bridge stops waiting after 30 s and answers "still
    running"; the script carries on. Its result then exists nowhere unless the
    script side wrote it down. Here the last act of the run is a result file,
    and this caller waits for that file instead of for the socket.
  - The request is sent ONCE. No status below is a reason to send it again
    without first reading back what Nuke did.

The script file sets a variable named result (JSON types; anything else is
stored as its repr). Every key of the params JSON is a global in the script.

status      meaning                                              exit code
ok          the script finished; out["result"] is its result          0
error       the script raised; out["error"] is the traceback          1
no_result   no result file within --wait. The script may STILL be     2
            running in Nuke. Do not send it again; read back first.
not_sent    could not connect to the bridge; nothing ran              3
not_run     the bridge refused the request; nothing ran               3
"""
import argparse
import json
import os
import socket
import sys
import time

BRIDGE_READ_LIMIT = 8192

BOOT = (
    "import json, os, traceback\n"
    "import nuke\n"
    "_pf = %(params)r\n"
    "_ns = {'__name__': '__bridge__', '__file__': %(script)r, 'nuke': nuke}\n"
    "try:\n"
    "    if _pf:\n"
    "        _ns.update(json.load(open(_pf, encoding='utf-8')))\n"
    "    exec(compile(open(%(script)r, encoding='utf-8').read(), %(script)r, 'exec'), _ns)\n"
    "    _out = {'result': _ns.get('result')}\n"
    "except Exception:\n"
    "    _out = {'error': traceback.format_exc()}\n"
    "with open(%(tmp)r, 'w', encoding='utf-8') as _out_file:\n"
    "    json.dump(_out, _out_file, default=repr)\n"
    "os.replace(%(tmp)r, %(result)r)\n"
    "result = {'result_file': %(result)r, 'raised': 'error' in _out}\n"
)


def _abs(path):
    return os.path.abspath(path).replace("\\", "/")


def _read_reply(sock):
    """The bridge's JSON reply, or {"no_reply": reason} when none came in time."""
    buf = b""
    while True:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            return {"no_reply": "timed out waiting for the bridge"}
        except OSError as err:
            return {"no_reply": "connection error: %s" % err}
        if not chunk:
            return {"no_reply": "bridge closed the connection"}
        buf += chunk
        try:
            return json.loads(buf.decode("utf-8"))
        except ValueError:
            continue


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def call(script, params=None, wait=300, host="127.0.0.1", port=8765,
         result_file=None, reply_timeout=45.0):
    """Run script (a file path) in Nuke once. Returns a dict with "status" (see module doc).

    params: a dict (written beside the script) or the path of a JSON file.
    wait: seconds to wait for the result file, counted from the send.
    """
    script = _abs(script)
    if not os.path.isfile(script):
        raise IOError("no such script: %s" % script)
    result_file = _abs(result_file or script + ".result.json")
    params_file = ""
    if isinstance(params, dict):
        params_file = script + ".params.json"
        with open(params_file, "w", encoding="utf-8") as handle:
            json.dump(params, handle)
    elif params:
        params_file = _abs(params)
        _load(params_file)                      # fail here, not inside Nuke
    tmp = result_file + ".tmp"
    for stale in (result_file, tmp):            # an old answer must never be read as this one
        if os.path.exists(stale):
            os.remove(stale)
    boot = BOOT % {"params": params_file, "script": script, "tmp": tmp, "result": result_file}
    request = json.dumps({"type": "runPythonScript", "args": {"script": boot}}).encode("utf-8")
    if len(request) >= BRIDGE_READ_LIMIT:
        raise ValueError("request is %d bytes, the bridge reads %d: use shorter paths"
                         % (len(request), BRIDGE_READ_LIMIT))
    out = {"status": None, "script": script, "result_file": result_file, "bridge": None}
    try:
        sock = socket.create_connection((host, port), timeout=10)
    except OSError as err:
        out.update(status="not_sent", detail="no bridge on %s:%s (%s); nothing ran" % (host, port, err))
        return out
    start = time.time()
    try:
        sock.sendall(request)
        sock.settimeout(reply_timeout)
        reply = _read_reply(sock)
    finally:
        sock.close()
    out["bridge"] = reply
    text = json.dumps(reply)
    if "Invalid JSON" in text or "Unknown command" in text:
        out.update(status="not_run", detail="the bridge refused the request; nothing ran")
        return out
    # "still running", a socket timeout and a normal reply all end the same way:
    # the result file is the answer.
    answered = "no_reply" not in reply and "still running" not in text
    deadline = start + (min(wait, 5) if answered else wait)
    while True:
        if os.path.exists(result_file):
            got = _load(result_file)
            out.update(got)
            out["status"] = "error" if "error" in got else "ok"
            out["seconds"] = round(time.time() - start, 1)
            return out
        if time.time() >= deadline:
            break
        time.sleep(0.25)
    out["status"] = "no_result"
    out["seconds"] = round(time.time() - start, 1)
    out["detail"] = ("no result file after %s s. The script may still be running in Nuke: "
                     "do not send it again; wait, then read back what it did"
                     % out["seconds"])
    return out


def main(argv):
    parser = argparse.ArgumentParser(description="Run a script file in the Nuke on the MCP bridge.")
    parser.add_argument("script")
    parser.add_argument("--params", help="JSON file; every key becomes a global in the script")
    parser.add_argument("--wait", type=float, default=300, help="seconds to wait for the result file")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--result", help="result file (default: beside the script)")
    args = parser.parse_args(argv)
    out = call(args.script, params=args.params, wait=args.wait, host=args.host,
               port=args.port, result_file=args.result)
    print(json.dumps(out, indent=1))
    return {"ok": 0, "error": 1, "no_result": 2}.get(out["status"], 3)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
