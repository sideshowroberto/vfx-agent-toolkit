"""graph_style - layout, labelling and hidden-note helpers for Nuke node graphs.

House rules this module implements (see the skill's SKILL.md):
  - node names stay default; description goes in the label
  - one vertical B spine; A branches join from the side through a 90 degree Dot
  - each branch is named by a labelled Dot, one row above its elbow
  - CG pass breakouts run left to right
  - agent detail lives in hidden knobs (no visible tab), never in names

Use inside a Nuke session (GUI bridge or `nuke -t`):

    import sys; sys.path.insert(0, r"<skill-dir>/scripts")
    import graph_style as gs

Positions are node CENTRES. Set a node's label before placing it: the label
changes the tile height, and horizontal pipes only stay level when the centre
was computed from the final height.
"""

import hashlib
import json
import math
import os
import re
import tempfile

import nuke

# --- constants -----------------------------------------------------------
DEFAULT_GRID = (110, 24)   # Nuke's default grid; a GUI session's own grid wins
TILE = (80, 18)            # default node tile, measured Nuke 17.0v2 GUI
DOT_SIZE = 12              # Dot tile, measured Nuke 17.0v2 GUI
LINE_H = 12                # extra height per label / autolabel line
STAMP_H = 48               # extra height of a postage stamp
SQUARE_3D = 60             # Camera / Axis / Light tiles are 60 x 60
MIN_COL = 220              # least distance between two parallel pipes
MIN_ROW = 72               # least distance between two nodes on one pipe
BRANCH_FONT = 44           # labelled Dot that names a branch
PASS_FONT = 24             # labelled Dot that names a CG pass column
BACKDROP_FONT = 48
BACKDROP_TEXT = 0xE6E6E6FF  # title colour; the default black is unreadable on the palette
STICKY_FONT = 18
STICKY_WRAP = 28           # characters per StickyNote line
STICKY_PAD = 0.2           # side padding, as a share of the longest line: Nuke sizes the box
                           # with no margin and draws the text about 12 percent wider when
                           # zoomed out (measured 17.0v2: unpadded text ran over both edges)
SNAP_DIR = "graph_style_snaps"   # folder under the temp dir for check pictures
CHAR_W = 0.62              # text width estimate: chars * font * CHAR_W
LABEL_WRAP = 14            # characters per label line on an 80 px tile (16 overhung the
                           # tile by about 10 px each side, measured on a real script)
NAME_FONT = 11             # default node-name font size, for text-width estimates
LABEL_TEXT = 0xE6E6E6FF    # label colour used when zoomed out
LABEL_DOT_TILE = 0x505050FF  # zoomed in, Nuke ignores note_font_color on a Dot and picks
                           # black or white text from the TILE colour: grey 0x58 and darker
                           # gives white text, 0x70 and lighter gives black (measured 17.0v2)

NOTE_TAB = "agent"
NOTE_KNOB = "agent_note"
ID_KNOB = "agent_id"
NOTE_PREFIX = "JSON:::"    # same convention as AYON's hidden node data

# Backdrop palette: one colour per kind of work, muted so labels stay readable.
PALETTE = {
    "source": 0x4A5A66FF,  # plates, reads, reference
    "cg":     0x5A4A70FF,  # CG renders and pass breakouts
    "key":    0x3F6B4AFF,  # keying, roto, mattes
    "paint":  0x7A5A3AFF,  # cleanup, prep, paint
    "grade":  0x7A6A2EFF,  # colour and look
    "gen":    0x2F6A72FF,  # AI generations
    "3d":     0x6A3F4AFF,  # cameras, geometry, projections
    "output": 0x3A4F7AFF,  # writes and delivery
    "attn":   0x8A3030FF,  # needs attention / not finished
}

# Classes whose default name says nothing useful, so a descriptive name is fine
# (class first is still preferred: Camera_shot, NoOp_ctrl).
FREE_NAME_PREFIXES = ("Camera", "Axis", "NoOp", "Group", "LiveGroup", "Precomp",
                      "Write", "Light", "Scene")
NO_NAME_CHECK = ("BackdropNode", "StickyNote", "Dot", "Viewer")
TCL_OK = re.compile(r"\[(value|knob|python|expr|if|lindex|lrange|file|metadata|"
                    r"topnode|frame|join|string|format|basename)\b")


