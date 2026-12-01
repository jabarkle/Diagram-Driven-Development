# Diagram conventions

Shared rules for every diagram skill. One diagram per repo: `/explain` draws it from code, `/refine` and `/build` grow it from a hand-drawn design, and `/triage` only colors it. Running `/explain` on built code should reproduce the refined design; `check` measures the difference.

## Script

`drawio.py`, in this folder. Python 3 standard library only. Layout uses the bundled ELK (`vendor/elk`), run by `node` if installed or else by VS Code's built-in runtime; with neither it falls back to a simple layout. Use `python` instead of `python3` on Windows.

| Command | Use |
|---|---|
| `inventory [REPO]` | Every source file, tagged `test` / `empty`. The list of boxes you owe. |
| `deps [REPO]` | Import graph (Python, JS/TS) and "used by" counts. |
| `build SPEC.json FILE [--repo DIR] [--force \| --append]` | Generate a diagram, or add pages to one. |
| `annotate FILE NODE [--files a,b] [--desc ..] [--kind ..] [--link PAGE] [--rows]` | Add data to a box someone drew, without moving it. |
| `read FILE [--page ID]` | How you look at a diagram. Prefer it to raw XML. |
| `check FILE [--repo DIR]` | Diagram vs code: files with no box, imports with no arrow, drift. |
| `run FILE [--repo DIR] -- CMD ...` | Run a command, parse its errors, record which files ran, color the diagram. |
| `status FILE [--log LOG] [--fail ..] [--path ..] [--ran-file ..] [--pass ..\|rest]` / `--reset` | Color from output you already have. |

## Boxes

- **A detail-page box is exactly one file**, labeled with a readable name and its repo-relative path on the second line (`build` adds the path). Never split a file across boxes or merge files into one box. `build` refuses a `component` with anything but one file.
- **Every code file from `inventory` gets a box**, tests included. Only files tagged `empty` (blank `__init__.py` and the like) may be left out. Config, docs and assets get a box only when they carry logic or the system can't run without them.
- **Each file is a `component` on exactly one page**: the page of the system that owns it. Other pages that talk to it show a **reference**: `kind: external` with that file and a `page` link to its home page.
- **Overview page**: one `system` box per major system (3–8), listing **every** file it owns as rows inside the box, and linking to its detail page. Plus key externals with no file: users, databases, third-party services and libraries.
- **Folders**: on a detail page, set `group` to the folder path when a system spans folders or has more than about 10 files. Groups draw as collapsible containers.
- **Size**: no fixed box limit. Split a system in two when it passes about 30 files.
- **Hub files** (imported by many others: utils, config, types, constants): set `hub: true` and draw no arrows to them. The box shows "used by N files"; `/triage` still follows their imports.

## Arrows

- **An arrow is information flow**: `A -> B` means data, calls' results or control move from A to B. Data source -> model -> UI. The label says what moves ("frames", "bounding box").
- **Dependencies come from code**, not arrows: `deps` computes imports and `build --repo` stores them on each box as `imports`. When B imports A and A returns data to B, the arrow is `A -> B`. When B imports A to push data into it (a logger, a writer, a database), the arrow is `B -> A`.
- **`basis`** on an edge: `import` (derived from an import), `judgment` (your call: a flipped sink, a signal, a callback; drawn dashed), or `design` (planned, not built yet).
- **IDs are readable slugs**, unique across the whole file. Detail-page nodes are prefixed with the system: `trk.multi`. Reference boxes: `trk.ref.ui-main`.

## Node data

Stored on the box (in draw.io: select it, Ctrl+M).

| key | meaning |
|---|---|
| `kind` | `component` (one file), `system` (overview, file rows), `external` (dashed; a reference or a third party), `store` (cylinder). Set by `build`/`annotate`. |
| `files` | Repo-relative file paths, comma-separated. Never folders. |
| `desc` | One sentence on what it does. Shown on hover. |
| `imports` | Files this file imports. Set by `build --repo`. |
| `hub` | `1` for hub files. |
| `status`, `orig_style` | Set by `/triage` only. `orig_style` lets `--reset` restore the user's colors. |

