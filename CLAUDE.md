# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A cross-platform (Windows & Linux) desktop application (C++17, Qt 6, OpenCV 4) that transforms photographed or scanned PDFs and images into clean, deskewed, high-contrast, print-ready black-and-white PDFs.

The legacy Python implementation is archived on the [`python-legacy`](https://github.com/ItsSp00ky/pdf_enhancer/tree/python-legacy) branch.

## Build Commands

### Windows (MSVC 2022 + Qt 6 + OpenCV)

```powershell
# Configure & Build Release
cmake -S . -B build -DCMAKE_PREFIX_PATH="C:/Qt/6.8.3/msvc2022_64" -DOpenCV_DIR="C:/opencv/build"
cmake --build build --config Release

# Helper scripts
.\scripts\build.ps1     # Build executable
.\scripts\release.ps1   # Deploy Qt runtime (windeployqt) and zip package
```

### Linux (Ubuntu / Fedora / Arch)

```bash
# Ubuntu / Debian dependencies
sudo apt-get install -y cmake g++ qt6-base-dev qt6-pdf-dev libopencv-dev qt6-image-formats-plugins

# Fedora dependencies
sudo dnf install -y cmake gcc-c++ qt6-qtbase-devel qt6-qtpdf-devel opencv-devel qt6-qtimageformats

# Build Release
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j$(nproc)

# Helper script
./scripts/build_linux.sh
```

## Architecture

- **`src/main.cpp`**: Qt 6 application entry point.
- **`src/MainWindow.h / .cpp`**: Two-pane Qt Widgets window: sidebar (file list with page counts, page size, quality, Save PDF, progress, status line) and a live preview with page navigation. Colors come only from `kColors` (light, dark) through one style sheet in `applyTheme()`; icons are line drawings in `kIcons`. Messages go to the status line, not popups.
  - Workers (`QThreadPool`, `QtConcurrent`) get snapshots of the settings and never touch widgets; results come back with `QMetaObject::invokeMethod(..., Qt::QueuedConnection)`. One preview renders at a time and the newest request wins.
  - Control state is derived in `refresh()`, not by ad-hoc `setEnabled` calls.
- **`src/DocumentProcessor.h / .cpp`**: the pipeline, without UI (built as `pdf_enhancer_engine`, shared with the tests):
  1. `countPages` / `loadPage`: one page at a time (multi-frame TIFF = several pages). Input problems throw `SourceError` with a message for the user that names the file. PDF pages render at no more than 50 megapixels.
  2. `findPageQuad`: HSV paper mask, open/close, largest region, holes filled, a 15 px opening cuts thin bridges to bright things beside the sheet (desk mats); 4 corners, >15% of the frame, not reaching two frame corners.
  3. `processPage`: `page_shape::pageAspect` recovers the true proportions (issue #16: never size the page from the photographed edges). Auto snaps to A4/Letter/Legal unless the sheet touches the photo's edge; a chosen size fills the page only for a sheet within 8% of its shape, otherwise margins. Undetected pages are fitted, never stretched; PDF pages keep their size. Then adaptive threshold + median.
  4. `convert`: writes to a `.part` file beside the target and renames it into place, so a failure or cancel never damages an existing file; refuses to overwrite a source, also through links.
- **`src/PageShape.h`**: geometry only, no Qt/OpenCV.

## Tests

`ctest --test-dir build --output-on-failure` (needs no display). `PDFE_SAMPLE=/path/to/photos.pdf build/engine_test` also checks a real PDF of A4 photos.

The Python version on `main` has the same pipeline; keep the two in step.

## Conventions

- Keep all business logic and image transformation in `DocumentProcessor`, keeping `MainWindow` focused on UI and threading.
- Use `QtConcurrent::run` with `QFutureWatcher` for long-running document processing tasks to keep the UI loop unblocked.
- All file paths and cross-platform operations should use `QFileInfo` and `QDir::toNativeSeparators`.
