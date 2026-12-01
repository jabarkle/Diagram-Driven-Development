---
name: explain
description: Read a codebase and draw its architecture as a draw.io diagram, with an overview page listing every file per system plus one detail page per system where every box is one file. Use when the user asks to explain, map, diagram or visualize a repo or system.
argument-hint: "[path to repo] [output .drawio file]"
---

# Explain a codebase as a diagram

Read `../diagram-shared/conventions.md` (relative to this skill's directory) first. The diagram must follow it. The script is `../diagram-shared/drawio.py`. Resolve it to an absolute path; below it is called `SCRIPT`. Use `python` instead of `python3` on Windows.

Arguments: `$ARGUMENTS`. The repo (`REPO`) defaults to the current directory. The output (`OUT`) defaults to `architecture.drawio` in the repo root.

## Steps

1. **Check the output path.** If the file already exists, ask before overwriting it, since it may hold the user's edits. Offer a new name instead.
2. **List what you owe.** Run `python3 SCRIPT inventory REPO` and `python3 SCRIPT deps REPO`. Every code file not tagged `empty` needs a box. The import list is your starting set of arrows. For languages `deps` doesn't scan, read the imports yourself.
3. **Understand the repo.** Read the README, manifests and entry points, then every file you'll describe. One sentence per file has to be true, so read enough of each file to write it.
4. **Group files into systems**: usually 3–8, named in plain language a manager would understand (UI, data access, jobs, auth). Usually they follow folders. Each file belongs to exactly one system. Put tests in the system they test, launch scripts with whatever they start.
5. **Write the build spec** (format in the conventions) to a temporary file in your scratchpad:
   - **Overview:** one `kind: system` box per system with **all** its files in `files`, `page` linking to its detail page, and `desc`. Add the key externals (users, file stores, databases, third-party libraries and services). Arrows between systems say what flows.
   - **One detail page per system:** one `component` box per file it owns, with a readable `label` (not the file name; `build` adds the path) and `desc`. Set `group` to the folder when the system spans folders or has more than about 10 files. Add a reference box (`kind: external` with that file and `page`) for each file in another system that this one talks to, plus the externals it uses.
   - **Arrows are information flow.** Turn each import into an arrow: when B imports A and gets data back, draw `A -> B` with `basis: import`. When B pushes data into A (a writer, logger, sink), draw `B -> A` with `basis: judgment`. Add flows that aren't imports (signals, callbacks, files on disk, external services) with `basis: judgment`. Label every arrow with what moves.
   - **Hubs:** a file imported by roughly 5+ files, or by most of the system, gets `hub: true` and no arrows.
6. **Build, then check.** Run `python3 SCRIPT build SPEC OUT --repo REPO`, then `python3 SCRIPT check OUT --repo REPO`. Fix every `problem` line and rebuild with `--force` until `check` is clean. Notes about arrows without imports are fine when you drew them on purpose. Run `read OUT` once to look over the result. Delete the temporary spec.
7. **Report briefly:**
   - one line per system with its file count,
   - files you left out and why (only `empty` ones should be),
   - arrows marked `judgment` that the user should double-check, and any other guesses (ambiguous ownership, dynamic imports, unclear entry points),
   - the reminder: *"Open `OUT` in VS Code with the Draw.io extension. If it was already open, save, close and reopen it to see the new pages."*
