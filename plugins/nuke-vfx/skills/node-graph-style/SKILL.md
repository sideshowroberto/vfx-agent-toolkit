---
name: node-graph-style
description: "House style for node graphs an agent builds in Nuke, so another compositor can read the script - default node names, labels, a vertical B spine, left-to-right CG pass breakouts, labelled branch Dots, palette backdrops, and agent detail kept in hidden knobs. Use when building, extending or tidying a Nuke graph by script, before handing a .nk to an artist."
when_to_use: Triggers on "build a comp", "add this to my script", "tidy the graph", "lay out the nodes", "node graph", "backdrop", "label the nodes", "hand the script over", "restyle this script", "lay out the rest of the script", or any Nuke Python that creates more than three nodes.
metadata:
  version: 0.2.0
  updated: 2026-12-29
  scope: Nuke (Houdini and ComfyUI references to follow)
---

# node-graph-style

A graph is read far more often than it is built, and mostly by someone who did not build it.
The helper does the layout arithmetic; the rules below are what it cannot decide for you.

```python
import sys; sys.path.insert(0, r"<skill-dir>/scripts")
import graph_style as gs
```

**Do not read `graph_style.py` or the reference builder before you build.** The call table
below is the whole public API with every default and return value, and the example under it
is a complete build. In the eval 6 of 9 runs read all of the helper first and paid for it.

## Hard rules (read first)

1. **Never rename a node to remember what it is.** Names stay `Grade3`, `Merge12`. What the node
   is FOR goes in its label (`gs.label`). Exceptions the artist approved: Camera, Axis, NoOp,
   Group (also LiveGroup, Precomp, Write, Light, Scene) may carry a name, class first where it
   helps (`Camera_shot`). A renamed Grade called `SelectGen` tells the next artist nothing about
   what kind of node it is, and expressions and labels that quote the old name go stale.
2. **Find your own nodes by hidden id, not by name.** `gs.tag(node, "comp.cg_over")` when you
   make it, `gs.find("comp.cg_over")` later. `find` returns a LIST: an artist who copies the node
   copies the id (measured), so decide which one you mean.
3. **Detail for the agent goes in hidden notes, never in names and never in a visible tab.**
   `gs.set_note(node, {"why": ..., "source": ...})` / `gs.get_note(node)`. The Properties panel
   shows no extra tab (measured: tabs read `Keyer, Node`). Only use the helper: a hidden knob
   added on its own puts a visible "User" tab on the node.
4. **Never call autoplace** (`nuke.autoplace`, `autoplace_all`, `autoplaceSnap`) and never move
   or rename nodes that were already in an artist's script. New work goes in its own block,
   placed beside what it feeds. The one exception is a **Viewer**: it is not part of the tree,
   so never push a block away to get round one (two eval runs left a long empty pipe doing
   that). Build where the block belongs, then `gs.move_viewers_clear(mine)`. When the artist
   ASKS for an existing block or script to be restyled, that request is the go-ahead to move
   nodes - follow **Restyling an existing script** below; still no autoplace, and the
   artist's own names and labels stay as they are.
5. **Vertical spine.** The plate runs top to bottom on one column (B inputs). Every other source
   is a branch to the LEFT that comes in sideways on the A input through one elbow Dot
   (`gs.join`). The exception the artist asked for: **CG pass breakouts run left to right**
   (`gs.pass_breakout`).
6. **Every pipe is vertical or horizontal** and none flows upward. Dots make the corners.
7. **Label, then place.** A label changes the tile height (80x18 plain, +12 px per line), and
   positions are node CENTRES, so a node placed before its label was set sits off the line.
8. **Plain labels must not hold `[` or `$`.** Nuke runs label text through TCL when it draws it.
   `gs.label` raises on them; pass `tcl=True` only for a deliberate expression (`[value in1]`).
