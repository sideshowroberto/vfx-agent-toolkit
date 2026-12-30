# Restyling an existing script

For a block or a whole script that is already in an artist's file. Only on the artist's
request. Everything here was measured on two real shot scripts (454 and 321 nodes) in NukeX
17.0v2; numbers are quoted so you can tell a normal result from a fault.

## Contents

1 What it costs - 2 Before you move anything - 3 The steps - 4 Layout by shape -
5 Proof without rendering - 6 Pixel samples, if asked - 7 Session safety - 8 What to report

## 1 What it costs (say it before you start)

- A restyled block is about twice the area (1560 x 1600 grew to 2042 x 2474): branch names
  need two column pitches and every joined branch a title row and an elbow row. Check for
  room first; if there is none, ask where the block may go.
- Two shared sources fanned to N units cost N - 1 crossings whatever the order (5 for 6
  units). One source that feeds three joins on a one-sided spine leaves one crossing. Report
  them; do not chase zero.
- Branches-left puts the block's output bottom right. If its consumer sits up and to the
  left, long pipes cross the block. Say so, or lay the block out mirrored by hand.
- A whole-script `gs.lint()` on a hand-built script is a survey, not a to-do list: 409
  findings on the first script, of which the Stamps' hidden inputs, 17 side inputs of 3D
  nodes and 12 pipes that were 4 to 10 px off were not worth touching.

## 2 Before you move anything

1. **What is in the block.** Membership is wiring plus the artist's words. A name prefix
   does not define it (seven of the artist's default-named nodes sat wired between prefixed
   ones) and neither does a backdrop (the block's own backdrop was empty and 5,000 px away).
   Nodes the request names are in even when they feed nothing.
2. **The artist's nodes inside it.** List them and ask once. The answer so far: position
   only, moved with their chain, never renamed, labels untouched.
3. **Pipes that leave the set.** `gs.taps(block)["out"]`. Laying out only what feeds the
   render turned 8 such pipes into 2,900 to 8,700 px diagonals that crossed the new blocks
   27 times. Either the consumers move too (as a rigid island beside their sources) or the
   artist is asked before the layout, not after.
4. **Names quoted elsewhere.** Before renaming a node back to its default, search every
   node's knob text for the old name (expressions, labels with `[value Read8.file]`, tool
   knobs). Leave quoted names alone and say which.
5. **Direction.** The vertical spine is the default. Ask when it does not fit: six repeated
   units would have been about 7,000 px tall in a 2,150 px gap.

## 3 The steps

Each step is one bridge call and one named undo group, so the artist can step back through
them. Send a file path, not the script text, and have the script write its result to a
file: a call over about 30 s reports "still running" while it carries on, and running it
again applies the change twice.

```python
if gs.find("restyle.step2.done"):                  # run-once guard
    raise RuntimeError("step 2 already applied; nothing changed")
moving = [...]                                     # nodes this step places
if gs.room(target_box, ignore=moving):             # must be [] or nothing is touched
    raise RuntimeError("no room, nothing changed: %s" % gs.room(target_box, ignore=moving))
selected = nuke.selectedNodes()
nuke.Undo.begin("Restyle: comp block layout")
try:
    ...                                            # gs.place / gs.join / gs.dot / gs.backdrop
    gs.tag(new_backdrop, "restyle.step2.done")
except Exception:
    nuke.Undo.cancel()
    raise
else:
    nuke.Undo.end()
for n in nuke.allNodes():
    n.setSelected(n in selected)
```

Order that worked: (a) `rec = gs.record()` saved as JSON, and the before pictures; (b) names
back to default, role into the label, old name and old long label into the hidden note,
hidden ids - one step, checked with `gs.compare(rec_no_labels, renamed={old: new})` where
`rec_no_labels = gs.record(labels=False)`; (c) layout in a later step; (d) backdrops and the
hand-off note; (e) the proof and the pictures in a LATER call. Named output NoOps keep their
names. An old empty backdrop is deleted only after its title went into a hidden note.

Never: autoplace, `nuke.scriptSave`, a rename of the shot script, or a change to a label or
name the artist wrote.

## 4 Layout by shape