# --- grid and geometry ---------------------------------------------------
def grid():
    """(grid_w, grid_h): the session's node-graph grid, or Nuke's default."""
    prefs = nuke.toNode("preferences")
    try:
        gw = int(prefs["GridWidth"].value())
        gh = int(prefs["GridHeight"].value())
        if gw > 0 and gh > 0:
            return gw, gh
    except Exception:  # noqa: BLE001 - headless sessions may have no prefs
        pass
    return DEFAULT_GRID


def step():
    """(col, row) pitch in pixels: whole grid cells, never below MIN_COL / MIN_ROW."""
    gw, gh = grid()
    return gw * int(math.ceil(MIN_COL / float(gw))), gh * int(math.ceil(MIN_ROW / float(gh)))


def tile_size(node):
    """(w, h) of a node tile. Headless sessions report 0, so estimate there."""
    w, h = node.screenWidth(), node.screenHeight()
    if w > 0 and h > 0:
        return w, h
    cls = node.Class()
    if cls == "Dot":
        return DOT_SIZE, DOT_SIZE
    if cls.startswith(("Camera", "Axis", "Light")):
        return SQUARE_3D, SQUARE_3D
    w, h = TILE
    label = node["label"].getText() if "label" in node.knobs() else ""
    if label:
        h += LINE_H * (label.count("\n") + 1)
    if "postage_stamp" in node.knobs() and node["postage_stamp"].value():
        h += STAMP_H
    return w, h


def center(node):
    w, h = tile_size(node)
    return node.xpos() + w // 2, node.ypos() + h // 2


def place(node, cx, cy):
    """Put the node's CENTRE at (cx, cy). Label the node first."""
    w, h = tile_size(node)
    node.setXYpos(int(round(cx - w / 2.0)), int(round(cy - h / 2.0)))
    return node


def text_width(text, font):
    longest = max(len(line) for line in text.split("\n")) if text else 0
    return int(longest * font * CHAR_W)


def branch_offset(texts, font=BRANCH_FONT):
    """How far left of the spine a branch column must sit so its name (drawn
    to the right of the labelled Dot) clears the spine: whole column steps."""
    need = max(text_width(t.upper(), font) for t in texts) + 100
    col = step()[0]
    return col * int(math.ceil(need / float(col)))


# --- labels --------------------------------------------------------------
def wrap(text, width=LABEL_WRAP):
    """Break plain label text into lines of at most `width` characters. A node
    tile stays 80 px wide however long its label is, so a long line spills
    over the pipes on either side."""
    lines = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            if line and len(line) + 1 + len(word) > width:
                lines.append(line)
                line = word
            else:
                line = (line + " " + word) if line else word
        lines.append(line)
    return "\n".join(lines)


def label(node, text, tcl=False):
    """Set a label. Plain text must not hold [ or $ (labels are
    TCL-substituted) and is wrapped to the tile width on ordinary nodes."""
    if not tcl and ("[" in text or "$" in text):
        raise ValueError("label holds [ or $ (TCL would run it); pass tcl=True "
                         "for a deliberate expression: %r" % text)
    if not tcl and node.Class() not in ("Dot", "BackdropNode", "StickyNote"):
        text = wrap(text)
    node["label"].setValue(text)
    return node


# --- building blocks -----------------------------------------------------
def dot(cx, cy, inp=None, text=None, font=BRANCH_FONT):
    d = nuke.nodes.Dot()
    if text:
        label(d, text)
        d["note_font_size"].setValue(font)
        d["note_font_color"].setValue(LABEL_TEXT)
        d["tile_color"].setValue(LABEL_DOT_TILE)
    if inp is not None:
        d.setInput(0, inp)
    return place(d, cx, cy)


def name_dot(d, text, font=BRANCH_FONT):
    """Turn a Dot that is already in the graph into a branch name (upper-case
    text, light on a dark tile, as branch_label() makes them)."""
    label(d, text.upper())
    d["note_font_size"].setValue(font)
    d["note_font_color"].setValue(LABEL_TEXT)
    d["tile_color"].setValue(LABEL_DOT_TILE)
    return d