## Run colors

| Color | State | Comes from |
|---|---|---|
| Red | `failed`: where the error started | Deepest project frame of each traceback (first frame for JS) |
| Orange | `path`: the error passed through | The other project frames of that traceback, and `raise ... from` chains |
| Yellow | `blocked`: relies on a red/orange file | Downstream along arrows on any page, plus every file that imports one, transitively |
| Green | `passed`: ran without error | The execution record from `run` (or `--pass`) |
| Gray | `notrun`: never ran | In the diagram, not in the execution record |
| Faded | `untested`: no run data | No execution record and not listed in `--pass` |

A box with several files (a system) takes its worst file's color, in that order. Colors are keyed by file, so the same file has the same color on every page.

## Build spec (JSON)

```json
{"pages": [
  {"id": "overview", "name": "Overview",
   "nodes": [
     {"id": "trk", "kind": "system", "label": "Object Tracking", "page": "trk-detail",
      "files": ["core/tracker.py", "tests/test_tracker.py"], "desc": "Follows clicked objects"},
     {"id": "opencv", "kind": "external", "label": "OpenCV", "desc": "Computer-vision library"}
   ],
   "edges": [{"from": "opencv", "to": "trk", "label": "CSRT / KCF trackers"}]},
  {"id": "trk-detail", "name": "Object Tracking",
   "nodes": [
     {"id": "trk.multi", "label": "Multi-object tracker", "files": ["core/tracker.py"], "group": "core/", "desc": "..."},
     {"id": "trk.tests", "label": "Tracker tests", "files": ["tests/test_tracker.py"], "group": "tests/", "desc": "..."},
     {"id": "trk.ref.ui-main", "kind": "external", "label": "Main window", "files": ["ui/main_window.py"], "page": "ui-detail"}
   ],
   "edges": [
     {"from": "trk.multi", "to": "trk.ref.ui-main", "label": "tracked boxes", "basis": "import"},
     {"from": "trk.multi", "to": "trk.tests", "label": "tracker under test", "basis": "import"}
   ]}
]}
```

Node fields: `id`, `label`, `kind` (default `component`), `files`, `desc`, `page`, `group`, `hub`, `imports` (planned imports, for designs). Edge fields: `from`, `to`, `label`, `basis`.

## Editing an existing diagram

- Use `annotate` to give a drawn box its files, description, kind, link or file rows. It keeps the box where the user put it.
- Use `build --append` to add new pages (for example, detail pages for a drawn overview).
- For anything else, make small, targeted XML edits. Never rewrite the whole file or move boxes the user placed. A new box goes in the page's layer cell (the one whose parent is the root cell), on the 10px grid near its neighbors, without overlapping:

```xml
<object id="auth.tokens" kind="component" label="Token service&lt;br&gt;auth/tokens.py" files="auth/tokens.py" desc="Issues JWTs">
  <mxCell vertex="1" parent="LAYER_ID" style="rounded=1;whiteSpace=wrap;html=1;arcSize=12;fillColor=#FFFFFF;strokeColor=#94A3B8;fontColor=#1E293B;">
    <mxGeometry x="400" y="160" width="200" height="62" as="geometry"/>
  </mxCell>
</object>
<mxCell id="e-tokens-api" edge="1" parent="LAYER_ID" source="auth.tokens" target="api" value="token" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;strokeColor=#94A3B8;strokeWidth=1.5;fontColor=#475569;fontSize=11;labelBackgroundColor=#FFFFFF;">
  <mxGeometry relative="1" as="geometry"/>
</mxCell>
```

## Working with an open editor

- **Before changing a file**, ask the user to save it in draw.io (Ctrl+S). An open editor with unsaved changes can overwrite your edits.
- Changes to boxes and arrows show up live in an open editor.
- **New pages do not.** Whenever you add a page, tell the user: *"I added new pages. Save, then close and reopen the diagram to see them."*
