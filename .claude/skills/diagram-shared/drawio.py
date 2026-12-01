#!/usr/bin/env python3
"""draw.io toolkit for the diagram skills. Python standard library only. Layout uses the
vendored ELK (vendor/elk) run by `node`, or by VS Code's built-in runtime if node is absent.

  Look at code
    drawio.py inventory [REPO] [--json]       every source file, tagged test/empty
    drawio.py deps      [REPO] [--json]       import graph (Python, JS/TS)

  Make or change a diagram
    drawio.py build  SPEC.json FILE [--repo DIR] [--force | --append]
    drawio.py annotate FILE NODE [--files a,b] [--desc TEXT] [--kind K] [--link PAGE] [--rows]
    drawio.py read   FILE [--page ID]
    drawio.py check  FILE [--repo DIR]        diagram vs code: missing files, imports vs arrows

  Color a diagram by run results
    drawio.py run    FILE [--repo DIR] [--out DIR] -- COMMAND ...
    drawio.py status FILE [--log LOG] [--fail X,Y] [--path X,Y] [--ran-file F] [--pass X,Y|rest]
    drawio.py status FILE --reset

See conventions.md (same folder) for the rules and the spec format.
"""
import argparse
import ast
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- styles

NODE_BASE = "rounded=1;whiteSpace=wrap;html=1;arcSize=12;"
KIND_STYLE = {
    "component": NODE_BASE,
    "store": "shape=cylinder3;boundedLbl=1;size=8;whiteSpace=wrap;html=1;",
    "external": NODE_BASE + "dashed=1;",
}
SYSTEM_STYLE = ("swimlane;html=1;whiteSpace=wrap;childLayout=stackLayout;horizontal=1;"
                "horizontalStack=0;resizeParent=1;resizeParentMax=0;resizeLast=0;"
                "collapsible=1;marginBottom=0;startSize=34;rounded=1;arcSize=4;"
                "fontStyle=1;strokeWidth=2;swimlaneFillColor=#FFFFFF;")
ROW_STYLE = ("text;html=1;align=left;verticalAlign=middle;spacingLeft=10;spacingRight=4;"
             "overflow=hidden;rotatable=0;points=[[0,0.5],[1,0.5]];portConstraint=eastwest;"
             "fontSize=11;fontFamily=monospace;strokeColor=none;")
GROUP_STYLE = ("swimlane;html=1;whiteSpace=wrap;startSize=26;collapsible=1;dashed=1;"
               "align=left;spacingLeft=8;fontStyle=0;fontSize=11;fillColor=none;"
               "swimlaneFillColor=none;strokeColor=#CBD5E1;fontColor=#64748B;")
EDGE_STYLE = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;"
              "strokeColor=#94A3B8;strokeWidth=1.5;fontColor=#475569;fontSize=11;"
              "labelBackgroundColor=#FFFFFF;")
COLORS = {  # fill, stroke, font
    "neutral": ("#FFFFFF", "#94A3B8", "#1E293B"),
    "failed": ("#FEE2E2", "#DC2626", "#7F1D1D"),
    "path": ("#FFEDD5", "#EA580C", "#7C2D12"),
    "blocked": ("#FEF9C3", "#CA8A04", "#713F12"),
    "passed": ("#DCFCE7", "#16A34A", "#14532D"),
    "notrun": ("#E2E8F0", "#64748B", "#475569"),
    "untested": ("#F8FAFC", "#CBD5E1", "#94A3B8"),
}
# Worst first. A box holding several files takes the worst state among them.
RANK = ["failed", "path", "blocked", "passed", "notrun", "untested"]
MEANING = {
    "failed": "red     where the error started",
    "path": "orange  the error passed through",
    "blocked": "yellow  relies on a red/orange file",
    "passed": "green   ran without error",
    "notrun": "gray    never ran",
    "untested": "faded   no run data",
}
KINDS = ("component", "system", "external", "store")
ROW_H, SYS_HEAD, MARGIN = 24, 34, 40
DATA_KEYS = ("kind", "files", "desc", "hub", "imports", "status")


def set_style(style, **kv):
    parts = [p for p in style.split(";") if p]
    keys = [p.split("=", 1)[0] for p in parts]
    for k, v in kv.items():
        if k in keys:
            parts[keys.index(k)] = f"{k}={v}"
        else:
            parts.append(f"{k}={v}")
    return ";".join(parts) + ";"


def color_style(style, status, row=False):
    fill, stroke, font = COLORS[status]
    if row:  # file rows inside a system box: no border
        return set_style(style, fillColor=fill, fontColor=font)
    if "swimlane" in style:
        return set_style(style, fillColor=fill, strokeColor=stroke, fontColor=font,
                         swimlaneFillColor="#FFFFFF")
    return set_style(style, fillColor=fill, strokeColor=stroke, fontColor=font)


def slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "x"


# ---------------------------------------------------------------- repo scanning

CODE_EXT = {
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".c", ".h", ".cc", ".cpp", ".cxx",
    ".hpp", ".cs", ".rb", ".php", ".swift", ".m", ".mm", ".lua", ".r", ".jl", ".dart",
    ".sh", ".bash", ".zsh", ".ps1", ".sql",
}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "dist", "build", "target",
             "site-packages", "coverage", "htmlcov"}
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|_test\.[^/]+$|"
                     r"\.(test|spec)\.[^/]+$|(^|/)conftest\.py$")


def skipped(rel):
    parts = rel.split("/")
    return any(p in SKIP_DIRS or p.startswith(".") for p in parts)


def repo_files(root):
    """Repo-relative paths of all files, honoring .gitignore when it's a git repo."""
    root = os.path.abspath(root)
    files = None
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard"],
                             capture_output=True, text=True, check=True)
        files = [f for f in out.stdout.splitlines() if os.path.isfile(os.path.join(root, f))]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for dp, dns, fns in os.walk(root):
            rel_dir = os.path.relpath(dp, root).replace("\\", "/")
            dns[:] = [d for d in dns if not skipped(d)]
            for fn in fns:
                files.append(fn if rel_dir == "." else f"{rel_dir}/{fn}")
    return sorted(f.replace("\\", "/") for f in files if not skipped(f.replace("\\", "/")))


def is_code(rel):
    return os.path.splitext(rel)[1].lower() in CODE_EXT