def rail(src, xs, cy):
    """A source rail: one Dot per x in `xs` on row `cy`, daisy-chained from
    src (first Dot takes src, each next Dot the one before). Returns the Dots
    in order; each feeds the unit under it. Used for N copies of one sub-tree
    laid left to right (see the restyle reference)."""
    out, prev = [], src
    for x in xs:
        prev = dot(x, cy, prev)
        out.append(prev)
    return out


def below(node, parent, rows=1, inp=0):
    """Wire node under parent on the same pipe, `rows` row-steps down."""
    px, py = center(parent)
    node.setInput(inp, parent)
    return place(node, px, py + rows * step()[1])


def branch_label(parent, text, rows=1, font=BRANCH_FONT):
    """Labelled Dot that names a branch. Follow it with join(), which adds the
    elbow one row lower, so no pipe runs through the text."""
    px, py = center(parent)
    return dot(px, py + rows * step()[1], parent, text.upper(), font)


def join(node, src, inp=1):
    """Feed src into a side input of node through a 90 degree elbow Dot.
    src must sit in another column and above node."""
    sx, sy = center(src)
    nx, ny = center(node)
    if abs(sx - nx) < 2:
        raise ValueError("join(): %s is in the same column as %s" % (src.name(), node.name()))
    if sy > ny - step()[1] // 2:
        raise ValueError("join(): %s is not above %s" % (src.name(), node.name()))
    elbow = dot(sx, ny, src)
    node.setInput(inp, elbow)
    return elbow


def backdrop(nodes, title, kind, pad=40, font=BACKDROP_FONT):
    """Backdrop around nodes: fixed palette colour, upper-case title, drawn
    under any backdrop it sits inside."""
    if kind not in PALETTE:
        raise ValueError("unknown backdrop kind %r; use one of %s" % (kind, sorted(PALETTE)))
    boxes = []
    for n in nodes:
        if n.Class() == "BackdropNode":
            boxes.append((n.xpos(), n.ypos(), n.xpos() + int(n["bdwidth"].value()),
                          n.ypos() + int(n["bdheight"].value())))
        else:
            w, h = tile_size(n)
            left, right = n.xpos(), n.xpos() + w
            if n.Class() == "Dot":
                if n["label"].getText():
                    right += 8 + text_width(n["label"].getText(), int(n["note_font_size"].value()))
            else:
                over = _text_overhang(n, w)
                left, right = left - over, right + over
            boxes.append((left, n.ypos(), right, n.ypos() + h))
    x0 = min(b[0] for b in boxes) - pad
    y0 = min(b[1] for b in boxes) - backdrop_header(pad, font)
    x1 = max(b[2] for b in boxes) + pad
    y1 = max(b[3] for b in boxes) + pad
    x1 = max(x1, x0 + text_width(title.upper(), font) + 2 * pad)   # title must fit
    inner = [n for n in nodes if n.Class() == "BackdropNode"]
    z = min([int(n["z_order"].value()) for n in inner] or [1]) - 1
    bd = nuke.nodes.BackdropNode(
        xpos=x0, ypos=y0, bdwidth=x1 - x0, bdheight=y1 - y0,
        tile_color=PALETTE[kind], note_font_size=font,
        note_font_color=BACKDROP_TEXT, z_order=z)
    label(bd, title.upper())
    return bd