9. **Look at it before you call it done.** `gs.lint()` returning `[]` is necessary, not enough:
   it passed a graph whose backdrop titles were black on purple and one whose title was clipped.
   In a GUI session, `gs.snapshot()` and READ the picture - in a LATER bridge call than the
   one that built the nodes (labels and colours are worked out when Nuke is idle; a snapshot in
   the building call shows them missing or wrong).
10. **Check pictures are working files: no path, then delete.** `gs.snapshot()` with no path
    writes `graph_001.png`, `graph_002.png`, ... into `gs.snapshot_dir()` (the temp folder's
    `graph_style_snaps`) and returns the path to read. Never write one beside the script, on a
    job share, or under a made-up name in the temp root. Once you have read them, and before
    you report, `gs.clear_snapshots()`. Pass a path only when the artist asked for a picture
    to keep.

## Building a graph

Positions are node CENTRES. `rows` are row steps. Every call that makes or places a node
returns that node unless the table says otherwise.

| Need | Call | Returns / notes |
|---|---|---|
| Column / row pitch | `col, row = gs.step()` | whole grid cells, at least 220 x 72; the artist's grid wins in the GUI (146x43 here gives 292x86), 110x24 headless |
| Centre / size of a node | `gs.center(node)`, `gs.tile_size(node)` | `(cx, cy)`, `(w, h)` |
| Label | `gs.label(node, text, tcl=False)` | wraps at 14 characters; raises on `[` or `$` unless `tcl=True` |
| Place a node | `gs.place(node, cx, cy)` | label it first |
| Next node down a pipe | `gs.below(node, parent, rows=1, inp=0)` | wires `inp`, same column |
| Side branch into the spine | `gs.join(node, src, inp=1)` | returns the elbow Dot at (src column, node row); raises if `src` is in the same column or not above |
| Name a branch | `gs.branch_label(parent, text, rows=1)` | returns a labelled Dot under `parent` (font 44, upper-cased); pass THAT Dot to `gs.join` as `src` |
| How far left a branch sits | `gs.branch_offset(["cg", "green screen"])` | pixels, whole columns, wide enough that the longest branch name clears the spine |
| Plain or fan-out Dot | `gs.dot(cx, cy, inp=None, text=None)` | a Dot at a centre, wired to `inp`; `text` makes it a branch name |
| Name a Dot already there | `gs.name_dot(dot, text)` | upper-case, light text on a dark tile, as `branch_label` makes them |
| Source rail for repeated units | `gs.rail(src, [x1, x2, x3], cy)` | daisy-chained Dots on one row, returned in order; one per unit |
| CG AOV rebuild | `gs.pass_breakout(src, layers, cx=None, cy=None, operation="plus")` | no position = straight under `src`, 2 rows down. Returns `{"out": last node, "columns": {layer: (rail_dot, shuffle, label_dot)}, "nodes": [all]}`. Shuffle2 `in1` = the layer; Merges take the pass on A and add every channel, alpha too. 4 rows tall, one column pitch per layer |
| Group nodes | `gs.backdrop(nodes, title, kind)` | palette colour, light title, sized to fit title and Dot labels; `nodes` may hold other backdrops |
| Room for a backdrop title | `gs.rows_for(gs.backdrop_header())` | rows to leave above the first node INSIDE a backdrop, or the node above lands on the edge |
| Write + hand-off note | `gs.handoff(write, text, side="right")` | returns `(sticky, backdrop)`: note beside the Write, top edges level, both in one `output` backdrop |
| Any other note | `gs.sticky(text, cx, cy)` | padded so the text fits the box; read the words back with `gs.sticky_text(node)` |
| Viewer in the way | `gs.move_viewers_clear(mine)` | moves Viewers out of the box around `mine` (nodes and backdrops); returns their names |
| Hidden id | `gs.tag(node, "comp.cg_over")`, `gs.find("comp.cg_over")` | `find` returns a list |
| Hidden note | `gs.set_note(node, dict)`, `gs.get_note(node)`, `gs.notes()` | `set_note` replaces; `notes()` is `{node name: note}` |
| Check | `gs.lint(nodes=None)` | list of `(kind, node, detail)`, `[]` = clean; kinds below |
| Pipes that cross | `gs.crossings(nodes=None)` | `[((src, dst), (src, dst))]` by name; lint does not count crossings |
| Photograph before a restyle | `rec = gs.record(nodes=None, labels=True)` | JSON-safe dict (knob digests, wiring through Dots, positions); `labels=False` when the step rewrites labels |
| Prove a restyle | `gs.compare(rec, renamed=None)` | `{"knobs": [], "wiring": [], "moved": [...], "gone": [...], "new": [...]}`; `renamed={old: new}` after a naming step |
| Pipes leaving a set | `gs.taps(nodes)` | `{"out": [(src, consumer, input, px)], "in": [...]}`, longest first |
| Is the space free | `gs.room((x0, y0, x1, y1), ignore=())` | names of nodes and backdrops in the way; `[]` = free |
| Node reacts to input changes | `gs.listens(node)` | True for a node with a knobChanged script: move it, do not re-point its inputs |
| Picture | `gs.snapshot()` or `gs.snapshot(nodes=[...])` or `gs.snapshot(zoom=0.8, at=(x, y))` | returns `(path, width, height)`; GUI only, raises headless |
| Delete the pictures | `gs.clear_snapshots()` | returns how many were removed |

