"""Two-way test of nuke_bridge_call.py against a stand-in bridge. No Nuke needed.

    python test_nuke_bridge_call.py

The stand-in copies the two behaviours of the real bridge that matter: one
recv of 8192 bytes per request, and "still running" after a wait limit while
the script carries on. Exit code 0 = every check passed.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nuke_bridge_call as nbc  # noqa: E402

sys.modules.setdefault("nuke", types.ModuleType("nuke"))   # the boot lines import nuke


class FakeBridge(object):
    def __init__(self, limit):
        self.limit = limit
        self.requests = 0
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        thread = threading.Thread(target=self._serve)
        thread.daemon = True
        thread.start()

    def _serve(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            worker = threading.Thread(target=self._handle, args=(client,))
            worker.daemon = True
            worker.start()

    def _handle(self, client):
        while True:                              # as the real bridge: one read per request
            try:
                data = client.recv(8192)
            except OSError:
                break
            if not data:
                break
            self.requests += 1
            try:
                command = json.loads(data.decode("utf-8"))
            except ValueError as err:
                self._send(client, {"error": "Invalid JSON: %s" % err})
                continue
            self._send(client, self._run(command))
        client.close()

    def _run(self, command):
        holder, done = [{}], threading.Event()

        def run():
            scope = {}
            try:
                exec(command["args"]["script"], scope)
                holder[0] = {"result": scope.get("result")}
            except Exception as err:             # noqa: BLE001
                holder[0] = {"error": "Error executing runPythonScript: %s" % err}
            done.set()

        job = threading.Thread(target=run)
        job.daemon = True
        job.start()
        if done.wait(self.limit):
            return holder[0]
        return {"error": "runPythonScript was still running in Nuke after %s s, "
                         "so its result was not captured." % self.limit}

    @staticmethod
    def _send(client, reply):
        try:
            client.sendall(json.dumps(reply, default=repr).encode("utf-8"))
        except OSError:
            pass


def main():
    work = tempfile.mkdtemp(prefix="nbc_test_")
    results = []

    def check(name, ok, detail=None):
        results.append((name, bool(ok)))
        print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, detail))

    def script(name, text):
        path = os.path.join(work, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return path

    counter = os.path.join(work, "runs.txt").replace("\\", "/")
    count_line = "open(%r, 'a').write('x')\n" % counter

    def runs():
        return len(open(counter).read()) if os.path.exists(counter) else 0

    bridge = FakeBridge(limit=1.0)
    try:
        # 1 short script, result and params
        out = nbc.call(script("short.py", "result = {'sum': a + b, 'who': __name__}\n"),
                       params={"a": 2, "b": 3}, port=bridge.port, wait=10)
        check("short_ok", out["status"] == "ok" and out["result"] == {"sum": 5, "who": "__bridge__"}, out.get("status"))

        # 2 a script that raises: traceback names the file
        out = nbc.call(script("boom.py", "x = 1\nraise ValueError('known bad')\n"), port=bridge.port, wait=10)
        check("error_reported", out["status"] == "error" and "known bad" in out["error"]
              and "boom.py" in out["error"], out.get("status"))

        # 3 a script longer than the bridge can read: raw send is cut, call() works
        big = "# " + "x" * 9000 + "\nresult = 'big ran'\n"
        raw = json.dumps({"type": "runPythonScript", "args": {"script": big}}).encode("utf-8")
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
        sock.sendall(raw)
        reply = sock.recv(65536).decode("utf-8")
        sock.close()
        check("raw_9kb_is_cut", "Invalid JSON" in reply, reply[:60])
        out = nbc.call(script("big.py", big), port=bridge.port, wait=10)
        check("file_9kb_runs", out["status"] == "ok" and out["result"] == "big ran", out.get("status"))

        # 4 slower than the bridge's wait: "still running", result still arrives, ran once
        slow = "import time\n" + count_line + "time.sleep(2.5)\nresult = 'slow done'\n"
        before = bridge.requests
        out = nbc.call(script("slow.py", slow), port=bridge.port, wait=15)
        check("slow_result_arrives", out["status"] == "ok" and out["result"] == "slow done"
              and "still running" in json.dumps(out["bridge"]), "%s %s" % (out.get("status"), out.get("seconds")))
        check("slow_sent_once", bridge.requests - before == 1 and runs() == 1, "runs=%d" % runs())

        # 5 socket gives up before the bridge answers: same outcome
        patient = FakeBridge(limit=30)
        out = nbc.call(script("slow2.py", "import time\ntime.sleep(1.5)\nresult = 7\n"),
                       port=patient.port, wait=15, reply_timeout=0.4)
        check("socket_timeout_result_arrives", out["status"] == "ok" and out["result"] == 7
              and "no_reply" in out["bridge"], out.get("status"))

        # 6 wait runs out: no_result, not sent again, an old answer is not returned
        longer = script("longer.py", "import time\n" + count_line + "time.sleep(4)\nresult = 'late'\n")
        with open(longer + ".result.json", "w") as handle:
            json.dump({"result": "STALE"}, handle)
        before, before_runs = bridge.requests, runs()
        out = nbc.call(longer, port=bridge.port, wait=2)
        check("wait_out_is_no_result", out["status"] == "no_result" and "result" not in out, str(out.get("status")))
        check("wait_out_sent_once", bridge.requests - before == 1, "requests=%d" % (bridge.requests - before))
        time.sleep(3.5)
        late = json.load(open(longer + ".result.json"))
        check("late_result_on_disk", late == {"result": "late"} and runs() == before_runs + 1, str(late))

        # 7 no bridge at all
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        dead_port = free.getsockname()[1]
        free.close()
        out = nbc.call(script("never.py", count_line), port=dead_port, wait=3)
        check("no_bridge_not_sent", out["status"] == "not_sent" and runs() == before_runs + 1, out.get("status"))

        # 8 a result that is not JSON, a script with no result, a bad params file
        out = nbc.call(script("obj.py", "result = {'s': set([1])}\n"), port=bridge.port, wait=10)
        check("non_json_result_as_repr", out["status"] == "ok" and out["result"] == {"s": "{1}"}, str(out.get("result")))
        out = nbc.call(script("none.py", "y = 1\n"), port=bridge.port, wait=10)
        check("no_result_var_is_none", out["status"] == "ok" and out["result"] is None, out.get("status"))
        bad = script("bad.json", "{not json")
        try:
            nbc.call(script("p.py", "result = 1\n"), params=bad, port=bridge.port, wait=5)
            check("bad_params_raise_before_send", False)
        except ValueError:
            check("bad_params_raise_before_send", True)

        # 9 exit codes of the command line
        check("cli_exit_ok", nbc.main([script("cli.py", "result = 1\n"), "--port", str(bridge.port)]) == 0)
        check("cli_exit_error", nbc.main([script("cli2.py", "1/0\n"), "--port", str(bridge.port)]) == 1)
        check("cli_exit_not_sent", nbc.main([script("cli3.py", "result = 1\n"), "--port", str(dead_port)]) == 3)
    finally:
        bridge.server.close()
        shutil.rmtree(work, ignore_errors=True)
    failed = [name for name, ok in results if not ok]
    print("RESULT passed=%d failed=%d %s" % (len(results) - len(failed), len(failed), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
