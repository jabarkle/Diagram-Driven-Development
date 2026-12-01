# Diagram-Driven Development

Claude Code skills that help you visualize, understand and build code using draw.io diagrams. Each repo gets one diagram: an overview page with a box for every system, and a detail page per system where each box is one file.

## Setup

1. **Install the draw.io extension for VS Code:** [Draw.io Integration](https://marketplace.visualstudio.com/items?itemName=hediet.vscode-drawio) (`hediet.vscode-drawio`).
2. **Copy the skills into Claude Code:**
   ```bash
   git clone https://github.com/jabarkle/Diagram-Driven-Development.git
   mkdir -p ~/.claude/skills
   cp -r Diagram-Driven-Development/.claude/skills/* ~/.claude/skills/
   ```
   That makes them available in every project. To use them in one project only, copy them into `<your project>/.claude/skills/` instead. Keep `diagram-shared` next to the skill folders, since every skill uses it.
3. **Start a new Claude Code session.** Type `/` and you should see `/explain`, `/refine`, `/build` and `/triage`.

**Requirements:** Claude Code and Python 3 (standard library only). On Windows, install Python from python.org. Node.js is optional; without it the layout runs on VS Code's built-in runtime.

## Skills

Draw arrows the way information flows: data source → model → UI.

### `/explain`: code → diagram
Reads your repo and draws its architecture in `architecture.drawio`. Files are grouped into 3–8 systems with plain names (UI, data access, jobs…), and each arrow is labeled with what moves between files. It also tells you which arrows were inferred rather than read from imports, so you can check them.

### `/refine`: rough sketch → buildable design
Reviews a design you drew in draw.io the way the engineer building it would. It proposes the files each box becomes, asks up to about 7 questions with suggested defaults, and updates the diagram from your answers without moving your boxes. It repeats until every box maps to a planned file and the stack is stated.

### `/build`: design → code
Writes the code for a refined design, one file per box, starting with files that depend on nothing. It shows you the build order before writing. If the design turns out to be missing something, it updates the diagram instead of quietly going off-plan, then checks that the code matches the diagram and runs it until everything is green.

### `/triage`: run results → colored diagram
Runs your code, or reads an error you paste, and colors the diagram:

| Color | Meaning |
|---|---|
| 🟥 Red | The error started here |
| 🟧 Orange | The error passed through here |
| 🟨 Yellow | Relies on a red or orange file |
| 🟩 Green | Ran without errors |
| ⬜ Gray | Didn't run in this triage |

The colors come from the actual traceback, not from guesses. If you don't give it an error, it runs your tests plus headless runs of the app to cover as many boxes as possible, and asks before running anything that needs you (clicks, a camera, credentials). It explains each red file, and `/triage` can also clear the colors.

![Example /triage result: the tracker failed (red), its test passed the error up (orange), the UI that depends on it is yellow, the segmenter ran fine (green)](docs/triage-example.png)

## Tips

- **Save in draw.io (Ctrl+S) before asking Claude to change a diagram.** Unsaved edits can overwrite Claude's changes.
- Changes to boxes and arrows show up live. **New pages don't:** save, close and reopen the diagram to see them.
- Click an overview box to jump to its detail page. Select a box and press Ctrl+M to see its files, description and imports.
- `/triage` only records which files ran for Python, and only when Python is called directly (`.venv/bin/python app.py`), not through a wrapper script that resets `PYTHONPATH`.
