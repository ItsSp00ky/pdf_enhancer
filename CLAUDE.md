# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A cross-platform (Windows & Linux / Fedora) desktop app (CustomTkinter) that turns photographed/scanned PDFs or loose images into clean, high-contrast, deskewed black-and-white PDFs. Everything lives in a single file: `main.py`.

The v2.0 C++/Qt rewrite lives on the `v2.0-cpp-rewrite` branch, not here.

## Commands

```bash
# Dependencies are managed by uv. `.python-version` pins 3.13; uv fetches it if missing.
uv sync                 # runtime deps only, into .venv/
uv sync --all-groups    # + the dev group (pyinstaller), needed to build

# Run application
uv run python main.py

# Tests (stdlib unittest; the window tests are skipped without a display)
uv run python -m unittest

# Build distributable executable (Windows .exe or Linux binary)
uv run pyinstaller main.spec

# Linux / Fedora quick setup & build scripts:
./install_linux.sh      # Installs desktop entry, icon, and syncs environment
./run_linux.sh          # Direct runner
./build_linux.sh        # PyInstaller build for Linux
```

`pyproject.toml` + `uv.lock` are the source of truth; both belong in version control. `requirements.txt` is a legacy unpinned mirror kept for anyone without uv — if you change a dependency, change `pyproject.toml` first and re-run `uv sync`.

No activation step is needed: `uv run` resolves `.venv/` itself. If you prefer an activated shell, `.\.venv\Scripts\Activate.ps1` (Windows) or `source .venv/bin/activate` (Linux) works as usual.

`main.spec` is tracked in version control and configured for builds: it collects `customtkinter`, `tkinterdnd2`, and `pypdfium2`, prunes foreign OS binaries and redundant Tcl encoding files, and bundles `scanner.ico` and `scanner.png`.

## Architecture

**Pipeline:** `convert()` expands the selection with `count_pages()`, then per page: `load_page()` → `Source` → `process_single_page()` → 1-bit `PIL.Image` + page size in points → single-page PDF written by Pillow (CCITT G4) → merged by PDFium. Pages are merged one by one because Pillow's multi-page save keeps every page decoded in RAM and its `append=True` is quadratic. The result goes to a `.part` file beside the target and is moved in with `os.replace`, so a failure or cancel never damages an existing file. `convert()` knows nothing about Tk.

**Input kind is auto-detected per file, not globally.** Anything that needs to branch on kind should call `is_pdf()` rather than reintroducing a mode flag. A multi-frame TIFF is one page per frame; other formats are one page.

**Errors:** anything wrong with an input file is raised as `SourceError` with a message written for the user (`explain()`), naming the file.

**PDFium is not thread-safe.** Every PDFium call happens under `PDF_LOCK`.

**`process_single_page()`** is the whole CV algorithm (Pillow and NumPy only):
1. `find_page_quad()` downscales to 800px height (never upscales); corners are scaled back and the warp is applied to the full-res original.
2. Vectorized RGB/HSV "white-ish" mask (`V >= 100` and `S <= 60`) + open/close morphology via Pillow's C filters, then only the largest connected region. Its holes (writing, tables) are filled and a 15 px opening cuts thin bridges to bright things beside it, such as a desk mat's pattern; if that leaves no sheet, the uncut region is tried.
3. Graham scan convex hull + Douglas-Peucker at 2% of perimeter; accepted only if it has exactly 4 points, covers >15% of the frame, **and** does not reach two or more frame corners (a digital PDF, a flatbed scan, the bright half of a picture).
4. `page_aspect()` recovers the sheet's true proportions from the perspective. Never size the output from the photographed edge lengths: a tilted camera foreshortens them (issue #16). Auto snaps to A4/Letter/Legal within `SNAP_TOLERANCE`, unless the sheet runs out of the frame.
5. `warp_page()` uses `Transform.PERSPECTIVE`. `Transform.QUAD` is bilinear and bends the contents.
6. Adaptive Gaussian threshold + `MedianFilter`. Output is 1-bit; color is intentionally discarded.

A page with no detected sheet is scaled to fit and never stretched.

**Threading:** all rasterizing/processing runs on `daemon=True` threads (`run_count`, `run_preview`, `run_pipeline`). Tkinter is not thread-safe, so three rules hold throughout:
- Widget values are **snapshotted on the main thread** and passed in as thread args. Workers never read a widget.
- Every UI mutation from a worker goes through `run_on_ui()`, which drops the update once `is_closing` is set and swallows the `TclError`/`RuntimeError` that a teardown race produces. It only works once the main loop runs, so `__init__` must not start workers directly.
- One preview renders at a time; `preview_done()` discards a result that is no longer wanted and starts the newest request.

**UI:** colors come only from `COLORS` (light, dark), icons from `ICONS`; icon-only buttons need a `tip`. The file list and dropdowns are ttk for native keyboard support and are styled in `style_ttk()` (rounded fields are images). Use `Button`, not `CTkButton`: CTk buttons cannot take keyboard focus; its focus ring needs 4 px of room in the parent. File dialogs go through `ask()`: Tk reuses one dialog window, so a second one jams both. Messages go to the status line, not popups.

**Tk versions:** Windows has Tk 8.6, uv's Linux Python Tk 9 without Xft (bitmap fonts). The Linux scripts and release job therefore set `UV_PYTHON=/usr/bin/python3` when it has tkinter. Run the tests on Windows too: a call that exists only in Tk 9 crashes the app there.

**Drag and drop:** `ScannerApp` multiply inherits `ctk.CTk` *and* `TkinterDnD.DnDWrapper`; `TkinterDnD._require(self)` must run before `drop_target_register`. The whole block is wrapped in try/except so the app still launches when the tkdnd binaries are missing (common when a build drops them). Dropped paths are split with `self.tk.splitlist` to survive spaces.

**PyInstaller:** any bundled asset must be read through `resource_path()` (`sys._MEIPASS`), not a bare relative path.

## Conventions worth preserving

- Accepted extensions live in `IMAGE_EXTENSIONS`/`SUPPORTED_EXTENSIONS`; the drop handler and the browse dialog's `BROWSE_FILETYPES` both derive from them, so adding a format is a one-line change.
- Scenario tests with agy testers: `.claude/agy-scenarios/` (see `sandbox.py` for what it needs installed).
- Control state is derived in `refresh()` (`set_busy()` calls it), not by ad-hoc `configure` calls, so labels/states can't drift apart.
- `run_pipeline`/`run_preview` use `try/except/else` so there is exactly one success path and one failure path, and the UI is always re-enabled.