def is_empty(root, rel):
    try:
        text = Path(root, rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith(("#", "//")):
            return False
    return True


def inventory(root):
    code, other = [], []
    for f in repo_files(root):
        if is_code(f):
            code.append({"path": f, "test": bool(TEST_RE.search(f)), "empty": is_empty(root, f)})
        else:
            other.append(f)
    return code, other


def _py_deps(root, rel, fileset):
    try:
        tree = ast.parse(Path(root, rel).read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError, OSError):
        return set()
    here = os.path.dirname(rel)
    bases = list(dict.fromkeys(["", here + "/" if here else "", "src/"]))

    def resolve(mod, base_list):
        for b in base_list:
            p = b + mod.replace(".", "/")
            for cand in (p + ".py", p + "/__init__.py"):
                if cand in fileset:
                    return cand
        return None

    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                hit = resolve(a.name, bases)
                if hit:
                    found.add(hit)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                pkg = here.split("/") if here else []
                pkg = pkg[:len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                base_list = ["/".join(pkg) + "/" if pkg else ""]
            else:
                base_list = bases
            mod = node.module or ""
            for a in node.names:
                sub = f"{mod}.{a.name}" if mod else a.name
                hit = resolve(sub, base_list) or (resolve(mod, base_list) if mod else None)
                if hit:
                    found.add(hit)
    found.discard(rel)
    return found


JS_IMPORT = re.compile(r"""(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]|"""
                       r"""import\s*['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)|"""
                       r"""require\(\s*['"]([^'"]+)['"]\s*\)""")
JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")


def _js_deps(root, rel, fileset):
    try:
        text = Path(root, rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    found = set()
    for m in JS_IMPORT.finditer(text):
        spec = next(g for g in m.groups() if g)
        if not spec.startswith("."):
            continue
        p = os.path.normpath(os.path.join(os.path.dirname(rel), spec)).replace("\\", "/")
        for cand in [p] + [p + e for e in JS_EXT] + [f"{p}/index{e}" for e in JS_EXT]:
            if cand in fileset:
                found.add(cand)
                break
    found.discard(rel)
    return found


def deps(root):
    """{file: sorted list of repo files it imports}. Python and JS/TS only."""
    files = [f for f in repo_files(root) if is_code(f)]
    fileset = set(files)
    out = {}
    for f in files:
        ext = os.path.splitext(f)[1].lower()
        if ext == ".py":
            out[f] = sorted(_py_deps(root, f, fileset))
        elif ext in JS_EXT:
            out[f] = sorted(_js_deps(root, f, fileset))
    return out


def importers(dep_map):
    users = defaultdict(set)
    for f, imps in dep_map.items():
        for i in imps:
            users[i].add(f)
    return users


def cmd_inventory(args):
    code, other = inventory(args.repo)
    if args.json:
        print(json.dumps({"code": code, "other": other}, indent=1))
        return
    print(f"code files ({len(code)}):")
    for c in code:
        tags = [t for t in ("test", "empty") if c[t]]
        print(f"  {c['path']}" + (f"  [{', '.join(tags)}]" if tags else ""))
    print(f"\nother files ({len(other)}): config, docs, assets. Not boxes unless they matter.")
    for o in other:
        print(f"  {o}")


def cmd_deps(args):
    dep_map = deps(args.repo)
    if args.json:
        print(json.dumps(dep_map, indent=1))
        return
    print("imports (B imports A means B relies on A; info usually flows A -> B):")
    for f, imps in dep_map.items():
        if imps:
            print(f"  {f} imports {', '.join(imps)}")
    users = importers(dep_map)
    ranked = sorted(users.items(), key=lambda kv: -len(kv[1]))
    if ranked:
        print("\nused by (hub candidates at the top):")
        for f, us in ranked[:15]:
            print(f"  {len(us):3d}  {f}")
    print("\nlanguages scanned: Python, JS/TS. Other languages need imports read by hand.")


# ---------------------------------------------------------------- file io

def load(path):
    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag == "mxGraphModel":  # bare model: wrap as a one-page file
        mxfile = ET.Element("mxfile")
        d = ET.SubElement(mxfile, "diagram", id="page-1", name="Page-1")
        d.append(root)
        tree = ET.ElementTree(mxfile)
    for d in tree.getroot().iter("diagram"):
        if d.find("mxGraphModel") is None and (d.text or "").strip():
            raw = zlib.decompress(base64.b64decode(d.text.strip()), -15)
            d.append(ET.fromstring(urllib.parse.unquote(raw.decode("utf-8"))))
            d.text = None
    return tree


def save(tree, path):
    ET.indent(tree, space="  ")
    tree.write(path, encoding="unicode")


def split_files(value):
    return [norm(f) for f in (value or "").split(",") if f.strip()]


class Page:
    """Nodes and edges of one <diagram>, keyed by cell id."""

    def __init__(self, diagram):
        self.diagram = diagram
        self.id = diagram.get("id")
        self.name = diagram.get("name")
        self.root = diagram.find("mxGraphModel/root")
        self.nodes, self.edges, self.notes = {}, {}, []
        self.layer = None
        edge_labels = defaultdict(list)
        tops = set()
        for el in self.root:
            cell = el if el.tag == "mxCell" else el.find("mxCell")
            if cell is not None and not cell.get("parent"):
                tops.add(el.get("id"))
        layers = set()
        for el in self.root:
            cell = el if el.tag == "mxCell" else el.find("mxCell")
            if cell is None:
                continue
            cid = el.get("id")
            style = cell.get("style") or ""
            label = clean(el.get("label") if el.tag != "mxCell" else el.get("value"))
            if cid in tops or cell.get("parent") in tops:
                layers.add(cid)
                if cell.get("parent") in tops and self.layer is None:
                    self.layer = cid
            elif cell.get("edge") == "1":
                self.edges[cid] = {"from": cell.get("source"), "to": cell.get("target"),
                                   "label": label, "basis": el.get("basis") or "", "el": el}
            elif "edgeLabel" in style and cell.get("vertex") == "1":
                edge_labels[cell.get("parent")].append(label)
            elif cell.get("vertex") == "1":
                if style.startswith("text;") and el.tag == "mxCell":
                    self.notes.append(label)
                    continue
                data = {k: el.get(k) for k in DATA_KEYS if el.get(k)}
                link = el.get("link") or ""
                if link.startswith("data:page/id,"):
                    data["page"] = link.split(",", 1)[1]
                files = split_files(data.get("files"))
                kind = data.get("kind") or ("system" if len(files) > 1 else "component")
                self.nodes[cid] = {"label": label, "parent": cell.get("parent"), "data": data,
                                   "files": files, "kind": kind, "el": el, "cell": cell}
        for eid, labels in edge_labels.items():
            if eid in self.edges:
                self.edges[eid]["label"] = " ".join(filter(None, [self.edges[eid]["label"], *labels]))
        for n in self.nodes.values():
            if n["parent"] in layers:
                n["parent"] = None

    def wrap(self, nid):
        """Turn a bare <mxCell> vertex into <object> so it can hold data. Returns it."""
        n = self.nodes[nid]
        el = n["el"]
        if el.tag == "object":
            return el
        idx = list(self.root).index(el)
        obj = ET.Element("object", {"id": nid, "label": el.get("value") or ""})
        self.root.remove(el)
        for k in ("id", "value"):
            el.attrib.pop(k, None)
        obj.append(el)
        self.root.insert(idx, obj)
        n["el"], n["cell"] = obj, el
        return obj


def clean(text):
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>|</div>|</p>", " / ", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\s+", " ", text).strip(" /")


def pages(tree):
    return [Page(d) for d in tree.getroot().iter("diagram")]


def page_files(page):
    """Single-file boxes on a page (not system rows)."""
    return {n["files"][0]: nid for nid, n in page.nodes.items()
            if len(n["files"]) == 1 and n["kind"] not in ("system", "row")}


# ---------------------------------------------------------------- read

def cmd_read(args):
    tree = load(args.file)
    all_pages = pages(tree)
    print(f"{args.file}: {len(all_pages)} page(s)")
    for p in all_pages:
        if args.page and args.page not in (p.id, p.name):
            continue
        print(f"\n== {p.name} [{p.id}]")
        row_status = defaultdict(dict)
        for nid, n in p.nodes.items():
            if n["kind"] == "row" and n["parent"]:
                row_status[n["parent"]][n["files"][0] if n["files"] else n["label"]] = n["data"].get("status")
        for nid, n in p.nodes.items():
            if n["kind"] in ("row",):
                continue
            extra = []
            if n["kind"] not in ("component",):
                extra.append(n["kind"])
            for k, v in n["data"].items():
                if k in ("kind",):
                    continue
                if k == "files" and row_status.get(nid):
                    v = ", ".join(f + (f" [{s}]" if s else "") for f, s in row_status[nid].items())
                extra.append(f"{k}: {v}")
            if n["parent"]:
                extra.append(f"in: {n['parent']}")
            print(f"  [{nid}] {n['label'] or '(no label)'}" + ("  | " + "  | ".join(extra) if extra else ""))
        for e in p.edges.values():
            src = e["from"] or "(unconnected)"
            dst = e["to"] or "(unconnected)"
            tag = f"  ({e['basis']})" if e["basis"] else ""
            print(f"  {src} -> {dst}" + (f" : {e['label']}" if e["label"] else "") + tag)
        for note in p.notes:
            print(f"  note: {note}")


# ---------------------------------------------------------------- layout

def text_size(lines, min_w=180, max_w=340):
    longest = max((len(l) for l in lines), default=10)
    return max(min_w, min(max_w, 7 * longest + 32)), max(60, 18 * len(lines) + 26)


def js_runtime():
    """A JavaScript runtime for ELK: `node` if installed, else VS Code's own (Electron run as
    Node), so nothing has to be installed beyond VS Code. Returns (argv, extra env) or None."""
    node = shutil.which("node")
    if node:
        return [node], {}
    candidates = []
    if os.environ.get("VSCODE_GIT_ASKPASS_NODE"):  # set in VS Code's integrated terminal
        candidates.append(os.environ["VSCODE_GIT_ASKPASS_NODE"])
    for cli in ("code", "code-insiders", "codium"):
        found = shutil.which(cli)
        if not found:
            continue
        bin_dir = Path(found).resolve().parent  # .../bin
        candidates += [
            bin_dir.parent / "code", bin_dir.parent / "code-insiders", bin_dir.parent / "codium",  # Linux
            bin_dir.parent / "Code.exe", bin_dir.parent / "Code - Insiders.exe",  # Windows
            bin_dir.parent.parent.parent / "MacOS" / "Electron",  # macOS (.../Resources/app/bin)
            bin_dir.parent.parent.parent / "MacOS" / "Code",
        ]
    local = os.environ.get("LOCALAPPDATA", "")
    candidates += [
        "/usr/share/code/code", "/snap/code/current/usr/share/code/code",
        "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        "/Applications/Visual Studio Code.app/Contents/MacOS/Code",
        os.path.join(local, "Programs", "Microsoft VS Code", "Code.exe") if local else "",
    ]
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return [str(c)], {"ELECTRON_RUN_AS_NODE": "1"}
    return None


def elk_run(graph):
    runtime = js_runtime()
    if runtime is None or not (HERE / "vendor" / "elk" / "elk.bundled.js").exists():
        return None
    argv, extra = runtime
    try:
        p = subprocess.run(argv + [str(HERE / "elk_layout.js")], input=json.dumps(graph),
                           capture_output=True, text=True, timeout=120, env={**os.environ, **extra})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        print("ELK layout failed, using the simple layout:\n" + p.stderr[-500:], file=sys.stderr)
        return None
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return None


def layout_page(nodes, edges, group_of, sizes):
    """Returns (boxes, routes, engine).
    boxes: id -> (x, y, w, h) relative to the parent (layer or group), plus absolute in boxes_abs.
    routes: edge index -> dict(points=[(x,y)], start=(x,y), end=(x,y), label=(x,y)) absolute."""
    groups = sorted(set(group_of.values()))
    children, gkids = [], defaultdict(list)
    for n in nodes:
        w, h = sizes[n["id"]]
        item = {"id": n["id"], "width": w, "height": h}
        (gkids[group_of[n["id"]]] if n["id"] in group_of else children).append(item)
    for g in groups:
        children.append({"id": g, "children": gkids[g],
                         "layoutOptions": {"elk.padding": "[top=46,left=24,bottom=24,right=24]"}})
    elk_edges = []
    for i, e in enumerate(edges):
        item = {"id": f"e{i}", "sources": [e["from"]], "targets": [e["to"]]}
        if e.get("label"):
            item["labels"] = [{"text": e["label"], "width": 6.5 * len(e["label"]) + 8, "height": 16}]
        elk_edges.append(item)
    graph = {"id": "root", "children": children, "edges": elk_edges, "layoutOptions": {
        "elk.algorithm": "layered", "elk.direction": "RIGHT",
        "elk.hierarchyHandling": "INCLUDE_CHILDREN", "elk.edgeRouting": "ORTHOGONAL",
        "elk.layered.spacing.nodeNodeBetweenLayers": "70", "elk.spacing.nodeNode": "36",
        "elk.spacing.edgeNode": "20", "elk.spacing.edgeEdge": "12",
        "elk.spacing.componentComponent": "70",
        "elk.layered.spacing.edgeNodeBetweenLayers": "20",
        "elk.edgeLabels.placement": "CENTER",
        "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    }}
    res = elk_run(graph)
    if res is None:
        return simple_layout(nodes, edges, group_of, sizes) + ("simple",)
    boxes, absolute = {}, {"root": (0.0, 0.0)}

    def walk(item, ox, oy):
        for c in item.get("children", []):
            boxes[c["id"]] = (c["x"] + (MARGIN if item["id"] == "root" else 0),
                              c["y"] + (MARGIN if item["id"] == "root" else 0), c["width"], c["height"])
            absolute[c["id"]] = (ox + c["x"], oy + c["y"])
            walk(c, ox + c["x"], oy + c["y"])

    walk(res, 0.0, 0.0)
    routes = {}
    for e in res.get("edges", []):
        ox, oy = absolute.get(e.get("container", "root"), (0.0, 0.0))
        sec = (e.get("sections") or [None])[0]
        if not sec:
            continue
        sh = lambda p: (p["x"] + ox + MARGIN, p["y"] + oy + MARGIN)
        r = {"start": sh(sec["startPoint"]), "end": sh(sec["endPoint"]),
             "points": [sh(b) for b in sec.get("bendPoints", [])]}
        if e.get("labels"):
            lb = e["labels"][0]
            if "x" in lb:
                r["label"] = (lb["x"] + lb["width"] / 2 + ox + MARGIN, lb["y"] + lb["height"] / 2 + oy + MARGIN)
        routes[int(e["id"][1:])] = r
    abs_boxes = {k: (absolute[k][0] + MARGIN, absolute[k][1] + MARGIN, boxes[k][2], boxes[k][3])
                 for k in boxes}
    return boxes, abs_boxes, routes, "elk"


def simple_layout(nodes, edges, group_of, sizes):
    """Fallback: layered columns; a group is one block with its members in a grid."""
    items = [n["id"] for n in nodes if n["id"] not in group_of]
    groups = sorted(set(group_of.values()))
    gsize, inner = {}, {}
    for g in groups:
        kids = [n["id"] for n in nodes if group_of.get(n["id"]) == g]
        cols = 2 if len(kids) > 3 else 1
        cw = max(sizes[k][0] for k in kids)
        ch = max(sizes[k][1] for k in kids)
        for i, k in enumerate(kids):
            inner[k] = (24 + (i % cols) * (cw + 30), 46 + (i // cols) * (ch + 30))
        rows = (len(kids) + cols - 1) // cols
        gsize[g] = (48 + cols * cw + (cols - 1) * 30, 70 + rows * ch + (rows - 1) * 30)
        items.append(g)
    size = {**{k: v for k, v in sizes.items()}, **gsize}
    top = lambda nid: group_of.get(nid, nid)
    succ = defaultdict(set)
    for e in edges:
        a, b = top(e["from"]), top(e["to"])
        if a != b:
            succ[a].add(b)
    state, level = {}, {i: 0 for i in items}

    def dfs(u):
        state[u] = 1
        for v in succ[u]:
            if state.get(v) == 1:
                continue
            if v not in state:
                dfs(v)
        state[u] = 2

    for i in items:
        if i not in state:
            dfs(i)
    for _ in items:  # longest path, ignoring back edges by bounding iterations
        for u in items:
            for v in succ[u]:
                if level[v] < level[u] + 1 and level[u] + 1 < len(items):
                    level[v] = level[u] + 1
    cols = defaultdict(list)
    for i in items:
        cols[level[i]].append(i)
    boxes, x = {}, MARGIN
    for lv in sorted(cols):
        y = MARGIN
        for i in cols[lv]:
            boxes[i] = (x, y, *size[i])
            y += size[i][1] + 40
        x += max(size[i][0] for i in cols[lv]) + 110
    abs_boxes = dict(boxes)
    for k, (ix, iy) in inner.items():
        gx, gy, _, _ = boxes[group_of[k]]
        boxes[k] = (ix, iy, *sizes[k])
        abs_boxes[k] = (gx + ix, gy + iy, *sizes[k])
    return boxes, abs_boxes, {}


def polyline_mid(pts):
    segs = list(zip(pts, pts[1:]))
    total = sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in segs)
    half = total / 2
    for a, b in segs:
        d = abs(b[0] - a[0]) + abs(b[1] - a[1])
        if d >= half and d > 0:
            t = half / d
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        half -= d
    return pts[0]


# ---------------------------------------------------------------- build

def validate(spec, taken_ids, taken_pages):
    errors = []
    page_ids = {p["id"] for p in spec["pages"]} | taken_pages
    seen = set(taken_ids)
    owner = {}
    for p in spec["pages"]:
        if p["id"] in taken_pages:
            errors.append(f"page id {p['id']!r} already exists in the diagram")
        ids = {n["id"] for n in p["nodes"]}
        for n in p["nodes"]:
            nid, kind, files = n["id"], n.get("kind", "component"), n.get("files", [])
            if nid in seen:
                errors.append(f"duplicate node id {nid!r} (ids must be unique across pages)")
            seen.add(nid)
            if kind not in KINDS:
                errors.append(f"{nid}: unknown kind {kind!r} (use one of {', '.join(KINDS)})")
            if any(f.endswith("/") for f in files):
                errors.append(f"{nid}: list files, not folders ({', '.join(f for f in files if f.endswith('/'))})")
            if kind == "component" and len(files) != 1:
                errors.append(f"{nid}: a component box is exactly one file; it has {len(files)}. "
                              "Split it into one box per file.")
            if kind == "system" and not files:
                errors.append(f"{nid}: a system box must list its files")
            if kind in ("external", "store") and len(files) > 1:
                errors.append(f"{nid}: an {kind} box holds at most one file")
            if kind == "component":
                f = norm(files[0]) if files else None
                if f in owner and owner[f] != p["id"]:
                    errors.append(f"{f} is a component on pages {owner[f]!r} and {p['id']!r}; "
                                  "draw it once and use kind external (a reference) elsewhere")
                owner[f] = p["id"]
            if n.get("page") and n["page"] not in page_ids:
                errors.append(f"{nid}: links to unknown page {n['page']!r}")
        for e in p.get("edges", []):
            if e["from"] not in ids or e["to"] not in ids:
                errors.append(f"edge {e['from']}->{e['to']} on page {p['id']!r} uses a node not on that page")
    if errors:
        sys.exit("spec errors:\n  " + "\n  ".join(errors))


def build_page(mxfile, p, imports, users):
    pid = p["id"]
    d = ET.SubElement(mxfile, "diagram", id=pid, name=p.get("name", pid))
    model = ET.SubElement(d, "mxGraphModel", grid="1", gridSize="10", guides="1", tooltips="1",
                          connect="1", arrows="1", fold="1", page="1", pageScale="1",
                          pageWidth="1100", pageHeight="850", math="0", shadow="0")
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", id=f"{pid}-0")
    layer = f"{pid}-1"
    ET.SubElement(root, "mxCell", id=layer, parent=f"{pid}-0")
    nodes, edges = p["nodes"], p.get("edges", [])

    group_ids = {}
    group_of = {}
    for n in nodes:
        if n.get("group"):
            g = group_ids.setdefault(n["group"], f"{pid}.group.{slug(n['group'])}")
            group_of[n["id"]] = g

    labels, sizes = {}, {}
    for n in nodes:
        kind, files = n.get("kind", "component"), [norm(f) for f in n.get("files", [])]
        if kind == "system":
            w = max(240, min(400, 7 * max(len(f) for f in files) + 40))
            labels[n["id"]] = [n["label"]]
            sizes[n["id"]] = (w, SYS_HEAD + ROW_H * len(files))
            continue
        lines = n["label"].split("\n")
        if len(files) == 1 and files[0] not in n["label"]:
            lines.append(files[0])
        if n.get("hub") and files:
            lines.append(f"used by {len(users.get(files[0], ()))} files")
        labels[n["id"]] = lines
        sizes[n["id"]] = text_size(lines)

    boxes, abs_boxes, routes, engine = layout_page(nodes, edges, group_of, sizes)
    width = max((x + w for x, y, w, h in abs_boxes.values()), default=1000) + MARGIN
    height = max((y + h for x, y, w, h in abs_boxes.values()), default=800) + MARGIN
    model.set("pageWidth", str(int(max(1100, width))))
    model.set("pageHeight", str(int(max(850, height))))

    def geom(cell, box):
        x, y, w, h = box
        ET.SubElement(cell, "mxGeometry", x=str(round(x)), y=str(round(y)), width=str(round(w)),
                      height=str(round(h)), **{"as": "geometry"})

    for gname, gid in group_ids.items():
        obj = ET.SubElement(root, "object", {"id": gid, "label": html.escape(gname), "kind": "group"})
        cell = ET.SubElement(obj, "mxCell", vertex="1", parent=layer, style=GROUP_STYLE)
        geom(cell, boxes[gid])

    for n in nodes:
        nid, kind = n["id"], n.get("kind", "component")
        files = [norm(f) for f in n.get("files", [])]
        attrs = {"id": nid, "kind": kind,
                 "label": "<br>".join(html.escape(l) for l in labels[nid])}
        if files:
            attrs["files"] = ", ".join(files)
        if n.get("desc"):
            attrs["desc"] = n["desc"]
        if n.get("hub"):
            attrs["hub"] = "1"
        if len(files) == 1 and imports.get(files[0]):
            attrs["imports"] = ", ".join(imports[files[0]])
        tip = "\n".join(filter(None, [n.get("desc"), ", ".join(files)]))
        if tip:
            attrs["tooltip"] = tip
        style = SYSTEM_STYLE if kind == "system" else KIND_STYLE[kind]
        if n.get("page"):
            attrs["link"] = f"data:page/id,{n['page']}"
            if kind != "system":
                style += "fontStyle=1;strokeWidth=2;"
        if n.get("hub"):
            style += "strokeWidth=2;dashed=1;dashPattern=1 3;"
        obj = ET.SubElement(root, "object", attrs)
        parent = group_of.get(nid, layer)
        cell = ET.SubElement(obj, "mxCell", vertex="1", parent=parent,
                             style=color_style(style, "neutral"))
        geom(cell, boxes[nid])
        if kind == "system":
            w = boxes[nid][2]
            for i, f in enumerate(files):
                row = ET.SubElement(root, "object", {"id": f"{nid}:{f}", "label": html.escape(f),
                                                     "kind": "row", "files": f, "tooltip": f})
                rc = ET.SubElement(row, "mxCell", vertex="1", parent=nid,
                                   style=color_style(ROW_STYLE, "neutral", row=True))
                geom(rc, (0, SYS_HEAD + i * ROW_H, w, ROW_H))

    for i, e in enumerate(edges):
        style = EDGE_STYLE + ("dashed=1;" if e.get("basis") == "judgment" else "")
        r = routes.get(i)
        if r:
            for end, key in (("exit", "start"), ("entry", "end")):
                bx, by, bw, bh = abs_boxes[e["from"] if end == "exit" else e["to"]]
                px, py = r[key]
                fx = min(1, max(0, (px - bx) / bw)) if bw else 0.5
                fy = min(1, max(0, (py - by) / bh)) if bh else 0.5
                style += f"{end}X={fx:.3f};{end}Y={fy:.3f};{end}Dx=0;{end}Dy=0;"
        eid = f"{pid}-e{i + 1}"
        if e.get("basis"):
            holder = ET.SubElement(root, "object", {"id": eid, "label": html.escape(e.get("label", "")),
                                                    "basis": e["basis"]})
            cell = ET.SubElement(holder, "mxCell", edge="1", parent=layer, source=e["from"],
                                 target=e["to"], style=style)
        else:
            cell = ET.SubElement(root, "mxCell", id=eid, edge="1", parent=layer, source=e["from"],
                                 target=e["to"], style=style, value=html.escape(e.get("label", "")))
        g = ET.SubElement(cell, "mxGeometry", relative="1", **{"as": "geometry"})
        if r:
            if r["points"]:
                arr = ET.SubElement(g, "Array", **{"as": "points"})
                for x, y in r["points"]:
                    ET.SubElement(arr, "mxPoint", x=str(round(x)), y=str(round(y)))
            if r.get("label"):
                mx, my = polyline_mid([r["start"], *r["points"], r["end"]])
                lx, ly = r["label"]
                ET.SubElement(g, "mxPoint", x=str(round(lx - mx)), y=str(round(ly - my)),
                              **{"as": "offset"})
    return engine


def cmd_build(args):
    with open(args.spec, encoding="utf-8") as f:
        spec = json.load(f)
    if args.append:
        tree = load(args.out)
        mxfile = tree.getroot()
        existing = pages(tree)
        taken_ids = {el.get("id") for d in mxfile.iter("diagram") for el in d.iter() if el.get("id")}
        validate(spec, taken_ids, {p.id for p in existing})
    else:
        if os.path.exists(args.out) and not args.force:
            sys.exit(f"{args.out} exists; pass --force to overwrite it or --append to add pages")
        validate(spec, set(), set())
        mxfile = ET.Element("mxfile", host="diagram-skills")
        tree = ET.ElementTree(mxfile)

    dep_map = deps(args.repo) if args.repo else {}
    for p in spec["pages"]:  # a design can state planned imports directly
        for n in p["nodes"]:
            if n.get("imports") and len(n.get("files", [])) == 1:
                f = norm(n["files"][0])
                dep_map[f] = sorted(set(dep_map.get(f, [])) | {norm(i) for i in n["imports"]})
    users = importers(dep_map)
    engines = {build_page(mxfile, p, dep_map, users) for p in spec["pages"]}
    save(tree, args.out)
    n_nodes = sum(len(p["nodes"]) for p in spec["pages"])
    verb = "added to" if args.append else "wrote"
    print(f"{verb} {args.out}: {len(spec['pages'])} page(s), {n_nodes} node(s), layout: {', '.join(sorted(engines))}")
    if "simple" in engines:
        print("note: no JavaScript runtime found (node or VS Code); used the simple layout")
    if args.repo:
        on_disk = set(repo_files(args.repo))
        planned = sorted({norm(f) for p in spec["pages"] for n in p["nodes"] for f in n.get("files", [])}
                         - on_disk)
        if planned:
            print("not on disk yet: " + ", ".join(planned))


# ---------------------------------------------------------------- annotate

def cmd_annotate(args):
    tree = load(args.file)
    target = None
    for p in pages(tree):
        if args.node in p.nodes:
            target = p
            break
    if target is None:
        sys.exit(f"no node {args.node!r}; run `read` to see node ids")
    p, n = target, target.nodes[args.node]
    obj = p.wrap(args.node)
    cell = n["cell"]
    if args.files is not None:
        obj.set("files", ", ".join(split_files(args.files)))
    if args.desc is not None:
        obj.set("desc", args.desc)
    if args.kind:
        obj.set("kind", args.kind)
    if args.link:
        obj.set("link", f"data:page/id,{args.link}")
    tip = "\n".join(filter(None, [obj.get("desc"), obj.get("files")]))
    if tip:
        obj.set("tooltip", tip)
    if args.rows:
        files = split_files(obj.get("files"))
        if not files:
            sys.exit("--rows needs --files")
        obj.set("kind", "system")
        old = cell.get("style") or ""
        keep = {k: v for k, v in (kv.split("=", 1) for kv in old.split(";") if "=" in kv)
                if k in ("fillColor", "strokeColor", "fontColor")}
        cell.set("style", set_style(SYSTEM_STYLE, **keep) if keep else color_style(SYSTEM_STYLE, "neutral"))
        g = cell.find("mxGeometry")
        w = max(float(g.get("width", 240)), 7 * max(len(f) for f in files) + 40)
        g.set("width", str(round(w)))
        g.set("height", str(SYS_HEAD + ROW_H * len(files)))
        for rid, rn in list(p.nodes.items()):
            if rn["parent"] == args.node and rn["kind"] == "row":
                p.root.remove(rn["el"])
        idx = list(p.root).index(obj) + 1
        for i, f in enumerate(files):
            row = ET.Element("object", {"id": f"{args.node}:{f}", "label": html.escape(f),
                                        "kind": "row", "files": f, "tooltip": f})
            rc = ET.SubElement(row, "mxCell", vertex="1", parent=args.node,
                               style=color_style(ROW_STYLE, "neutral", row=True))
            ET.SubElement(rc, "mxGeometry", x="0", y=str(SYS_HEAD + i * ROW_H), width=str(round(w)),
                          height=str(ROW_H), **{"as": "geometry"})
            p.root.insert(idx + i, row)
    save(tree, args.file)
    print(f"updated {args.node} on page {p.name!r}")


# ---------------------------------------------------------------- failure parsing

PY_FRAME = re.compile(r'^\s*File "(.+?)", line (\d+)(?:, in (.+))?')
PYTEST_FRAME = re.compile(r"^([^\s:][^:]*\.[A-Za-z]+):(\d+): (.*)$")
PYTEST_SECTION = re.compile(r"^_{3,} .* _{3,}$")
NODE_FRAME = re.compile(r"^\s+at (?:.*? \()?((?:[A-Za-z]:)?[^():]+):(\d+):\d+\)?\s*$")
CAUSE = "The above exception was the direct cause of the following exception:"


def to_rel(path, repo):
    """Repo-relative path if `path` is a project file, else None."""
    path = path.strip()
    if not path or path.startswith("<") or path.startswith("node:"):
        return None
    p = path if os.path.isabs(path) else os.path.join(repo, path)
    p = os.path.normpath(p)
    rel = os.path.relpath(p, repo).replace("\\", "/")
    if rel.startswith("../") or skipped(rel):
        return None
    return rel


def parse_failures(text, repo):
    """Deterministically find failures in run output.
    Returns [{"origin": (file, line), "path": [(file, line)], "error": str, "format": str}]."""
    repo = os.path.abspath(repo)
    lines = text.splitlines()
    failures = []

    # Python tracebacks. "raise X from Y" chains join one failure; "during handling" starts a new one.
    i, chain_to = 0, None
    while i < len(lines):
        if not lines[i].startswith("Traceback (most recent call last)"):
            i += 1
            continue
        frames, j = [], i + 1
        while j < len(lines):
            m = PY_FRAME.match(lines[j])
            if m:
                frames.append((m.group(1), int(m.group(2))))
            elif lines[j] and not lines[j][0].isspace():
                break
            j += 1
        error = lines[j].strip() if j < len(lines) else ""
        proj = [(r, ln) for f, ln in frames if (r := to_rel(f, repo))]
        if chain_to is not None and proj:
            chain_to["path"].extend(fr for fr in proj if fr != chain_to["origin"])
        elif proj:
            failures.append({"origin": proj[-1], "path": proj[:-1], "error": error, "format": "python"})
        k = j + 1
        while k < len(lines) and not lines[k].strip():
            k += 1
        chain_to = failures[-1] if (k < len(lines) and lines[k].strip() == CAUSE and failures) else None
        i = j + 1

    # pytest's own traceback format, one section per failing test.
    sections, cur = [], None
    for line in lines:
        if PYTEST_SECTION.match(line):
            cur = []
            sections.append(cur)
        elif cur is not None:
            cur.append(line)
    for sec in sections:
        frames, error = [], ""
        for line in sec:
            m = PYTEST_FRAME.match(line)
            if m and to_rel(m.group(1), repo):
                frames.append((to_rel(m.group(1), repo), int(m.group(2))))
            elif line.startswith("E ") and not error:
                error = line[1:].strip()
        if frames:  # pytest repeats the origin on the section's last line
            origin = frames[-1]
            path = list(dict.fromkeys(fr for fr in frames[:-1] if fr != origin))
            failures.append({"origin": origin, "path": path, "error": error, "format": "pytest"})

    # Node / JS stacks: most recent frame first.
    i = 0
    while i < len(lines):
        if not NODE_FRAME.match(lines[i]):
            i += 1
            continue
        error = lines[i - 1].strip() if i else ""
        frames = []
        while i < len(lines) and NODE_FRAME.match(lines[i]):
            m = NODE_FRAME.match(lines[i])
            r = to_rel(m.group(1), repo)
            if r:
                frames.append((r, int(m.group(2))))
            i += 1
        if frames:
            failures.append({"origin": frames[0], "path": frames[1:], "error": error, "format": "node"})

    out, seen = [], set()
    for f in failures:
        key = (f["origin"], f["error"])
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


# ---------------------------------------------------------------- status

def norm(path):
    path = re.sub(r":\d+(:\d+)?$", "", path.strip())  # drop :line[:col]
    path = path.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    return path.rstrip("/")


def resolve_token(token, diagram_files, node_ids, repo):
    """Map a user/parser token to ('file', path) or ('node', page, id), or None."""
    if token in node_ids:
        return ("node", *node_ids[token])
    t = norm(token)
    if os.path.isabs(t):
        t = to_rel(t, repo) or t
    if t in diagram_files:
        return ("file", t)
    hits = [f for f in diagram_files if f.endswith("/" + t) or t.endswith("/" + f)
            or os.path.basename(f) == t]
    if len(hits) == 1:
        return ("file", hits[0])
    return None


def apply_status(tree, out_file, repo, fail=(), path=(), passed=(), ran=None,
                 failures=(), reset=False):
    all_pages = pages(tree)
    repo = os.path.abspath(repo)
    diagram_files, node_ids = set(), {}
    for p in all_pages:
        for nid, n in p.nodes.items():
            node_ids[nid] = (p.id, nid)
            diagram_files.update(n["files"])

    def key_of(p, nid):
        n = p.nodes[nid]
        if len(n["files"]) == 1 and n["kind"] != "system":
            return ("file", n["files"][0])
        if not n["files"] and n["kind"] not in ("group",):
            return ("node", p.id, nid)
        return None  # summary boxes (systems) and groups are never graph nodes

    unmatched = []

    def resolve_all(tokens):
        out = []
        for t in tokens:
            k = resolve_token(t, diagram_files, node_ids, repo)
            if k:
                out.append(k)
            else:
                unmatched.append(t)
        return out

    state = {}
    for f in failures:
        k = resolve_token(f["origin"][0], diagram_files, node_ids, repo)
        if k:
            state[k] = "failed"
        else:
            unmatched.append(f["origin"][0])
    for k in resolve_all(fail):
        state[k] = "failed"
    path_tokens = [fr[0] for f in failures for fr in f["path"]] + list(path)
    for k in resolve_all(path_tokens):
        state.setdefault(k, "path")

    # Yellow = relies on the failure:
    #   - every file that imports a red/orange file, transitively (it can't work without it);
    #   - the boxes one arrow downstream of a red box (they receive its output directly).
    # Arrows are not followed further: a central controller has arrows to everything, so
    # following them transitively would turn the whole diagram yellow.
    flow = defaultdict(set)
    for p in all_pages:
        for e in p.edges.values():
            if e["from"] in p.nodes and e["to"] in p.nodes:
                a, b = key_of(p, e["from"]), key_of(p, e["to"])
                if a and b and a != b:
                    flow[a].add(b)
    dep_map = deps(repo) if os.path.isdir(repo) else {}
    for p in all_pages:
        for n in p.nodes.values():
            if len(n["files"]) == 1 and n["data"].get("imports"):
                f0 = n["files"][0]
                dep_map[f0] = sorted(set(dep_map.get(f0, [])) | set(split_files(n["data"]["imports"])))
    used_by = defaultdict(set)
    for f, imps in dep_map.items():
        for i in imps:
            if i != f:
                used_by[("file", i)].add(("file", f))  # f imports i: f relies on i

    for k in [k for k, s in state.items() if s == "failed"]:
        for v in flow[k]:
            state.setdefault(v, "blocked")
    queue = deque(k for k, s in state.items())
    while queue:
        for v in used_by[queue.popleft()]:
            if v not in state:
                state[v] = "blocked"
                queue.append(v)

    pass_keys = set(resolve_all([t for t in passed if t != "rest"]))
    for f in diagram_files:
        k = ("file", f)
        if k in state:
            continue
        if ran is not None:
            state[k] = "passed" if f in ran else "notrun"
        elif k in pass_keys or "rest" in passed:
            state[k] = "passed"
        else:
            state[k] = "untested"

    counts = defaultdict(lambda: defaultdict(list))
    for p in all_pages:
        for nid in list(p.nodes):
            n = p.nodes[nid]
            if n["kind"] == "group":
                continue
            if n["files"]:
                s = min((state.get(("file", f), "untested") for f in n["files"]), key=RANK.index)
            else:
                s = state.get(("node", p.id, nid))
            orig = n["el"].get("orig_style") if n["el"].tag == "object" else None
            if reset or s is None:
                if orig is not None:
                    n["cell"].set("style", orig)
                    n["el"].attrib.pop("orig_style", None)
                if n["el"].tag == "object":
                    n["el"].attrib.pop("status", None)
                continue
            obj = p.wrap(nid)
            if obj.get("orig_style") is None:
                obj.set("orig_style", n["cell"].get("style") or "")
            n["cell"].set("style", color_style(obj.get("orig_style"), s, row=n["kind"] == "row"))
            obj.set("status", s)
            if n["kind"] != "row":
                counts[p.name][s].append(nid)
    save(tree, out_file)
    return state, counts, unmatched


def print_report(state, counts, unmatched, failures, ran, repo):
    if failures:
        print("FAILURES (parsed from the output):")
        for f in failures:
            o = f"{f['origin'][0]}:{f['origin'][1]}"
            print(f"  red     {o}  {f['error']}")
            for fr in reversed(f["path"]):
                print(f"  orange    via {fr[0]}:{fr[1]}")
    by = defaultdict(list)
    for k, s in state.items():
        by[s].append(k[1] if k[0] == "file" else f"{k[1]}/{k[2]}")
    print("\nfiles by state:")
    for s in RANK:
        if by[s]:
            names = sorted(by[s])
            shown = ", ".join(names[:12]) + (f", +{len(names) - 12} more" if len(names) > 12 else "")
            print(f"  {MEANING[s]}: {len(names)}  ({shown})")
    print("\nboxes per page:")
    for page, c in counts.items():
        print(f"  {page}: " + "; ".join(f"{s} {len(c[s])}" for s in RANK if c.get(s)))
    if unmatched:
        print("\nmatched no box (diagram may be missing these files): " + ", ".join(sorted(set(unmatched))))
    if ran is not None:
        missing = sorted(f for f in ran if is_code(f) and ("file", f) not in state
                         and not is_empty(repo, f))
        if missing:
            print("ran but not on the diagram: " + ", ".join(missing))


def read_ran(path, repo):
    if not path or not os.path.exists(path):
        return None
    ran = set()
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        r = to_rel(line, repo)
        if r:
            ran.add(r)
    return ran


def cmd_status(args):
    tree = load(args.file)
    split = lambda s: [t for t in (s or "").split(",") if t.strip()]
    if args.reset:
        apply_status(tree, args.file, args.repo, reset=True)
        print("reset all node colors")
        return
    failures = []
    if args.log:
        failures = parse_failures(Path(args.log).read_text(encoding="utf-8", errors="replace"), args.repo)
        if not failures:
            print(f"no traceback or stack trace found in {args.log}; pass --fail with the file(s) instead")
    ran = read_ran(args.ran_file, args.repo)
    state, counts, unmatched = apply_status(tree, args.file, args.repo, split(args.fail), split(args.path),
                                            split(args.pass_), ran, failures)
    print_report(state, counts, unmatched, failures, ran, args.repo)


TRACER = r'''
import os, sys, threading
_out = os.environ.get("DRAWIO_RAN_FILE")
if _out:
    _seen, _lock = set(), threading.Lock()
    def _note(fn):
        if fn in _seen or fn.startswith("<"):
            return
        with _lock:
            if fn in _seen:
                return
            _seen.add(fn)
            try:
                with open(_out, "a", encoding="utf-8") as fh:
                    fh.write(os.path.abspath(fn) + "\n")
            except OSError:
                pass
    _mon = getattr(sys, "monitoring", None)
    _tool = None
    if _mon is not None:
        for _t in (3, 4):
            try:
                _mon.use_tool_id(_t, "drawio-run")
                _tool = _t
                break
            except ValueError:
                pass
    if _tool is not None:
        def _start(code, offset):
            _note(code.co_filename)
            return _mon.DISABLE
        _mon.register_callback(_tool, _mon.events.PY_START, _start)
        _mon.set_events(_tool, _mon.events.PY_START)
    else:
        def _prof(frame, event, arg):
            if event == "call":
                _note(frame.f_code.co_filename)
        sys.setprofile(_prof)
        threading.setprofile(_prof)
'''


def cmd_run(args):
    cmd = args.command
    if not cmd:
        sys.exit("give the command after --, e.g. run architecture.drawio -- .venv/bin/python app.py")
    repo = os.path.abspath(args.repo)
    out = args.out or tempfile.mkdtemp(prefix="drawio-run-")
    os.makedirs(os.path.join(out, "tracer"), exist_ok=True)
    Path(out, "tracer", "sitecustomize.py").write_text(TRACER, encoding="utf-8")
    ran_file, log_file = os.path.join(out, "ran.txt"), os.path.join(out, "output.log")
    if os.path.exists(ran_file):
        os.remove(ran_file)
    env = dict(os.environ, DRAWIO_RAN_FILE=ran_file)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [os.path.join(out, "tracer"), env.get("PYTHONPATH")]))
    print(f"$ {' '.join(cmd)}\n")
    with open(log_file, "w", encoding="utf-8") as log:
        try:
            proc = subprocess.Popen(cmd, cwd=repo, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace")
        except OSError as exc:
            sys.exit(f"could not start the command: {exc}")
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    text = Path(log_file).read_text(encoding="utf-8", errors="replace")
    failures = parse_failures(text, repo)
    ran = read_ran(ran_file, repo)
    print(f"\n--- exit code {rc}; output saved to {log_file}")
    if ran is None:
        print("no execution record (not Python, or the command reset PYTHONPATH or used -I/-S); "
              "files that didn't fail will show as 'no run data' instead of green/gray")
    if rc != 0 and not failures:
        print("the command failed but printed no traceback the parser recognizes; "
              "decide the failing file and run `status --fail FILE`")
    tree = load(args.file)
    state, counts, unmatched = apply_status(tree, args.file, repo, ran=ran, failures=failures)
    print()
    print_report(state, counts, unmatched, failures, ran, repo)


# ---------------------------------------------------------------- check

def cmd_check(args):
    tree = load(args.file)
    all_pages = pages(tree)
    repo = os.path.abspath(args.repo)
    code, _ = inventory(repo)
    code_files = {c["path"] for c in code if not c["empty"]}
    on_disk = set(repo_files(repo))
    dep_map = deps(repo)
    problems, notes = [], []

    boxes = defaultdict(list)  # file -> [(page, nid, kind)]
    overview_lists = defaultdict(set)  # detail page id -> files listed by the system box linking to it
    for p in all_pages:
        for nid, n in p.nodes.items():
            if n["kind"] == "system":
                if n["data"].get("page"):
                    overview_lists[n["data"]["page"]].update(n["files"])
                else:
                    notes.append(f"[{p.name}] system box {nid} links to no detail page")
                continue
            if n["kind"] in ("row", "group"):
                continue
            if not n["files"] and n["kind"] not in ("external", "store"):
                problems.append(f"[{p.name}] box {nid} ({n['label'] or 'no label'}) has no file: give it "
                                "one with annotate --files, or mark it --kind external / store")
            if len(n["files"]) > 1:
                problems.append(f"[{p.name}] box {nid} lists {len(n['files'])} files; make one box per file")
            for f in n["files"]:
                boxes[f].append((p, nid, n["kind"]))

    for f in sorted(code_files - set(boxes)):
        problems.append(f"no box for {f}")
    listed = set().union(*overview_lists.values()) if overview_lists else set()
    for f in sorted(code_files - listed):
        problems.append(f"{f} is not listed in any overview system box")
    for f in sorted(set(boxes) - on_disk):
        notes.append(f"{f} is on the diagram but not on disk (planned, renamed or deleted?)")
    for f, where in boxes.items():
        comps = {p.id for p, nid, k in where if k == "component"}
        if len(comps) > 1:
            problems.append(f"{f} is a component on several pages ({', '.join(sorted(comps))}); "
                            "keep one, make the others kind=external references")
        for p, nid, k in where:
            if k == "component" and overview_lists and p.id in overview_lists and f not in overview_lists[p.id]:
                problems.append(f"[{p.name}] {f} is not in the file list of the overview box linking here")

    for f, where in boxes.items():  # designs not built yet: use the planned imports
        if f not in dep_map:
            planned = set()
            for p, nid, k in where:
                planned |= set(split_files(p.nodes[nid]["data"].get("imports")))
            if planned:
                dep_map[f] = sorted(planned)

    linked = set()
    hubs = set()
    for p in all_pages:
        for nid, n in p.nodes.items():
            if n["data"].get("hub") and n["files"]:
                hubs.add(n["files"][0])
        for e in p.edges.values():
            a, b = p.nodes.get(e["from"]), p.nodes.get(e["to"])
            if not a or not b or len(a["files"]) != 1 or len(b["files"]) != 1:
                continue
            if a["kind"] == "system" or b["kind"] == "system":
                continue
            fa, fb = a["files"][0], b["files"][0]
            linked.add((fa, fb))
            if fb not in dep_map.get(fa, []) and fa not in dep_map.get(fb, []) and fa in dep_map and fb in dep_map:
                notes.append(f"[{p.name}] arrow {fa} -> {fb} has no import either way "
                             "(fine if a caller passes the data between them)")
    for f, imps in dep_map.items():
        if f not in boxes:
            continue
        for i in imps:
            if i not in boxes or i in hubs:
                continue
            if (i, f) not in linked and (f, i) not in linked:
                problems.append(f"{f} imports {i} but no arrow connects them")
    for f, where in boxes.items():
        for p, nid, k in where:
            stated = set(split_files(p.nodes[nid]["data"].get("imports")))
            actual = set(dep_map.get(f, []))
            if stated and f in dep_map and stated != actual:
                notes.append(f"[{p.name}] {nid}: stored imports are stale (rebuild, or the code drifted "
                             f"from the design: +{sorted(actual - stated)} -{sorted(stated - actual)})")

    for line in problems:
        print("problem: " + line)
    for line in notes:
        print("note:    " + line)
    if not problems and not notes:
        print("OK: every code file has a box, every import has an arrow")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inventory", "deps"):
        s = sub.add_parser(name)
        s.add_argument("repo", nargs="?", default=".")
        s.add_argument("--json", action="store_true")
    r = sub.add_parser("read")
    r.add_argument("file")
    r.add_argument("--page")
    b = sub.add_parser("build")
    b.add_argument("spec")
    b.add_argument("out")
    b.add_argument("--repo", help="compute imports and hub counts from this repo")
    mode = b.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true")
    mode.add_argument("--append", action="store_true", help="add the spec's pages to an existing diagram")
    a = sub.add_parser("annotate")
    a.add_argument("file")
    a.add_argument("node")
    a.add_argument("--files")
    a.add_argument("--desc")
    a.add_argument("--kind", choices=KINDS)
    a.add_argument("--link", help="page id this box opens")
    a.add_argument("--rows", action="store_true", help="show the files as rows inside the box")
    c = sub.add_parser("check")
    c.add_argument("file")
    c.add_argument("--repo", default=".")
    s = sub.add_parser("status")
    s.add_argument("file")
    s.add_argument("--repo", default=".")
    s.add_argument("--log", help="run output to parse for tracebacks")
    s.add_argument("--fail", help="extra failing files or node ids")
    s.add_argument("--path", help="files the error passed through")
    s.add_argument("--ran-file", help="file listing executed files, one per line")
    s.add_argument("--pass", dest="pass_", help="files that passed, or 'rest'")
    s.add_argument("--reset", action="store_true")
    rn = sub.add_parser("run")
    rn.add_argument("file")
    rn.add_argument("--repo", default=".")
    rn.add_argument("--out", help="folder for output.log and ran.txt (default: a temp folder)")
    argv, command = sys.argv[1:], []
    if "--" in argv:  # everything after -- is the command for `run`
        i = argv.index("--")
        argv, command = argv[:i], argv[i + 1:]
    args = ap.parse_args(argv)
    args.command = command
    {"inventory": cmd_inventory, "deps": cmd_deps, "read": cmd_read, "build": cmd_build,
     "annotate": cmd_annotate, "check": cmd_check, "status": cmd_status, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
