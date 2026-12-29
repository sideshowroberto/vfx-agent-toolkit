"""Two-way test of how the bridge server reads requests.

    nuke -t --safe tests/test_request_read.py            (real runPythonScript, headless)
    python tests/test_request_read.py                    (no Nuke: a stand-in runs the scripts)
    ... test_request_read.py path/to/other/nuke_bridge_server.py   (test another copy)

The server source is loaded with its auto-start line removed and started on a
free port, so the default bridge port (8765) is never bound and a Nuke that is
already running is not disturbed. Exit code 0 = every check passed.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE_DIR = os.path.dirname(HERE)
AUTOSTART = "\nstart_nuke_bridge_server()\n"


def load_server(source_path):
    """The server module, not started. Returns (module, in_nuke)."""
    in_nuke = True
    try:
        import nuke  # noqa: F401
    except ImportError:
        in_nuke = False
        stub = types.ModuleType("nuke")
        stub.GUI = False
        sys.modules["nuke"] = stub
        sys.modules["nukescripts"] = types.ModuleType("nukescripts")
    with open(source_path, encoding="utf-8") as handle:
        source = handle.read()
    if source.count(AUTOSTART) != 1:
        raise RuntimeError("auto-start line not found exactly once in %s" % source_path)
    source = source.replace(AUTOSTART, "\n")
    sys.path.insert(0, os.path.dirname(os.path.abspath(source_path)))
    module = types.ModuleType("bridge_server_under_test")
    module.__file__ = source_path
    exec(compile(source, source_path, "exec"), module.__dict__)
    if not in_nuke:
        def run_script(args):
            scope = {}
            exec(args["script"], scope)
            return {"success": True, "result": scope.get("result")}
        module.COMMAND_MAP = dict(module.COMMAND_MAP, runPythonScript=run_script)
    return module, in_nuke


def request(script):
    return json.dumps({"type": "runPythonScript", "args": {"script": script}}).encode("utf-8")


def sized_request(total):
    """A request of exactly `total` bytes whose script returns the length of its padding."""
    fixed = len(request("s = ''\nresult = len(s)"))
    pad = total - fixed
    data = request("s = '%s'\nresult = len(s)" % ("x" * pad))
    assert len(data) == total, (len(data), total)
    return data, pad


def exchange(port, chunks, pause=0.0, replies=1, half_close=False, timeout=15.0, then=None):
    """Send chunks on one connection, collect `replies` JSON replies. Returns (list, seconds).

    then: more bytes to send after the first replies arrived, expecting one more reply.
    """
    start = time.time()
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    decoder = json.JSONDecoder()
    got, text = [], ""

    def read(count):
        nonlocal text
        while len(got) < count:
            text = text.lstrip()
            if text:
                try:
                    value, end = decoder.raw_decode(text)
                    got.append(value)
                    text = text[end:]
                    continue
                except ValueError:
                    pass
            try:
                chunk = sock.recv(1 << 20)
            except (socket.timeout, OSError):
                got.append({"no_reply": "timed out or reset"})
                return
            if not chunk:
                got.append({"no_reply": "closed"})
                return
            text += chunk.decode("utf-8", "replace")

    try:
        for index, chunk in enumerate(chunks):
            if index and pause:
                time.sleep(pause)
            try:
                sock.sendall(chunk)
            except OSError:
                break
        if half_close:
            sock.shutdown(socket.SHUT_WR)
        read(replies)
        seconds = time.time() - start
        if then is not None:
            sock.sendall(then)
            read(replies + 1)
    finally:
        sock.close()
    return got, seconds


def main(argv):
    source = argv[0] if argv else os.path.join(BRIDGE_DIR, "nuke_bridge_server.py")
    module, in_nuke = load_server(source)
    module.REQUEST_IDLE_TIMEOUT = 1.0            # keep the half-sent cases quick
    module.MAX_REQUEST_BYTES = 2 * 1024 * 1024
    server = module.NukeBridgeServer(port=0)
    server.daemon = True
    server.start()
    deadline = time.time() + 5
    while not server.running and time.time() < deadline:
        time.sleep(0.05)
    port = server.server.getsockname()[1]
    server.port = port
    print("testing %s on port %d (%s)" % (source, port, "inside Nuke" if in_nuke else "stand-in runner"))
    assert port != 8765

    work = tempfile.mkdtemp(prefix="bridge_read_")
    marker = os.path.join(work, "ran.txt").replace("\\", "/")
    results = []

    def check(name, ok, detail=None):
        results.append((name, bool(ok)))
        print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, "" if detail is None else str(detail)[:150]))

    def result_of(reply):
        return reply.get("result") if isinstance(reply, dict) else None

    def error_of(reply):
        return str(reply.get("error", "")) if isinstance(reply, dict) else ""

    ok_request = request("result = 6 * 7")
    try:
        # sizes: under, at and over one old read; large
        got, _ = exchange(port, [ok_request])
        check("small_request", result_of(got[0]) == 42 and ("success" not in got[0] or got[0]["success"] is True), got[0])
        for name, total in (("exactly_8192_bytes", 8192), ("one_over_8193_bytes", 8193),
                            ("100_kb", 100 * 1024), ("one_mb", 1024 * 1024)):
            data, pad = sized_request(total)
            got, _ = exchange(port, [data])
            check(name, result_of(got[0]) == pad, error_of(got[0]) or result_of(got[0]))

        # framing
        first, second = request("result = 1"), request("result = 2")
        got, _ = exchange(port, [first + second], replies=2)
        check("two_requests_in_one_send", [result_of(r) for r in got] == [1, 2], got)
        got, _ = exchange(port, [first + b"\n  " + second + b"\n"], replies=2)
        check("whitespace_between_requests", [result_of(r) for r in got] == [1, 2], got)
        data, pad = sized_request(20000)
        got, _ = exchange(port, [data[:9000], data[9000:]], pause=0.5)
        check("split_across_two_sends", result_of(got[0]) == pad, error_of(got[0]) or result_of(got[0]))
        tricky = request(r'result = "a}b{c\"d\\e"')
        got, _ = exchange(port, [tricky[i:i + 1] for i in range(len(tricky))])
        check("byte_by_byte_braces_quotes_escapes", result_of(got[0]) == 'a}b{c"d\\e', got[0])
        tricky = request(r'result = "x\\"')
        got, _ = exchange(port, [tricky[i:i + 1] for i in range(len(tricky))])
        check("byte_by_byte_string_ends_in_backslash", result_of(got[0]) == "x\\", got[0])
        accent = json.dumps({"type": "runPythonScript", "args": {"script": "result = len('\u00e9\u00e9')"}},
                            ensure_ascii=False).encode("utf-8")
        cut = accent.index(b"\xc3\xa9") + 1      # between the two bytes of one character
        got, _ = exchange(port, [accent[:cut], accent[cut:]], pause=0.3)
        check("split_inside_a_utf8_character", result_of(got[0]) == 2, got[0])

        # requests that must not run
        partial = request("open(%r, 'w').write('x')\nresult = 'ran'" % marker)[:-25]
        got, _ = exchange(port, [partial], half_close=True)
        check("cut_request_then_close", "Incomplete request" in error_of(got[0]) and not os.path.exists(marker), got[0])
        got, seconds = exchange(port, [partial], then=ok_request)
        check("cut_request_then_silence", "Incomplete request" in error_of(got[0]) and not os.path.exists(marker)
              and 0.8 <= seconds <= 5, "%s after %.1f s" % (got[0], seconds))
        check("connection_usable_after_cut_request", len(got) == 2 and result_of(got[1]) == 42, got[1:])
        got, _ = exchange(port, [b'{"type": runPythonScript}'], then=ok_request)
        check("malformed_object", "Invalid JSON" in error_of(got[0]), got[0])
        check("connection_usable_after_malformed", len(got) == 2 and result_of(got[1]) == 42, got[1:])
        got, _ = exchange(port, [b"hello bridge"])
        check("not_an_object", "Invalid JSON" in error_of(got[0]), got[0])
        got, _ = exchange(port, [json.dumps({"type": "noSuchCommand", "args": {}}).encode("utf-8")])
        check("unknown_command", "Unknown command type" in error_of(got[0]), got[0])
        huge, _ = sized_request(module.MAX_REQUEST_BYTES + 600000)
        got, _ = exchange(port, [huge[:-10]])
        check("over_the_size_limit", "Request too large" in error_of(got[0]), got[0])
        got, _ = exchange(port, [ok_request])
        check("server_alive_after_all_that", result_of(got[0]) == 42, got[0])
    finally:
        server.stop()
        shutil.rmtree(work, ignore_errors=True)
    failed = [name for name, ok in results if not ok]
    print("RESULT passed=%d failed=%d %s" % (len(results) - len(failed), len(failed), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main([a for a in sys.argv[1:] if a.endswith(".py")]))