def _text_overhang(node, tile_w):
    """Pixels the text under a tile (name, label lines, a Read's file name)
    runs past each side of the tile. The tile stays 80 px wide whatever the
    text; a long file name ran about 50 px over a backdrop edge (measured)."""
    lines = [node.name()]
    if "label" in node.knobs():
        lines += [l for l in node["label"].getText().split("\n") if "[" not in l]
    if "file" in node.knobs() and node.Class().startswith(("Read", "Write", "DeepRead")):
        lines.append(os.path.basename(node["file"].value() or ""))
    font = NAME_FONT
    if "note_font_size" in node.knobs():
        font = int(node["note_font_size"].value()) or NAME_FONT
    return max(0, (text_width("\n".join(lines), font) - tile_w + 1) // 2)


def backdrop_header(pad=40, font=BACKDROP_FONT):
    """Pixels a backdrop reaches above its first node (title strip + padding).
    Keep the node above a backdropped group at least this far away."""
    return pad + font + 20


def rows_for(pixels):
    """Whole row-steps needed to clear `pixels`."""
    return int(math.ceil(pixels / float(step()[1])))


def sticky(text, cx, cy, font=STICKY_FONT):
    """Note for people (done / to do / questions). The text is wrapped, padded
    with spaces at the sides and given one spare line at the bottom, because
    Nuke sizes the box with no margin (the last line and the longest line ran
    past the edge). Read the words back with sticky_text(), not the label."""
    s = nuke.nodes.StickyNote()
    lines = wrap(text, STICKY_WRAP).split("\n")
    pad = " " * max(2, int(math.ceil(max(len(l) for l in lines) * STICKY_PAD)))
    label(s, "\n".join(pad + l + pad for l in lines) + "\n ")
    s["note_font_size"].setValue(font)
    return place(s, cx, cy)


def sticky_text(node):
    """The words of a note made by sticky(), without the padding."""
    return "\n".join(l.strip() for l in node["label"].getText().split("\n")).strip()


def handoff(write, text, side="right", gap=60):
    """Hand-off note beside the Write, top edges level, both inside one
    'output' backdrop. Returns (sticky, backdrop). Place the Write first, at
    least rows_for(backdrop_header()) rows under the node that feeds it."""
    s = sticky(text, 0, 0)
    w = tile_size(s)[0]
    if side == "right":
        x = write.xpos() + tile_size(write)[0] + gap
    else:
        x = write.xpos() - gap - w
    s.setXYpos(int(x), write.ypos())
    return s, backdrop([write, s], "output", "output")


def pass_breakout(src, layers, cx=None, cy=None, operation="plus"):
    """CG pass breakout, left to right. A rail of Dots feeds one Shuffle2 per
    layer (in1 = the layer, default mapping to rgba); each column ends in a
    labelled Dot; a row of Merges (A = the pass, B = the running sum) adds
    them up on every channel, alpha included.
    (cx, cy) is the centre of the first rail Dot. Leave both out and the
    breakout starts straight under src, just far enough down that a backdrop
    around it clears src. Returns a dict:
      out      - last node of the bottom rail (the rebuilt beauty)
      columns  - {layer: (rail_dot, shuffle, label_dot)}; put per-pass work
                 between shuffle and label_dot
      nodes    - every node made, for a backdrop
    The breakout is 4 rows tall and (len(layers) - 1) column pitches wide.
    """
    row = step()[1]
    sx, sy = center(src)
    if cx is None:
        cx = sx
    if cy is None:
        cy = sy + rows_for(backdrop_header() + tile_size(src)[1] // 2) * row
    longest = max(layers, key=len)
    pitch = max(step()[0], text_width(longest.upper(), PASS_FONT) + 100)
    gw = grid()[0]
    pitch = gw * int(math.ceil(pitch / float(gw)))
    made, columns = [], {}
    rail, out = src, None
    for i, layer in enumerate(layers):
        x = cx + i * pitch
        rail = dot(x, cy, rail)
        sh = nuke.nodes.Shuffle2()
        sh["in1"].setValue(layer)
        label(sh, "[value in1]", tcl=True)
        sh.setInput(0, rail)
        place(sh, x, cy + row)
        name = dot(x, cy + 3 * row, sh, layer.upper(), PASS_FONT)
        if out is None:
            out = dot(x, cy + 4 * row, name)
        else:
            m = nuke.nodes.Merge2(operation=operation)
            m.setInput(0, out)
            m.setInput(1, name)
            out = place(m, x, cy + 4 * row)
        columns[layer] = (rail, sh, name)
        made += [rail, sh, name, out]
    return {"out": out, "columns": columns, "nodes": made}


def _bounds(nodes):
    """(x0, y0, x1, y1) around nodes, backdrops included at their full size."""
    boxes = []
    for n in nodes:
        if n.Class() == "BackdropNode":
            w, h = int(n["bdwidth"].value()), int(n["bdheight"].value())
        else:
            w, h = tile_size(n)
        boxes.append((n.xpos(), n.ypos(), n.xpos() + w, n.ypos() + h))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def move_viewers_clear(nodes, pad=40):
    """A Viewer is not part of the tree, so new work is never routed around
    one. Any Viewer whose tile lies in the box around `nodes` (pass your new
    nodes AND their backdrops) is moved to the right of that box, same height.
    Viewers are the only nodes already in a script that may be moved.
    Returns the names of the Viewers moved."""
    x0, y0, x1, y1 = _bounds(nodes)
    moved = []
    for v in nuke.root().nodes():
        if v.Class() != "Viewer" or v in nodes:
            continue
        w, h = tile_size(v)
        if v.xpos() < x1 + pad and x0 - pad < v.xpos() + w and \
                v.ypos() < y1 + pad and y0 - pad < v.ypos() + h:
            v.setXYpos(x1 + step()[0] // 2, v.ypos() + len(moved) * step()[1])
            moved.append(v.name())
    return moved


# --- hidden notes --------------------------------------------------------
def _hidden_knob(node, name):
    """Hidden String_Knob behind a hidden tab: nothing shows in the Properties
    panel (a hidden knob WITHOUT the hidden tab adds a visible 'User' tab)."""
    if name not in node.knobs():
        if NOTE_TAB not in node.knobs():
            tab = nuke.Tab_Knob(NOTE_TAB, NOTE_TAB)
            tab.setFlag(nuke.INVISIBLE)
            node.addKnob(tab)
        knob = nuke.String_Knob(name, name)
        knob.setFlag(nuke.INVISIBLE)
        node.addKnob(knob)
    return node[name]


def set_note(node, data):
    """Replace the node's hidden note with `data` (a dict). Overwrites, never
    appends, so the knob cannot grow."""
    _hidden_knob(node, NOTE_KNOB).setValue(NOTE_PREFIX + json.dumps(data, sort_keys=True))
    return node


def get_note(node):
    if NOTE_KNOB not in node.knobs():
        return {}
    raw = node[NOTE_KNOB].getText()
    if not raw.startswith(NOTE_PREFIX):
        return {}
    return json.loads(raw[len(NOTE_PREFIX):])


def tag(node, ident):
    """Give a node a hidden id so code can find it again without renaming it."""
    _hidden_knob(node, ID_KNOB).setValue(ident)
    return node


def find(ident, group=None):
    """Nodes whose hidden id equals ident."""
    nodes = (group or nuke.root()).nodes()
    return [n for n in nodes if ID_KNOB in n.knobs() and n[ID_KNOB].getText() == ident]


def notes(group=None):
    """{node name: note} for every node carrying a hidden note."""
    nodes = (group or nuke.root()).nodes()
    return {n.name(): get_note(n) for n in nodes if NOTE_KNOB in n.knobs()}


# --- lint ----------------------------------------------------------------
def lint(nodes=None, tol=2):
    """Readability problems as (kind, node name, detail) tuples. Empty = clean."""
    nodes = list(nodes) if nodes is not None else nuke.root().nodes()
    mine = set(n.name() for n in nodes)
    issues = []
    tiles = []
    for n in nodes:
        cls = n.Class()
        if cls in NO_NAME_CHECK:
            if cls == "Dot":
                tiles.append(n)
        else:
            tiles.append(n)
            base = re.sub(r"\d+$", "", cls)
            keeps_class = n.name().lower().startswith(base.lower())
            if not keeps_class and not cls.startswith(FREE_NAME_PREFIXES + ("OFX",)):
                issues.append(("renamed", n.name(), "class %s is no longer in the name" % cls))
            if "disable" in n.knobs() and n["disable"].value():
                issues.append(("disabled", n.name(), "disabled node left in the graph"))
            if n.clones():
                issues.append(("clone", n.name(), "clone; expression-link or pipe one node instead"))
        if cls in ("BackdropNode", "StickyNote", "Viewer"):
            continue
        if "hide_input" in n.knobs() and n["hide_input"].value():
            issues.append(("hidden_input", n.name(), "input pipe is hidden"))
        text = n["label"].getText() if "label" in n.knobs() else ""
        if ("[" in text or "$" in text) and not TCL_OK.search(text):
            issues.append(("label_tcl", n.name(), "[ or $ in a plain label will be run as TCL"))
        nx, ny = center(n)
        for i in range(n.inputs()):
            src = n.input(i)
            if src is None:
                continue
            sx, sy = center(src)
            outside = "" if src.name() in mine else " (source is outside the nodes passed)"
            if abs(sx - nx) > tol and abs(sy - ny) > tol:
                issues.append(("diagonal", n.name(), "input %d from %s is not at 90 degrees%s"
                               % (i, src.name(), outside)))
            if sy > ny + tol:
                issues.append(("upward", n.name(), "input %d from %s flows upward%s"
                               % (i, src.name(), outside)))
    rects = []
    for n in tiles:
        w, h = tile_size(n)
        rects.append((n.name(), n.xpos(), n.ypos(), n.xpos() + w, n.ypos() + h))
    # every Viewer in the script counts for overlap and straddle, also when
    # only a block of nodes was passed: new work must not land on a Viewer
    viewers = set()
    for v in nuke.root().nodes():
        if v.Class() == "Viewer":
            w, h = tile_size(v)
            viewers.add(v.name())
            rects.append((v.name(), v.xpos(), v.ypos(), v.xpos() + w, v.ypos() + h))
    for bd in [n for n in nodes if n.Class() == "BackdropNode"]:
        bx0, by0 = bd.xpos(), bd.ypos()
        bx1, by1 = bx0 + int(bd["bdwidth"].value()), by0 + int(bd["bdheight"].value())
        for name, x0, y0, x1, y1 in rects:
            touches = x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1
            inside = x0 >= bx0 and x1 <= bx1 and y0 >= by0 and y1 <= by1
            if touches and not inside and name in viewers:
                issues.append(("viewer", name, "sits on the edge of backdrop %r; "
                               "move_viewers_clear() moves it aside" % bd["label"].getText()))
            elif touches and not inside:
                issues.append(("straddle", name, "sits across the edge of backdrop %r"
                               % bd["label"].getText()))
            elif inside and name in viewers:
                issues.append(("viewer", name, "sits inside backdrop %r; "
                               "move_viewers_clear() moves it aside" % bd["label"].getText()))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[0] in viewers and b[0] in viewers:
                continue
            if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]:
                if a[0] in viewers or b[0] in viewers:
                    v, other = (a[0], b[0]) if a[0] in viewers else (b[0], a[0])
                    issues.append(("viewer", v, "sits on %s; move_viewers_clear() "
                                   "moves it aside" % other))
                else:
                    issues.append(("overlap", a[0], "overlaps %s" % b[0]))
    return issues


# --- restyling a script that already exists ------------------------------
# Proof that a restyle changed nothing: knob text, wiring followed through
# Dots, and positions, photographed before and compared after. No rendering.
_ALWAYS_SKIP = ("name", "xpos", "ypos", "selected", "bdwidth", "bdheight", ID_KNOB, NOTE_KNOB)
_NOT_COMPARED = ("Dot", "Viewer")     # Dots are pass-through; a Viewer changes its own knobs


def _knob_digest(node, labels):
    skip = _ALWAYS_SKIP + (() if labels else ("label",))
    keep = []
    # WRITE_ALL on purpose: WRITE_NON_DEFAULT_ONLY leaves out every Node-tab
    # knob (label, disable, hide_input, tile_color, knobChanged ...), so a
    # digest built on it read "unchanged" after a label edit (tested).
    for line in node.writeKnobs(nuke.WRITE_ALL | nuke.TO_SCRIPT).splitlines():
        s = line.strip()
        if s.split(" ", 1)[0] in skip:
            continue
        if s.startswith("addUserKnob") and re.search(r"\b(%s|%s|%s)\b" % (NOTE_TAB, ID_KNOB, NOTE_KNOB), s):
            continue
        keep.append(s)
    return hashlib.md5("\n".join(keep).encode("utf-8")).hexdigest()


def real_input(node, i):
    """The node that feeds input i, looking through any chain of Dots."""
    src = node.input(i)
    while src is not None and src.Class() == "Dot":
        src = src.input(0)
    return src


def record(nodes=None, labels=True):
    """Photograph nodes BEFORE a restyle. Returns a JSON-safe dict:
    knobs {name: digest of the knob text}, wiring {name: [source name or None
    per input, followed through Dots]}, pos {name: [x, y]}. Name, position,
    size, selection and this module's hidden id / note are left out of the
    digest; pass labels=False when the step will also rewrite labels."""
    nodes = list(nodes) if nodes is not None else nuke.root().nodes()
    rec = {"knobs": {}, "wiring": {}, "pos": {}, "labels": bool(labels)}
    for n in nodes:
        rec["pos"][n.name()] = [n.xpos(), n.ypos()]
        if n.Class() in _NOT_COMPARED:
            continue
        rec["knobs"][n.name()] = _knob_digest(n, labels)
        srcs = [real_input(n, i) for i in range(n.inputs())]
        rec["wiring"][n.name()] = [s.name() if s is not None else None for s in srcs]
    return rec


def compare(rec, renamed=None):
    """What differs now from a record(): {"knobs": [...], "wiring": [...],
    "moved": [...], "gone": [...], "new": [...]} as CURRENT node names. A
    restyle is proven when knobs and wiring are [] and gone holds only what
    you deleted on purpose. renamed = {old name: new name} for a naming step."""
    renamed = renamed or {}
    now = lambda name: renamed.get(name, name)
    out = {"knobs": [], "wiring": [], "moved": [], "gone": [], "new": []}
    for old, xy in rec["pos"].items():
        n = nuke.toNode(now(old))
        if n is None:
            out["gone"].append(old)
        elif [n.xpos(), n.ypos()] != list(xy):
            out["moved"].append(n.name())
    for old, digest in rec["knobs"].items():
        n = nuke.toNode(now(old))
        if n is not None and _knob_digest(n, rec.get("labels", True)) != digest:
            out["knobs"].append(n.name())
    for old, srcs in rec["wiring"].items():
        n = nuke.toNode(now(old))
        if n is None:
            continue
        cur = [real_input(n, i) for i in range(n.inputs())]
        cur = [s.name() if s is not None else None for s in cur]
        if cur != [now(s) if s is not None else None for s in srcs]:
            out["wiring"].append(n.name())
    known = set(now(k) for k in rec["pos"])
    out["new"] = sorted(n.name() for n in nuke.root().nodes() if n.name() not in known)
    for key in ("knobs", "wiring", "moved", "gone"):
        out[key].sort()
    return out


def pipes(nodes=None):
    """[(source, node, input index)] for every pipe into a node of `nodes`
    (default: the whole script). Pipes into Viewers are left out."""
    nodes = list(nodes) if nodes is not None else nuke.root().nodes()
    out = []
    for n in nodes:
        if n.Class() in ("Viewer", "BackdropNode", "StickyNote"):
            continue
        for i in range(n.inputs()):
            if n.input(i) is not None:
                out.append((n.input(i), n, i))
    return out


def _proper_cross(a, b, c, d):
    def side(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (v > 0) - (v < 0)
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def crossings(nodes=None):
    """Pairs of pipes that cross, as [((src, dst), (src, dst))] of node names.
    Pipes are straight lines between tile centres; two pipes that share a
    node do not count. lint() does not see crossings - count them here."""
    segs = [(s.name(), n.name(), center(s), center(n)) for s, n, _ in pipes(nodes)]
    out = []
    for i, a in enumerate(segs):
        for b in segs[i + 1:]:
            if len(set((a[0], a[1], b[0], b[1]))) < 4:
                continue
            if _proper_cross(a[2], a[3], b[2], b[3]):
                out.append(((a[0], a[1]), (b[0], b[1])))
    return out


def taps(nodes):
    """Pipes that cross the boundary of a set of nodes, longest first:
    {"out": [(src name, consumer name, input, length px)], "in": [...]}.
    "out" = source inside the set, consumer outside (Viewers left out). Read
    it BEFORE moving the set: every "out" pipe becomes a long pipe unless its
    consumer moves too."""
    inside = set(n.name() for n in nodes)
    res = {"out": [], "in": []}
    for s, n, i in pipes(None):
        a, b = s.name() in inside, n.name() in inside
        if a == b:
            continue
        (sx, sy), (nx, ny) = center(s), center(n)
        res["out" if a else "in"].append((s.name(), n.name(), i, abs(sx - nx) + abs(sy - ny)))
    for key in res:
        res[key].sort(key=lambda p: -p[3])
    return res


def room(box, ignore=(), margin=8):
    """Names of nodes and backdrops that touch box = (x0, y0, x1, y1), apart
    from `ignore` (the nodes about to move) and Viewers. [] = the space is
    free. A backdrop that wholly CONTAINS the box is not a clash."""
    skip = set(n.name() for n in ignore)
    x0, y0, x1, y1 = box
    hit = []
    for n in nuke.root().nodes():
        if n.name() in skip or n.Class() == "Viewer":
            continue
        if n.Class() == "BackdropNode":
            bx0, by0 = n.xpos(), n.ypos()
            bx1, by1 = bx0 + int(n["bdwidth"].value()), by0 + int(n["bdheight"].value())
            if bx0 <= x0 and by0 <= y0 and bx1 >= x1 and by1 >= y1:
                continue
            if x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1:
                hit.append(n.name())
        else:
            w, h = tile_size(n)
            if x0 - margin < n.xpos() + w and n.xpos() < x1 + margin and \
                    y0 - margin < n.ypos() + h and n.ypos() < y1 + margin:
                hit.append(n.name())
    return sorted(hit)


def listens(node):
    """True when the node runs code when its inputs change (its own
    knobChanged script, or a knobChanged callback registered for its class).
    Lay such a node out by MOVING it and the Dots that already feed it; do not
    put new Dots on its inputs - re-pointing an input is an event it acts on
    (a gen node re-filled a typed frame range from the new source)."""
    k = node.knob("knobChanged")
    if k is not None and k.value():
        return True
    table = getattr(getattr(nuke, "callbacks", None), "knobChangeds", None) or {}
    return bool(table.get(node.Class()))


# --- look at what you built ----------------------------------------------
def snapshot_dir(make=False):
    """Folder the check pictures go to: <temp dir>/graph_style_snaps. Only
    snapshot() creates it (make=True); asking for the path does not, so a
    check that the folder is gone cannot bring it back. Forward slashes."""
    d = os.path.join(tempfile.gettempdir(), SNAP_DIR)
    if make and not os.path.isdir(d):
        os.makedirs(d)
    return d.replace("\\", "/")


def clear_snapshots():
    """Delete the check pictures in snapshot_dir() and the folder itself.
    Call it once the pictures have been read. Returns how many were removed."""
    d = snapshot_dir()
    if not os.path.isdir(d):
        return 0
    count = 0
    for name in os.listdir(d):
        if name.lower().endswith(".png"):
            os.remove(os.path.join(d, name))
            count += 1
    if not os.listdir(d):
        os.rmdir(d)
    return count


def snapshot(path=None, nodes=None, zoom=None, at=None):
    """Save a picture of the Node Graph (GUI sessions only) so the layout can
    be LOOKED at, not just linted. Frames `nodes` (default: everything), or
    uses zoom + centre `at` for a close-up. Brings the Nuke window to the
    front: the grab reads the window, which must not be minimised.
    Leave `path` out: the picture is a working file for the check and goes to
    snapshot_dir() as graph_001.png, graph_002.png, ...; clear_snapshots()
    deletes them. Give a path only when the artist asked for a picture.
    Call it in a LATER bridge call than the one that built the nodes: labels
    and their colours are worked out when Nuke is idle, so a snapshot taken
    in the building call shows missing or wrongly coloured labels.
    Returns (path, width, height) or raises RuntimeError."""
    if not nuke.GUI:
        raise RuntimeError("snapshot() needs a GUI session")
    if path is None:
        d = snapshot_dir(make=True)
        i = 1
        while os.path.exists("%s/graph_%03d.png" % (d, i)):
            i += 1
        path = "%s/graph_%03d.png" % (d, i)
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets
    app = QtWidgets.QApplication
    panes = [w for w in app.allWidgets() if w.objectName() == "DAG.1" and w.isVisible()]
    if not panes:
        raise RuntimeError("no visible Node Graph pane")
    dag = panes[0]
    if zoom is not None and at is not None:
        nuke.zoom(zoom, at)
    else:
        chosen = list(nodes) if nodes is not None else [
            n for n in nuke.root().nodes() if n.Class() != "Viewer"]
        before = [n for n in nuke.root().nodes() if n.isSelected()]
        for n in nuke.root().nodes():
            n.setSelected(n in chosen)
        nuke.zoomToFitSelected()
        for n in nuke.root().nodes():
            n.setSelected(n in before)
    win = dag.window()
    win.raise_()
    win.activateWindow()
    import time
    for _ in range(4):          # one pass is not enough: the grab read a stale frame
        dag.update()
        app.processEvents()
        time.sleep(0.15)
    rel = dag.mapTo(win, QtCore.QPoint(0, 0))
    pix = win.screen().grabWindow(win.winId(), rel.x(), rel.y(), dag.width(), dag.height())
    if not pix.save(path):
        raise RuntimeError("could not save %s" % path)
    return path, pix.width(), pix.height()