A complete build (run as written in NukeX 17.0v2: `problems` came back `[]`):

```python
col, row = gs.step()
plate = nuke.nodes.Read(); gs.label(plate, "plate"); gs.place(plate, 0, 0)
grade = nuke.nodes.Grade(); gs.label(grade, "neutralise"); gs.below(grade, plate)
# side branch: its source sits LEFT of the spine and ABOVE the Merge it joins
elem = nuke.nodes.Read(); gs.label(elem, "smoke element"); gs.place(elem, -col, row)
blur = nuke.nodes.Blur(); gs.label(blur, "soften"); gs.below(blur, elem)
over = nuke.nodes.Merge2(operation="over"); gs.below(over, grade, rows=3)   # B = the spine
elbow = gs.join(over, blur)                                                # A, from the side
gs.tag(over, "comp.smoke_over")
gs.set_note(over, {"why": "smoke sits over the graded plate", "check": "mix once the plate is final"})
write = nuke.nodes.Write(); gs.below(write, over, rows=gs.rows_for(gs.backdrop_header()))
note, out_bd = gs.handoff(write, "done: smoke comped over the plate\nto do: set the Write path")
mine = [plate, grade, elem, blur, over, elbow, write, note, out_bd]
gs.move_viewers_clear(mine)
problems = gs.lint(mine)          # must be []
```

Then, in a LATER call: `path, w, h = gs.snapshot()`, read the picture, `gs.clear_snapshots()`.

The larger worked example (two long branches, a pass breakout, three backdrops) is
`scripts/build_reference_graph.py`; its pictures are `reference/reference_graph_overview.png`,
`reference/reference_graph_cg_breakout.png`, `reference/reference_graph_key_branch.png`.
Look at a picture if you need the look; you do not need the builder's source.

### Layout rules the helper does not enforce

- Mask a branch on the BRANCH: a `Merge2` set to `mask` or `stencil` taking the matte on A, not
  the mask input of the Merge that joins the spine. The matte's effect is then a visible node.
- Prefer a visible node over a hidden setting (a Premult node over a ticked box; no `hide_input`;
  no clones; each source read once and branched with Dots).
- Small local backdrops, one per job (a key, a breakout, the output). Not one backdrop per branch
  and never the whole script. The Write and its hand-off note always share the `output` one
  (`gs.handoff`).
- **When a branch gets a name.** `gs.branch_label` when the branch has three or more nodes of
  its own, or its source sits more than a screen away from where it joins. A branch of one or
  two nodes whose source label already says what it is joins through the plain elbow Dot (the
  example above); a 44 pt name beside a labelled source says the same thing twice.
