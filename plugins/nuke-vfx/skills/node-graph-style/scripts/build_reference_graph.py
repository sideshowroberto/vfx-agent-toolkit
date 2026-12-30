"""Reference graph for the node-graph-style skill: a small comp built to the
house rules, with stand-in sources so it needs no files.

    import sys; sys.path.insert(0, r"<skill-dir>/scripts")
    import build_reference_graph as ref
    made = ref.build(0, 0)        # spine starts at centre (0, 0)

What it shows: vertical B spine, two A branches joining from the left through
elbow Dots, branch names on labelled Dots, a left-to-right CG pass breakout,
palette backdrops, default node names, hidden agent notes, a hand-off note.
"""

import nuke

import graph_style as gs

PASSES = ("diffuse", "specular", "sss", "refraction")


def _layers():
    for name in PASSES:
        nuke.Layer(name, ["%s.%s" % (name, c) for c in ("red", "green", "blue", "alpha")])


def build(x0=0, y0=0):
    _layers()
    col, row = gs.step()
    off = gs.branch_offset(["cg", "green screen"])
    bx = x0 - off                      # branch column
    made = {}

    # ---- spine: plate -------------------------------------------------
    plate = nuke.nodes.Constant(postage_stamp=False)
    plate["color"].setValue([0.18, 0.18, 0.18, 1])   # a list passed as a creation kwarg is stored as garbage text
    gs.label(plate, "plate (stand-in)")
    gs.place(plate, x0, y0)
    neutral = nuke.nodes.Grade()
    gs.label(neutral, "neutralise plate")
    gs.below(neutral, plate)

    # ---- branch 1: CG, passes broken out left to right ------------------
    cg_y = y0 + 2 * row
    cg = nuke.nodes.Constant(postage_stamp=False)
    cg["color"].setValue([0.05, 0.05, 0.05, 1])   # a list passed as a creation kwarg is stored as garbage text
    gs.label(cg, "CG render (stand-in)")
    add = nuke.nodes.AddChannels(channels=PASSES[0], channels2=PASSES[1],
                                 channels3=PASSES[2], channels4=PASSES[3])
    add["color"].setValue(0.2)
    gs.label(add, "stand-in passes")
    # the breakout must END on the branch column, so start it far enough left
    probe = gs.pass_breakout(cg, PASSES, 0, 0)
    width = gs.center(probe["out"])[0]
    for n in set(probe["nodes"]):
        nuke.delete(n)
    first_x = bx - width
    gs.place(cg, first_x, cg_y)
    gs.below(add, cg)
    rail_y = cg_y + 2 * row
    out = gs.pass_breakout(add, PASSES, first_x, rail_y)
    spec_shuffle = out["columns"]["specular"][1]
    gs.set_note(spec_shuffle, {"why": "specular kept separate for the highlight grade",
                               "source": "stand-in"})
    cg_bd = gs.backdrop(out["nodes"] + [cg, add], "CG pass breakout", "cg")
    cg_grade = nuke.nodes.Grade()
    gs.label(cg_grade, "match plate blacks")
    gs.below(cg_grade, out["out"], rows=2)
    cg_name = gs.branch_label(cg_grade, "cg")
    over_cg = nuke.nodes.Merge2(operation="over")
    gs.place(over_cg, x0, gs.center(cg_name)[1] + row)
    over_cg.setInput(0, neutral)
    gs.join(over_cg, cg_name)
    gs.tag(over_cg, "comp.cg_over")

    # ---- branch 2: green screen element ---------------------------------
    gs_y = gs.center(over_cg)[1] + row
    elem = nuke.nodes.Constant(postage_stamp=False)
    elem["color"].setValue([0.1, 0.6, 0.1, 1])   # a list passed as a creation kwarg is stored as garbage text
    gs.label(elem, "green screen element (stand-in)")
    gs.place(elem, bx, gs_y)
    keyer = nuke.nodes.Keyer(operation="green keyer")
    gs.below(keyer, elem, rows=gs.rows_for(gs.backdrop_header()))   # room for the title
    premult = nuke.nodes.Premult()
    gs.below(premult, keyer)
    key_bd = gs.backdrop([keyer, premult], "key", "key")
    # garbage matte: masks the BRANCH with a Merge set to mask, not the comp Merge
    roto = nuke.nodes.Roto()
    gs.label(roto, "garbage matte")
    gs.place(roto, bx - col, gs.center(premult)[1])
    hold = nuke.nodes.Merge2(operation="mask")
    gs.label(hold, "keep inside garbage matte")
    gs.below(hold, premult, rows=2)
    gs.join(hold, roto)
    gs_name = gs.branch_label(hold, "green screen")
    over_gs = nuke.nodes.Merge2(operation="over")
    gs.place(over_gs, x0, gs.center(gs_name)[1] + row)
    over_gs.setInput(0, over_cg)
    gs.join(over_gs, gs_name)
    gs.tag(over_gs, "comp.gs_over")
    gs.set_note(keyer, {"tool": "node-graph-style reference", "why": "green keyer on a flat stand-in",
                        "check": "replace with the shot's real key"})

    # ---- spine: look and output -----------------------------------------
    look = nuke.nodes.Grade()
    gs.label(look, "shot look")
    gs.below(look, over_gs)
    write = nuke.nodes.Write()
    gs.below(write, look, rows=gs.rows_for(gs.backdrop_header()))
    # note beside the Write, top edges level, both in one output backdrop
    note, out_bd = gs.handoff(write, "HAND-OFF\ndone: CG and green screen comped\n"
                              "to do: real key, final look\nquestions: none")

    made.update(plate=plate, cg=cg, write=write, over_cg=over_cg, over_gs=over_gs,
                keyer=keyer, backdrops=[cg_bd, key_bd, out_bd])
    return made