| Shape of the graph | Layout |
|---|---|
| one chain with side sources | vertical B spine, branches left (the skill's default) |
| a fan of CG passes | `gs.pass_breakout`, left to right |
| N copies of one sub-tree | units side by side as upright columns; a named source rail per shared source along the top (`gs.rail`, `gs.name_dot` on its first Dot); the comp rail along the bottom, each unit dropping onto its Merge A; fixed row slots so a unit with an extra node shows the difference; both side branches nested on one side; one backdrop per unit carrying the unit's name |
| a node with many inputs (contact sheet) | sources in a row, a collector Dot under each on one row, a short fan into the node; these diagonals are accepted and reported |
| taps out of a finished block | a fan Dot directly under the source inside the block, the pipe leaving along its own row, the corner Dot outside the backdrop above the consumer |
| a node that listens (`gs.listens`) | move it and the Dots that already feed it; no new Dots on its inputs |

- Two consumers that share two direct sources cannot have all four pipes at 90 degrees
  without rewiring one of them: put one source level between the consumers and the other
  above it with two short fan diagonals (lint reports 2; that is the minimum).
- Text that repeats in every unit goes once into the unit's backdrop title; node labels then
  say only the function. Keep a 48 pt title near 22 characters for a three-column unit.
- Leave an empty row between two branches stacked in one column, or the upper elbow reads
  as feeding the lower branch.
- A pipe may not run through a branch name. Lint does not see it; look at the picture.
- A Read's long name and label overhang its tile and run over pipes that leave it sideways.
  `gs.backdrop` allows for the text; the pipes do not move. Say so if it is left.

## 5 Proof without rendering

`c = gs.compare(rec)` in a later call than the step:

- `c["knobs"] == []` - no knob of any compared node changed. The digest covers every knob,
  Node-tab knobs included (label, disable, hide_input). Tested both ways: a moved, tagged and
  noted node reads clean; a changed value, label, disable or hide_input is reported.
- `c["wiring"] == []` - every input still comes from the same node when followed through
  Dots, so added elbow and fan Dots do not count as a change.
- `c["gone"]` holds only what you deleted on purpose; `c["new"]` only your Dots, backdrops
  and notes; `c["moved"]` only what the step was meant to move (check a neighbour did not).

Dots and Viewers are not compared (a Viewer changes its own knobs; one read as changed after
nothing but a reopen). Knobs and wiring identical means the picture is identical: that is
the proof, it takes about 3 seconds on 370 nodes and it does not lock the session.

`scripts/nk_knob_diff.py before.nk after.nk` does the same from two SAVED files with no Nuke
at all (the script and its `.nk~` backup or autosave). Expect noise that is not yours: `set
N...` address lines, colourspace lines Nuke drops or adds inside Groups, and pipeline stamps
on publish nodes. It lists knob names per node so you can tell.

Then `gs.lint(block)`, `gs.crossings(block)` and pictures at fit and at one close zoom per
backdrop, read in full.

## 6 Pixel samples, if asked

Not needed for a restyle and expensive: 1,920 `sample()` calls through a tree with an
Inpaint and a retime held the artist's session for 85 minutes and never returned. If the
artist wants pixels:

- budget first: time ONE sample of the heaviest node, multiply, refuse anything over 60 s;
  one frame, at most 6 points, only the final output and nodes directly after a rewired pipe;
- several calls of under 30 s, partial results written to disk as they come;
- compare original and restyled in ONE call (sample, undo your steps, sample, redo, sample
  again; check the undo stack top is yours first and re-run `gs.compare` afterwards) -
  numbers recorded minutes earlier differed by up to 2.4e-4 on an unchanged graph;
- points INSIDE what the block changes, shown to be sensitive (output differs from input
  there); never box averages for an equality test;
- a tiny one-channel difference (5.3e-7 in red) was evaluation order, found by point-sampling
  every node of the block in both states: no first node that differs = not the restyle.

## 7 Session safety

- The artist's session holds unsaved work. Before any call that could run long, check that
  the autosave beside the script (`<script>.nk.autosave`) is newer than your last change, or
  wait for it. When a frozen session had to be ended, the autosave held every step except
  the one applied a minute earlier.
- Nothing you start in a live session may run longer than the artist would wait for a
  colleague at their desk. There is no way to stop a bridge call from outside.
- Test new helper code in a separate headless Nuke (`-t --safe`), never in the open script.

## 8 What to report

Before and after, measured from two dumps: diagonal pipes, upward pipes, crossings, longest
pipe, footprint. Tap pipes and their crossings as their own number. `gs.compare` results as
counts. What lint cannot see and you saw in the picture. What is still untidy and why (a
Viewer's own pipes, an expression arrow, accepted fan diagonals). What was not verified.