- A new block starts next to what it feeds, on that node's column. A long empty pipe means the
  block was pushed away from something; if that something is a Viewer, see hard rule 4.
- The layout follows the shape of the graph: a chain gets the spine, a fan of passes the
  breakout, N copies of one sub-tree get units side by side under named source rails
  (`gs.rail`), one backdrop per unit. Details in `reference/restyle.md`, section 4.
- Leave an empty row between two branches stacked in one column, or the upper elbow reads
  as feeding the lower branch.
- Delete nodes you disabled while testing; a disabled node left behind reads as a decision.
- Do not pass a list as a creation keyword: `nuke.nodes.Constant(color=[...])` stored garbage
  text, the bridge call still reported success, and only the headless log showed the error.
  Create, then `node["color"].setValue([...])`.

### Backdrop palette (`kind`)

| kind | for | kind | for |
|---|---|---|---|
| `source` | plates, Reads | `gen` | AI generations |
| `cg` | CG renders, pass breakouts | `3d` | cameras, geo, projections |
| `key` | keys, mattes, roto | `output` | Writes, hand-off |
| `paint` | paint, cleanup | `attn` | needs the artist's attention |
| `grade` | grades, look | | |

All are mid-dark and desaturated so the title (0xE6E6E6FF) reads on every one. `attn` is the
only red; use it for one thing at a time.

## Restyling an existing script

Only when the artist asked for it. Costs, layouts by shape and the measured traps are in
`reference/restyle.md` - read it before the first move. The short form:

1. **Survey, change nothing.** A whole-script `gs.lint()` on a hand-built script is a survey,
   not a to-do list. Take the before pictures. Ask what you cannot decide: the direction
   when the spine does not fit the room, and what happens to the ARTIST'S nodes inside the
   block (so far: position only, moved with their chain).
2. **Membership is wiring plus the artist's words**, never a name prefix or a backdrop.
   `gs.taps(block)["out"]` lists the pipes that leave the set: each becomes a long pipe
   unless its consumer moves too. Move the consumers as well, or ask before the layout.
3. **Photograph:** `rec = gs.record()`, kept as a JSON file.
4. **One step = one bridge call = one named undo group** (`nuke.Undo.begin(name)`, `end()`,
   `cancel()` on error), behind a run-once guard and a room check (`gs.room(box,
   ignore=moving)` must be `[]`, else raise having changed nothing). Names, labels, ids and
   notes in one step; layout in a later one.
5. **Do not re-point the inputs of a node that listens** (`gs.listens(node)`: AI generation
   groups, gizmos with a knobChanged script). Move it and the Dots that already feed it.
6. **Prove it in a LATER call:** `c = gs.compare(rec)` with `c["knobs"] == []` and
   `c["wiring"] == []`, `c["gone"]` only what you deleted on purpose; then `gs.lint(block)`,
   `gs.crossings(block)` and pictures at fit and close zoom. That is the proof and it renders
   nothing. From saved files, with no Nuke: `scripts/nk_knob_diff.py before.nk after.nk`.
7. **No pixel sampling unless the artist asks**, and then only inside the budget in the
   reference (one sample timed first, under 30 s a call): an unbudgeted check held a live
   session for 85 minutes.
8. **Report numbers and what is still untidy:** diagonals, crossings and longest pipe before
   and after, tap pipes as their own number. Never save the artist's script unless asked.

## Three places for words

| Where | Who it is for | What goes there |
|---|---|---|
| Label | the next compositor, at a glance | two or three words on what the node is for; wrapped at 14 characters by `gs.label` so it does not run over the pipes beside it |
| StickyNote by the Write (`gs.handoff`) | whoever picks the script up | done / to do / open questions |
| Hidden note (`gs.set_note`) | the agent, next session | why a value was chosen, where a source came from, what to re-check; JSON, survives save, reopen and copy/paste (measured) |

`gs.notes()` lists every hidden note in the script - run it first when you come back to a script
you built, instead of reading node names.

