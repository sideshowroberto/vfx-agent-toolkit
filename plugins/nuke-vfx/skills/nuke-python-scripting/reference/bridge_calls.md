# Bridge calls that are long, large, or change the script

How the MCP bridge behaves under load, read from its source and measured on NukeX 17.0v2
in a GUI session. `scripts/nuke_bridge_call.py` packages the pattern; `scripts/
test_nuke_bridge_call.py` tests it both ways without Nuke (17 checks).

## Contents

What the bridge does - The pattern - A call that changes the script - Budget for a live
session - Comparing two states by pixels

## What the bridge does

| Fact | Measured | What it means |
|---|---|---|
| The fixed bridge (toolkit, 2026-12-30) reads until one JSON object is complete | GUI NukeX 17.1v1 after a restart: 8,192, 8,193, 20,000, 100,000 and 1,000,000 bytes all ran and returned their own padding length; a 9 KB script through the MCP tool ran too | Limit is 16 MB. A half-sent request is answered `Incomplete request ... Nothing was run.` after 10 s. Only a Nuke started after the install has it. |
| OLDER bridge: one request is read with a single `recv(8192)` | a request of 8,192 bytes ran, 8,193 came back `Invalid JSON: Expecting ',' delimiter ... (char 8192)`, 8,600 `Unterminated string starting at ... (char 47)` | The limit is on the whole request AFTER JSON escaping (a newline is 2 bytes, a quote 2). A script over about 7 KB of text is at risk. The error is about transport: nothing ran. |
| GUI commands get 30 s on the main thread | the reply is `runPythonScript was still running in Nuke after 30 s, so its result was not captured`, whatever the client's own timeout | The script was NOT stopped. Its result is lost unless the script wrote it down. Sending it again runs it twice. |
| The call runs on Nuke's main thread | 240 samples through a full-resolution blur held the GUI over 5 minutes; 1,920 through an Inpaint and a retime held it 85 minutes and never returned | The artist cannot work while a call runs, and nothing outside Nuke can stop it. |
| `runPythonScript` returns the variable `result` | the reply is `{"success": true, "result": ...}` | Printed output goes to Nuke's terminal, not to you. |

The MCP tool and a raw socket reach the same bridge. The size limit was measured through a
raw socket; the MCP tool's own envelope was not measured separately.

## The pattern

Put the code in a file, send a few lines that run the file, have the run write its result
to a file, and wait for that file.

```bash
python scripts/nuke_bridge_call.py my_step.py --params my_step_params.json --wait 300
```

```python
from nuke_bridge_call import call
out = call("my_step.py", params={"frame": 1001}, wait=300)
# out["status"]: ok | error | no_result | not_sent | not_run ; out["result"] ; out["error"]
```

The script file sets `result`; every key of the params JSON is a global in it; a traceback
names the file and line. An old result file is deleted before the send, and the request
goes out once.

| status | meaning | do |
|---|---|---|
| `ok` / `error` | the script finished / raised | use `result` / read the traceback |
| `no_result` | no result file within the wait | the script may still be running: do NOT send again; wait, then read back what Nuke holds |
| `not_sent` / `not_run` | no bridge / the bridge refused the request | nothing ran; fix and send |

Through the MCP tool alone, the same idea in four lines (write the result yourself for
anything that may pass 30 s):

```python
import json
ns = {"__file__": path}
exec(compile(open(path).read(), path, "exec"), ns)
result = ns.get("result")
```

## A call that changes the script

- **Run-once guard first.** The script starts by looking for something that exists only
  after its first run (a hidden id from `node-graph-style`: `if gs.find("step2.done"):
  raise ...`) and raises having changed nothing. A guard is what makes "still running" and
  a lost reply safe.
- **One step, one undo group:** `nuke.Undo.begin("what this step does")`, `nuke.Undo.end()`,
  and `nuke.Undo.cancel()` in the `except` so a failed step leaves nothing half done. The
  artist can then step back through your work by name.
- **Check before, change after.** Do every precondition test (room, names, inputs) before
  the first change, and raise with "nothing changed" in the message.
- **Read back in a LATER call.** Labels, colours and sizes are worked out when Nuke is idle.
- Restore the artist's selection; never save their script unless asked.

## Budget for a live session

1. Time ONE unit of the heaviest thing (one `sample()` of the last node) before a loop.
   Multiply. Refuse a plan over 60 s; keep each call under 30 s.
2. Read-backs: knobs, bbox, format, wiring first - they cost nothing. Pixels only where a
   pixel is the question, at most about 6 points on one frame, upstream of heavy nodes
   (Inpaint, Kronos, ML nodes, contact sheets) where possible.
3. Write partial results to disk as they come, not once at the end.
4. Before anything that could run long, check that the autosave beside the script
   (`<script>.nk.autosave`) is newer than your last change, or wait for it. When a frozen
   session had to be ended, the autosave held everything except the step applied a minute
   before.
5. Exhaustive checks go to a separate headless Nuke (`-t --safe`) on an exported snippet,
   never to the open session.

## Comparing two states by pixels

- `sample()` is not repeatable across cache states when GPU nodes (Kronos, ML upscale) sit
  upstream: the SAME unchanged graph sampled minutes apart differed at 30 of 45 points, up
  to 2.4e-4. Numbers recorded earlier prove nothing about a later state.
- Compare inside ONE call: sample, undo your steps (check the undo stack top is yours),
  sample, redo, sample again; then read the graph back.
- Pick points where a wrong result would show (inside the area the nodes change; output
  differs from input there). 15 grid points across a frame missed all six small patches.
- Point samples for equality, never box averages: a mean over 83,000 pixels read 0 for a
  difference that existed.
- A stable, tiny, one-channel difference (5.3e-7, red only) was evaluation order, not the
  change: point-sampling every node in both states found no first node that differed.
  Bisect before naming a cause, and report the number.
- Cheaper and stronger when the change is layout or naming: prove no knob and no wiring
  changed (`node-graph-style`: `gs.record` / `gs.compare`, or `nk_knob_diff.py` on two
  saved files). Identical knobs and wiring mean an identical picture, with no rendering.
- A knob digest must read every knob: `node.writeKnobs(nuke.WRITE_ALL | nuke.TO_SCRIPT)`.
  With `nuke.WRITE_NON_DEFAULT_ONLY` the Node-tab knobs (label, disable, hide_input,
  tile_color) are left out, and a digest built on it read "unchanged" after a label edit.
