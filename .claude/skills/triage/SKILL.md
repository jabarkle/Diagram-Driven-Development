---
name: triage
description: Color a draw.io system diagram by run results, deterministically from the error output. Red = where the error started, orange = files the error passed through, yellow = files that rely on those, green = ran fine, gray = never ran. With no error given, it runs whatever covers every box (tests plus headless app runs), asking first when some files need the user's help. Use when the user asks to triage a failure, show what broke, or mark test/run results on the diagram.
argument-hint: "[.drawio file] [error output, log file, or command to run]"
---

# Triage failures on the diagram

NOTE: If no .drawio diagram is present when this skill is ran, you should run the /explain skill and make the diagram first. 

Read `../diagram-shared/conventions.md` (relative to this skill's directory) first; its "Run colors" table is what the user will see. The script is `../diagram-shared/drawio.py`. Resolve it to an absolute path; below it is called `SCRIPT`. Use `python` instead of `python3` on Windows.

Arguments: `$ARGUMENTS`. The diagram (`FILE`) defaults to the only `.drawio` file in the workspace. If there is none, offer to run `/explain` first: triage colors the same diagram `/explain` draws.

The colors come from the script, not from you. Your job is to get the script the real output, then explain what it found.

## Steps

1. **Check the diagram matches the code.** Run `python3 SCRIPT check FILE`. If it reports files with no box, tell the user those files can't be colored, and offer to fix the diagram after triage.
2. **Ask the user to save in draw.io** (Ctrl+S).
3. **Get the colors.** Pick one:
   - **The user gave output or a log:** save it to a file in your scratchpad if needed, then `python3 SCRIPT status FILE --log LOG`.
   - **The user named an error or a command to reproduce it:** run that one command: `python3 SCRIPT run FILE -- COMMAND ...`. For a GUI or server, tell the user to reproduce the failure and then close it.
   - **The user named no error (the default): validate every box.** Running only the test suite is not enough when it leaves boxes gray. Do the following:
     1. **Plan runs that together cover every file on the diagram.** Use the test suite first (README, package.json scripts, Makefile, test config). Then, for each file the tests don't reach, find a way to run it without the user: the app's entry point started headless (e.g. `QT_QPA_PLATFORM=offscreen`, a sample input from the repo), a CLI flag, or a short driver script in your scratchpad. A driver must call the file's real code paths on real input (open a sample video, segment a click, step the tracker, build the window and load a file), not just import it. Every run must exit on its own (e.g. a driver that quits the app after a few seconds), because a killed process looks like a failure.
     2. **Ask first if a file is hard to validate without the user.** Examples: it needs real clicks or other GUI interaction a driver can't fake, hardware (camera, GPU), credentials, a network service, a very long run, or it has side effects outside the repo. In that case, ask with AskUserQuestion *before running anything*. Say which files you can cover on your own and which need them. Offer three choices: they help with a live run, you try a headless driver, or you skip those files and leave them gray. Don't start triage until they answer.
     3. **Run each step into its own folder:** `python3 SCRIPT run FILE --out SCRATCH/run-N -- COMMAND ...`. Call the interpreter directly rather than through a wrapper script that resets `PYTHONPATH` (e.g. `.venv/bin/python app.py`, not `./run.sh`), or the execution record is lost.
     4. **Combine the runs.** Each `run` recolors from scratch, so the last one alone would hide the others. Concatenate the records: `cat SCRATCH/run-*/ran.txt > SCRATCH/all-ran.txt` and `cat SCRATCH/run-*/output.log > SCRATCH/all.log`. Then color from both: `python3 SCRIPT status FILE --log SCRATCH/all.log --ran-file SCRATCH/all-ran.txt`.
     5. **Account for non-Python files.** Shell launchers, `.desktop` files, stylesheets and config never appear in the execution record. Add one with `--pass FILE` only if you saw it work: the launcher started the app, or the stylesheet loaded without an error. Otherwise leave it gray and say why.
4. **If the script found no traceback** (it says so: a wrong result, a hang, an exit code with no trace), decide the failing file yourself from the output and the code, then run `status FILE --fail path/x.py [--path path/y.py] [--ran-file RUN_DIR/ran.txt]`. Tell the user this one is your judgment, not parsed.
5. **Report.**
   - For each red file: `file:line`, the error, and the likely cause. Read the code at that line before you say what the cause is. If the red file is a test and the error is an assertion, say which file under test is the likely culprit; the script can't know that.
   - The orange chain, in call order: the route the error took.
   - The yellow files: what is affected downstream.
   - How many files ran (green) and never ran (gray). Gray files on the failure's route are a hint that the run stopped early.
   - What each run covered, and why any file is still gray (skipped at the user's choice, no way to run it, or not Python). Make clear that gray means "not run in this triage", not "unused by the app".
   - Any path the script says matched no box, and any file that "ran but is not on the diagram": the diagram is missing those.
   The colors show up live if the diagram is open.
6. To clear the colors, run `python3 SCRIPT status FILE --reset`. It restores each box's original colors.
