---
name: nuke-python-scripting
description: "Traps for scripting Nuke through the MCP bridge - requests cut at 8 KB on older bridges, the 30 s limit, long calls that freeze the session, Roto shapes via nuke.rotopaint, Merge2 on alpha-only channels, sampling per frame, tuple kwargs corrupting nuke.views(), headless -t, version-up. Use before writing nuke Python, scripted Roto, or a bridge read-back."
allowed-tools: Read,Write,Bash
---

# nuke-python-scripting

**Version:** 2.1.1 (2026-12-30: the 8 KB cut is fixed in the bridge, older installs still have it; 2.1.0 2026-12-29: bridge request size, 30 s limit, live-session budget, pixel comparison, knob digest; 2.0.0 staged 2026-11-08, baseline eval nuke-round2)
Every trap below was reproduced on NukeX 17.0v2 through the bridge. Prove each construct by READING BACK pixels or knobs, never by the absence of an error.

## Bridge basics
- `runPythonScript` returns the variable `result`, not printed output. First call of a session: return `nuke.root().name()` and the node count (two GUI Nukes can share port 8765; see reference/api_traps.md).
- **A bridge installed before the 2026-12-30 fix reads one request of at most 8,192 bytes** (8,192 ran, 8,193 came back `Invalid JSON`; counted after JSON escaping). There a longer script arrives cut and NOTHING ran - it is a transport error, do not debug the code. The fixed bridge reads the whole request (1 MB ran in a GUI session; limit 16 MB), but a Nuke that was not restarted, or a machine that has not updated the connector, still has the old one. An `Invalid JSON` reply to a long script means an old bridge: put the code in a file and send a few lines that run it, `scripts/nuke_bridge_call.py step.py` - that works on both.
- **After 30 s in a GUI Nuke the bridge answers "still running" and the script carries on.** Never send it again: the result must come through a file the script writes (the caller does this and waits for the file), and every script that changes the graph starts with a run-once guard and is one named undo group.
- **A call holds the artist's Nuke until it ends, and nothing outside can stop it.** Time one unit of the heaviest work before a loop and keep each call under 30 s; pixels only where a pixel is the question (about 6 points, one frame, upstream of heavy nodes). 1,920 samples through an Inpaint and a retime held a session 85 minutes. Before anything long, check the autosave beside the script is newer than your last change.
- Details, the status table and the budget: reference/bridge_calls.md.
- **Building or extending a graph (more than three nodes): load `node-graph-style` first.** Do not rename nodes to remember them - label them, keep detail in its hidden notes, and find your own nodes by hidden id (`gs.tag` / `gs.find`), not by name.

## Traps that return confident wrong numbers
1. **Sampling a frame**: `nuke.frame(f)` then `node.sample(...)` returned the frame-0 value for every f (0.0, 0.0, 0.0 for a ramp that is 0.2/0.5/0.8). Use `node.sample(chan, x, y, 1, 1, f)` with the frame explicit. `nuke.sample()` takes no frame.
2. **Merge2 with alpha-only channels** (`Achannels`/`Bchannels`/`output` = alpha): `mask` and `in` give 0.0 and `stencil` leaves B (0.8) unchanged where 0.4 is right; `multiply` and `max` are right. Leave the channel set at rgba for mask/stencil/in/out, or multiply. Both arms of the eval followed a spec that asked for alpha-only, reported 0.0 and could not name the cause.
3. **A tuple or list as a node kwarg is parsed as TEXT**: `nuke.nodes.Crop(box=(100,100,400,300))` left the box 0,0,0,0 AND turned `nuke.views()` into `['main', '100,', '400,']`, which later makes `nuke.execute` fail with "multiple views". Set vectors with `node['box'].setValue([...])`; read `nuke.views()` back after any create that passed a knob value as a kwarg. (Repair: `nuke.root()['views'].fromScript('{main ""}')`.) Also seen with `nuke.nodes.Constant(color=[...])`: the colour was stored as garbage text, the bridge call reported success, and only a headless run's log showed the error.
4. **Roto from Python** (`import nuke.rotopaint as rp`) - recipe and traps in reference/roto_from_python.md. The ones that decide the result: key a point (`cp.center.addPositionKey`) BEFORE `shape.append(cp)` (keys added after are lost and the shape is empty/static: alpha 0 at every frame); the first shape appended is drawn LAST, so append remove shapes before keep shapes; subtract is blend id 12 ("minus"), not 11 ("from" flips overlaps back to 1); follow minus with a Clamp (overlapping removes give alpha -1).
5. **Write/Read paths**: forward slashes. **Headless**: `nuke -t --safe`, one token for frame args (`frames=1000:1010`).
6. **`createNode` wires to the selection, `nuke.nodes.X()` does not** (measured: input 0 stays empty even with a node selected). Prefer `nuke.nodes.X()` for graph building.
7. **Re-saving an artist's script** silently changes old nodes: use reference/version_up_method.md and scripts/nk_version_up.py.
8. **`sample()` does not repeat across cache states** when GPU nodes (Kronos, ML upscale) sit upstream: the same unchanged graph, sampled minutes apart, differed at 30 of 45 points by up to 2.4e-4. To compare two states, sample both in ONE call (sample, undo, sample, redo, sample), at points the change actually touches, with point samples - a box average over 83,000 pixels read 0 for a difference that existed. A stable 5.3e-7 difference in one channel was evaluation order, not the change: bisect node by node before naming a cause.
9. **A "did any knob change" digest must use `node.writeKnobs(nuke.WRITE_ALL | nuke.TO_SCRIPT)`.** With `nuke.WRITE_NON_DEFAULT_ONLY` the Node-tab knobs (label, disable, hide_input, tile_color) are left out: a digest built on it read "unchanged" after a label edit and never looked at disable. Test any equality check on a label edit and a disable before trusting it. For layout or naming work this digest plus wiring is the proof, and it renders nothing (`node-graph-style`: `gs.record` / `gs.compare`).

## NukeMCPLogger (optional)
`from nuke_mcp_logger import NukeMCPLogger` (installed in ~/.nuke) wraps results as `{status, logs, errors, stats}`. 0 of 44 valid Opus eval runs imported it; plain `result = {...}` works the same.

## References
reference/api_traps.md, reference/bridge_calls.md, reference/roto_from_python.md, reference/version_up_method.md, scripts/nuke_bridge_call.py (run a script file through the bridge, result by file; test_nuke_bridge_call.py), scripts/nk_version_up.py (append, compose, diff, lint, outputs, reads, verify).
