"""nk_knob_diff - compare the knobs of every node in two saved .nk files.

    python nk_knob_diff.py before.nk after.nk [--json]

No Nuke needed, so it never locks an artist's session. Use it to prove that a
restyle (layout, default names, labels) changed nothing else: compare the
script with its backup (.nk~), its autosave, or the version before.

What it does
  - reads the top-level nodes of both files (Dots and Viewers left out)
  - pairs them by name; a node renamed by graph_style carries its old name in
    the hidden note ("was"), which is followed
  - compares every knob written to the file, Node-tab knobs included (label,
    disable, hide_input ...), leaving out name, position, size, selection, the
    input count and graph_style's own hidden knobs
  - reports per node which knobs differ, plus Groups whose inner nodes differ

Expect noise that is not the restyle: Nuke drops or adds default colourspace
lines inside Groups between saves, and pipeline tools re-stamp their own
knobs on publish nodes. The knob names are listed so you can tell.
Exit code 0 = ran (read the report), 2 = a file could not be read.
"""
import collections
import json
import re
import sys

START = re.compile(r"^([A-Za-z_][\w.]*) \{$")
KNOB = re.compile(r"^ ([A-Za-z_][\w.]*)(?: (.*))?$")
SKIP_KNOBS = {"name", "xpos", "ypos", "selected", "bdwidth", "bdheight", "inputs",
              "agent_id", "agent_note"}
SKIP_CLASSES = {"Dot", "Viewer", "Root"}
GROUP_CLASSES = ("Group", "LiveGroup")
VOLATILE_INNER = re.compile(r"^(set N[0-9a-f]+ \[stack 0\]|push \$N[0-9a-f]+)$")
WAS = re.compile(r'\\"was\\": \\"([^\\"]+)\\"')


def read_nodes(path):
    """{name: {"cls", "knobs", "inner", "was"}} for the top-level nodes."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.read().split("\n")
    nodes, i = {}, 0
    while i < len(lines):
        match = START.match(lines[i])
        if not match:
            i += 1
            continue
        cls, body = match.group(1), []
        i += 1
        while i < len(lines) and lines[i] != "}":
            body.append(lines[i])
            i += 1
        i += 1
        inner = []
        if cls in GROUP_CLASSES:
            while i < len(lines) and lines[i] != "end_group":
                if not VOLATILE_INNER.match(lines[i].strip()):
                    inner.append(lines[i])
                i += 1
        if cls in SKIP_CLASSES:
            continue
        knobs, current, note = collections.OrderedDict(), None, ""
        for line in body:
            m = KNOB.match(line)
            if m and not line.startswith("  "):
                current = m.group(1)
                value = m.group(2) or ""
                if current == "addUserKnob":
                    if not re.search(r"\b(agent|agent_id|agent_note)\b", value):
                        knobs.setdefault("addUserKnob", []).append(value)
                    current = None
                    continue
                if current == "agent_note":
                    note = value
                knobs[current] = value
            elif current is not None:
                knobs[current] += "\n" + line
        name = knobs.get("name")
        if name is None:
            continue
        was = WAS.search(note)
        nodes[name] = {"cls": cls, "inner": "\n".join(inner), "was": was.group(1) if was else None,
                       "knobs": dict((k, v) for k, v in knobs.items() if k not in SKIP_KNOBS)}
    return nodes


def diff(before, after):
    rename = dict((v["was"], name) for name, v in after.items() if v["was"])
    report = {"before_nodes": len(before), "after_nodes": len(after), "renamed": len(rename),
              "identical": 0, "differ": [], "by_knob": {}, "gone": [], "new": [],
              "group_bodies_differ": []}
    seen = set()
    for name, a in before.items():
        new_name = rename.get(name, name)
        seen.add(new_name)
        b = after.get(new_name)
        if b is None:
            report["gone"].append(name)
            continue
        keys = set(a["knobs"]) | set(b["knobs"])
        changed = sorted(k for k in keys if a["knobs"].get(k) != b["knobs"].get(k))
        if a["inner"] != b["inner"]:
            report["group_bodies_differ"].append(new_name)
        if changed:
            report["differ"].append({"before": name, "after": new_name, "class": a["cls"], "knobs": changed})
            for k in changed:
                report["by_knob"][k] = report["by_knob"].get(k, 0) + 1
        else:
            report["identical"] += 1
    report["new"] = sorted([name, v["cls"]] for name, v in after.items() if name not in seen)
    return report


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__)
        return 2
    try:
        report = diff(read_nodes(args[0]), read_nodes(args[1]))
    except (IOError, OSError) as err:
        print("cannot read: %s" % err)
        return 2
    if "--json" in argv:
        print(json.dumps(report, indent=1))
        return 0
    print("nodes compared: %d before, %d after (%d renamed and followed)"
          % (report["before_nodes"], report["after_nodes"], report["renamed"]))
    print("identical: %d   differ: %d   gone: %d   new: %d"
          % (report["identical"], len(report["differ"]), len(report["gone"]), len(report["new"])))
    print("knobs that differ, by count: %s" % (report["by_knob"] or "none"))
    more = [d for d in report["differ"] if set(d["knobs"]) - {"label"}]
    print("differ in more than the label: %d" % len(more))
    for d in more[:60]:
        print("   %s (%s): %s" % (d["after"], d["class"], ", ".join(d["knobs"])))
    if report["gone"]:
        print("gone: %s" % ", ".join(report["gone"][:40]))
    if report["group_bodies_differ"]:
        print("Groups whose inner nodes differ: %s" % ", ".join(report["group_bodies_differ"][:40]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
