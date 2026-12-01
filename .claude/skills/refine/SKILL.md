---
name: refine
description: Review a system design the user drew in draw.io, ask clarifying questions about gaps and ambiguities, then update the diagram together until every box maps to one planned file and it is ready to build. Use when the user asks to refine, review, check or improve a .drawio design.
argument-hint: "[.drawio file]"
---

# Refine a drawn design

Read `../diagram-shared/conventions.md` (relative to this skill's directory) first. The script is `../diagram-shared/drawio.py`. Resolve it to an absolute path; below it is called `SCRIPT`. Use `python` instead of `python3` on Windows.

The file is `$ARGUMENTS`. If none is given, use the only `.drawio` file in the workspace, or ask which one.

The user draws arrows as **information flow** (data source -> model -> UI), which is the convention. Read their arrows that way; don't ask them to flip them.

## The goal

The design is ready to build when:
- every overview box is a `system` with its planned files listed as rows and a link to its detail page,
- every detail-page box is exactly one planned file (repo-relative path, real extension) with a one-sentence `desc`,
- every arrow is labeled with what moves, and every planned import between two files has an arrow (or the imported file is a hub),
- the stack is stated: language, framework, storage, how the system starts, how it's tested.

## Steps

1. **Ask the user to save in draw.io** (Ctrl+S), then run `python3 SCRIPT read FILE`. If code already exists, also run `python3 SCRIPT check FILE`.
2. **Review it as the engineer who will build it.** For each box and arrow, ask yourself what you would have to guess. Look for:
   - boxes with unclear responsibilities, two boxes doing the same job, or one box doing several jobs (it will become several files),
   - unlabeled arrows, or arrows that don't say what data moves, boxes with no connections, dangling arrows,
   - missing pieces: storage, configuration, error handling, logging, auth, external services, how the system starts, tests,
   - unstated technology choices that matter: language, framework, database, libraries.
3. **Propose the file breakdown.** For each drawn box, propose the files it becomes (one per responsibility) with paths and a one-line `desc`, and the imports between them. This is the main thing the user is reviewing; show it per system, compactly.
4. **Ask the questions in one batch:** numbered, most important first, at most about 7. Offer a sensible default for each one so the user can just say "yes".
5. **Apply the answers** without moving the user's boxes:
   - Overview boxes: `python3 SCRIPT annotate FILE NODE --files a.py,b.py --desc "..." --link PAGE_ID --rows`. Boxes that stay externals: `--kind external` (or `store`).
   - Detail pages: write a build spec for the new pages only (format in the conventions: one `component` per file, `imports` listing planned imports, arrows with `basis: design`), then `python3 SCRIPT build SPEC FILE --append`. Give the new-pages reminder.
   - Small fixes on existing pages (a label, a missing arrow): targeted XML edits per the conventions.
6. **Run `read` again** to confirm the edits, then list what you changed in a few lines.
7. **Repeat** until you have no open questions and the goal above holds. Then say the design is ready to build, summarize it in 3–5 lines, and suggest `/build`.
