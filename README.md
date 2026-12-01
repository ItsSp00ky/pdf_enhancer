<div id="top" align="center">

# 📄 PDF Enhancer
### *Transform Scanned PDFs into Professional-Quality Documents*

[![Last Commit](https://img.shields.io/github/last-commit/ItsSp00ky/pdf_enhancer?style=flat&logo=git&logoColor=white&color=0080ff)](https://github.com/ItsSp00ky/pdf_enhancer/commits/main)
[![Top Language](https://img.shields.io/github/languages/top/ItsSp00ky/pdf_enhancer?style=flat&color=0080ff)](https://github.com/ItsSp00ky/pdf_enhancer)
[![License: MIT](https://img.shields.io/badge/License-MIT-0080ff?style=flat)](LICENSE)

*Built with:*

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-Computer_Vision-013243?style=flat&logo=numpy&logoColor=white)
![CustomTkinter](https://img.shields.io/badge/GUI-CustomTkinter-005FB8?style=flat)
![PDFium](https://img.shields.io/badge/PDF-PDFium-FF0000?style=flat)

</div>

---

## 🧐 Overview

**PDF Enhancer** is a specialized desktop application designed to rescue low-quality scanned or photographed documents. Using advanced computer vision techniques, it reconstructs clean, high-contrast, and print-ready PDFs. 

The tool runs **100% locally** on your machine—ensuring complete privacy for your sensitive documents with no internet or server uploads required.

---

## 🚀 Quick Start

### 🪟 Windows
1. Go to the **[Releases](https://github.com/ItsSp00ky/pdf_enhancer/releases)** page.
2. Download the latest `PDF_Enhancer_v1.1.exe` (or `PDF_Enhancer_Windows.exe`).
3. Double-click to run!

### 🐧 Linux (Fedora, Ubuntu, Arch, etc.)
#### Option A: Standalone Binary (No Python setup needed)
1. Go to the **[Releases](https://github.com/ItsSp00ky/pdf_enhancer/releases)** page.
2. Download `PDF_Enhancer_Linux_x86_64` (or `PDF_Enhancer_Linux_x86_64.tar.gz`).
3. Make it executable and run:
   ```bash
   chmod +x PDF_Enhancer_Linux_x86_64
   ./PDF_Enhancer_Linux_x86_64
   ```

#### Option B: Automated Linux / Fedora Installer
Clone and run the automated installer (sets up dependencies, app menu shortcut, and icon):
```bash
git clone https://github.com/ItsSp00ky/pdf_enhancer.git
cd pdf_enhancer
./install_linux.sh
```
*Note for Fedora users:* If installing manually without the script, install Tkinter via `sudo dnf install python3-tkinter`.

---

## ✨ Key Features

* **🎨 Professional Enhancement:** Automatically converts shadowed or gray backgrounds into pure white while maintaining crisp, black text using adaptive Gaussian thresholding.
* **📐 Smart Geometry Correction:** Automatically detects document borders, crops excess background, and straightens tilted (skewed) pages via 4-point perspective transform.
* **📏 True Page Size:** Recovers the sheet's real proportions from the photo and outputs A4, Letter or Legal automatically, or the size you choose (A4, Letter, Legal, A5, Original).
* **📁 Drag & Drop + Multi-File Support:** Drag and drop files directly into the window. Seamlessly combine multiple PDFs and images (PNG, JPG, TIFF, BMP) into a single unified output PDF.
* **🗜️ Ultra-Compact Output:** Saves output using 1-bit CCITT Group 4 fax compression for crisp text with file sizes up to ~20x smaller than standard scans.
* **👁️ Live Preview:** Page through the enhanced result of every page before saving.
* **⚡ Multi-threaded Engine:** Background worker threads keep the UI fluid and responsive with real-time page-by-page progress status.
* **📦 Resolution Control:** Four quality levels (100, 200, 300, 400 DPI) to balance scan crispness and processing speed.
* **🔒 100% Local & Private:** Processes all files entirely offline on your computer.

---

## 🖼️ Preview

Handwritten notes on A4, photographed at an angle on a desk, and the pages PDF Enhancer made from them: straight, cropped, black and white, and still A4.

![Two phone photos of a tilted A4 page, and the clean pages made from them](docs/before_after.jpg)

<table>
  <tr>
    <td><img src="docs/app_light.png" alt="PDF Enhancer in light mode, previewing page 7 of a 7-page PDF of photos"></td>
    <td><img src="docs/app_dark.png" alt="PDF Enhancer in dark mode, previewing the same page"></td>
  </tr>
</table>

---

## ⚙️ Developer Installation

If you prefer to run from source or build the executable yourself:

### Option 1: Using `uv` (Recommended)

[`uv`](https://github.com/astral-sh/uv) is an extremely fast Python package and project manager.

```bash
# 1. Clone the repository
git clone https://github.com/ItsSp00ky/pdf_enhancer.git
cd pdf_enhancer

# 2. Sync dependencies into virtual environment
uv sync

# 3. Run the application
uv run python main.py

# (Optional) Build standalone executable
uv sync --all-groups
uv run pyinstaller main.spec
```

### Option 2: Using `conda`

```bash
# 1. Create and activate environment from environment.yml
conda env create -f environment.yml
conda activate pdf-enhancer

# 2. Run the application
python main.py
```

### Option 3: Using standard `pip` / `venv`

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the application
python main.py
```

---

## 🚀 Usage

1. **Add files:** Drop PDFs and photos into the window, or click **Add files**. Reorder them with the arrow buttons.
2. **Check the preview:** Page through the result. **Page size** is Auto by default; pick a size if Auto guessed wrong, or **Original (no crop)** to keep the whole picture.
3. **Pick a quality:** Standard (200 DPI) suits most documents.
4. **Save PDF:** Choose a filename. The document opens when it is done; **Cancel** stops without saving anything.

| Shortcut | Action |
|---|---|
| Ctrl+O / Ctrl+S | Add files / Save PDF |
| Alt+Left / Alt+Right | Previous / next preview page |
| Alt+Up / Alt+Down, Delete | Reorder / remove the selected files |
| Esc | Cancel saving |

---

## 📜 License

MIT License - Copyright (c) 2025 Ahmed Gali.
See the [LICENSE](LICENSE) file for more details.

<div align="center">
  Developed by <a href="https://github.com/ItsSp00ky">Ahmed Gali</a>
</div>
