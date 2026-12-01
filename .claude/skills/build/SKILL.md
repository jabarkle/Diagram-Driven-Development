---
name: build
description: Build the code for a refined draw.io design, one file per box, in dependency order, then verify the code matches the diagram. Use when the user asks to build, implement, scaffold or generate code from a .drawio design, usually after /refine.
argument-hint: "[.drawio file]"
---

# Build from a refined design

Read `../diagram-shared/conventions.md` (relative to this skill's directory) first. The script is `../diagram-shared/drawio.py`. Resolve it to an absolute path; below it is called `SCRIPT`. Use `python` instead of `python3` on Windows.

The file is `$ARGUMENTS`. If none is given, use the only `.drawio` file in the workspace, or ask which one.

The diagram is the contract. Each detail-page box is one file; its `desc` is the file's job; its arrows are its inputs and outputs; its `imports` are what it may import.

## Steps

1. **Check it's ready.** Ask the user to save in draw.io (Ctrl+S), then run `python3 SCRIPT read FILE`. Every detail-page box must have exactly one file and a `desc`, and every arrow a label. If not, stop and suggest `/refine`.
2. **Plan the order.** Build upstream first: files with no incoming arrows and no imports (data sources, models, config, hubs), then the files that use them, and entry points and tests last. Show the user the order and the stack you'll use (from the design) in a few lines, and confirm before writing.
3. **Build file by file.** For each box: write the file at its path. Keep to its `desc`; produce what its outgoing arrows say, consume what its incoming arrows say, and import only what its `imports` and arrows allow. Write the tests the design lists. Put dependencies in the manifest (requirements.txt, package.json, etc.).
4. **When the design is wrong or incomplete** (you need a file, an import or a flow the diagram doesn't have), don't silently diverge. Make the smallest fix, then update the diagram: a new box or arrow via a targeted XML edit or `build --append`, or new rows via `annotate --rows`. Tell the user about each change.
5. **Verify against the diagram.** Run `python3 SCRIPT check FILE`. Fix every `problem` line, in the code or (with the user's agreement) in the diagram, until it is clean.
6. **Run it.** Run the tests and the entry point with `python3 SCRIPT run FILE -- COMMAND ...`. If anything fails, switch to `/triage` to read the colors, fix, and run again until it's green.
7. **Report** what you built (files per system), every place the diagram changed, and how to run it. Then reset the colors with `status FILE --reset` if the user wants a clean diagram.