## lint kinds

`renamed` (class no longer in the name, outside the allowed classes), `disabled`, `clone`,
`hidden_input`, `label_tcl`, `diagonal`, `upward`, `overlap` (two tiles), `straddle` (a node
across a backdrop edge), `viewer` (a Viewer on a tile, or on or inside a backdrop - checked for
every Viewer in the script even when you pass only your own nodes). Tested both ways: `[]` on
the reference graph, and every kind raised on deliberately bad nodes. Not covered: text legibility, a label running over a pipe, a clipped
title - those need the picture.
Pass a node list to lint only your own block in an artist's script: `gs.lint(my_nodes)`.
A `diagonal` or `upward` finding whose detail ends `(source is outside the nodes passed)` is
a pipe coming IN from a node you did not pass; it may not be yours to fix. Pipe crossings
are not a lint kind: count them with `gs.crossings()`.

## Measured facts (NukeX 17.0v2)

- `screenWidth()` / `screenHeight()` are 0 headless; `gs.tile_size` falls back to a class
  estimate there. GUI sizes: tile 80x18, Dot 12x12, Camera 60x60,
  one-line label 80x42, postage stamp tile 80x66.
- A Dot's label colour: zoomed out Nuke uses `note_font_color`; zoomed in it ignores that and
  picks black or white from the TILE colour (grey 0x58 and darker gives white, 0x70 and lighter
  black). Labelled Dots get a 0x50 grey tile so the name is white at every zoom. A backdrop
  honours `note_font_color` at every zoom.
- Hidden tab: an INVISIBLE `Tab_Knob` followed by INVISIBLE `String_Knob`s. Value is
  `"JSON:::" + json` (the convention AYON uses for its node data). Read with `getText()`;
  `value()` on a multiline eval knob runs TCL on the text.
- `knob.visible()` stays True for a knob flagged INVISIBLE; test `getFlag(nuke.INVISIBLE)` or
  read the panel's tab titles.
- Nuke sizes a StickyNote's box with no margin: the last line sat on the bottom edge, and
  zoomed out (0.5) the text is drawn wider than the box and ran over both sides. `gs.sticky`
  adds one spare line and side spaces worth a fifth of the longest line; with that the text
  stayed inside the box at fit, 1.0 and 0.5 zoom. The label therefore holds padding - read
  the words with `gs.sticky_text`.
- `gs.snapshot_dir()` is `tempfile.gettempdir()` + `graph_style_snaps` as Nuke sees it, returned
  with forward slashes. Only `snapshot()` creates the folder; asking for the path does not.
  `clear_snapshots` removes the pictures and the folder (3 removed, folder gone, a second
  call returned 0).
- `writeKnobs(nuke.TO_SCRIPT | nuke.WRITE_NON_DEFAULT_ONLY)` leaves out every Node-tab knob
  (label, disable, hide_input, tile_color): a digest built on it read "unchanged" after a
  label edit. `gs.record` uses `nuke.WRITE_ALL | nuke.TO_SCRIPT`.
- A `gs.label` line of 16 characters overhung the 80 px tile by about 10 px each side, more
  on classes that add their own text line; the wrap is 14.

## Checklist before hand-off

- [ ] `gs.lint()` is `[]` for the nodes you made
- [ ] snapshot read at overview and at one close-up per backdrop: titles readable, no label over
      a pipe, nothing on a backdrop edge
- [ ] `gs.clear_snapshots()` run after the last picture was read
- [ ] no node renamed outside the allowed classes; your own lookups use `gs.find`
- [ ] Write and hand-off note in one `output` backdrop; hidden notes on nodes whose values
      need explaining
- [ ] nothing that was already in the artist's script moved or renamed (a Viewer moved aside
      is fine; say so in the report) - unless the artist asked for a restyle
- [ ] new comp work: sampled the output pixel you expect
- [ ] restyle: `gs.compare(rec)` shows no knob and no wiring change, crossings and tap pipes
      counted, nothing saved
