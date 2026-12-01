<div id="top" align="center">

# 📄 PDF Enhancer (v2.0 - C++ Edition)
### *High-Performance Desktop Application to Transform Scanned PDFs into Clean, Professional Documents*

[![Last Commit](https://img.shields.io/github/last-commit/ItsSp00ky/pdf_enhancer?style=flat&logo=git&logoColor=white&color=0080ff)](https://github.com/ItsSp00ky/pdf_enhancer/commits/main)
[![Top Language](https://img.shields.io/github/languages/top/ItsSp00ky/pdf_enhancer?style=flat&color=0080ff)](https://github.com/ItsSp00ky/pdf_enhancer)
[![License: MIT](https://img.shields.io/badge/License-MIT-0080ff?style=flat)](LICENSE)

*Built with:*

![C++](https://img.shields.io/badge/C%2B%2B-17-00599C?style=flat&logo=c%2B%2B&logoColor=white)
![Qt](https://img.shields.io/badge/Qt-6.8%2B-41CD52?style=flat&logo=qt&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-Computer_Vision-5C3EE8?style=flat&logo=opencv&logoColor=white)
![CMake](https://img.shields.io/badge/CMake-3.21%2B-064F8C?style=flat&logo=cmake&logoColor=white)

</div>

> [!NOTE]
> **🚀 v2.0 C++ Rewrite:** Starting with version 2.0, PDF Enhancer has been completely rewritten in **C++ and Qt 6** for instant startup, multi-threaded performance, and native binaries.
> 
> *Looking for the Python version?* It is maintained on the **[`main`](https://github.com/ItsSp00ky/pdf_enhancer/tree/main)** branch, with the same page detection and the same interface.

---

## 🧐 Overview

**PDF Enhancer** is a high-performance desktop application designed to rescue low-quality scanned or photographed documents. Using advanced computer vision techniques, it reconstructs clean, deskewed, high-contrast, and print-ready PDFs.

The application runs **100% locally and offline** on your machine—ensuring complete privacy and security for your documents with zero internet or server uploads.

---

## 🚀 Quick Start (Pre-built Binaries)

### 🪟 Windows (x64)
1. Go to the **[Releases](https://github.com/ItsSp00ky/pdf_enhancer/releases)** page.
2. Download `PDF_Enhancer_<version>_Windows_x64.zip`.
3. Extract the ZIP and double-click `PDF_Enhancer.exe` inside the folder. Keep the folder together: the program needs the DLLs beside it.

### 🐧 Linux (Ubuntu 24.04, x86_64)
1. Go to the **[Releases](https://github.com/ItsSp00ky/pdf_enhancer/releases)** page.
2. Download `PDF_Enhancer_<version>_Linux_Ubuntu-24.04_x86_64.tar.gz`.
3. Install the libraries it uses, extract and run:
   ```bash
   sudo apt install libqt6widgets6t64 libqt6pdf6 libopencv-imgproc406t64 qt6-image-formats-plugins
   tar -xzf PDF_Enhancer_*_Linux_Ubuntu-24.04_x86_64.tar.gz
   ./pdf-enhancer-linux/pdf-enhancer
   ```

The Linux binary uses the system's Qt and OpenCV, so it runs on Ubuntu 24.04. On Fedora, Arch and other releases, build it from source (below).

---

## ✨ Key Features

* **⚡ Native C++ Performance:** Instant startup and fast multi-threaded document processing powered by Qt Concurrent and OpenCV.
* **🎨 High-Contrast Document Cleaning:** Automatically converts dark, shadowed, or yellowed paper backgrounds into pure white while preserving crisp text.
* **📐 4-Point Geometry Deskewing:** Automatically detects document paper boundaries, crops background clutter, and straightens tilted scans.
* **📏 True Page Size:** Recovers the sheet's real proportions from the photo, even when the camera was tilted, and outputs A4, Letter or Legal automatically, or the size you choose (A4, Letter, Legal, A5, Original).
* **📁 Drag & Drop + Multi-File Support:** Drag and drop files directly onto the window. Supports combining loose images (JPG, PNG, TIFF, BMP) and multi-page PDFs into a single unified PDF.
* **👁️ Live Preview:** Page through the enhanced result of every page before saving.
* **📦 Resolution Control:** Four quality levels (100, 200, 300, 400 DPI) with calibrated filter scaling.
* **⌨️ Keyboard Friendly:** Ctrl+O add, Ctrl+S save, Esc cancel, Alt+Left/Right turn pages, Alt+Up/Down and Delete in the file list. Light and dark mode follow the system.
* **🔒 100% Offline & Private:** All processing happens entirely in memory on your local CPU.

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

## 🛠️ Building from Source

### Prerequisites

- **C++ Compiler:** MSVC (Visual Studio 2022) on Windows, GCC 11+ or Clang on Linux
- **CMake:** Version 3.21 or newer
- **Qt 6:** Modules `Core`, `Gui`, `Widgets`, `Pdf`, `Concurrent`; the `imageformats` plugins (Qt Image Formats) to read TIFF
- **OpenCV:** 4.x

---

### 🪟 Windows Build

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/ItsSp00ky/pdf_enhancer.git
   cd pdf_enhancer
   ```

2. **Configure & Build with CMake:**
   ```powershell
   cmake -S . -B build `
     -DCMAKE_PREFIX_PATH="C:/Qt/6.8.3/msvc2022_64" `
     -DOpenCV_DIR="C:/opencv/build"
   cmake --build build --config Release
   ```

3. **Deploy & Package (PowerShell script):**
   ```powershell
   .\scripts\release.ps1
   ```

---

### 🐧 Linux Build (Ubuntu / Debian / Fedora / Arch)

1. **Install dependencies:**
   - **Ubuntu / Debian:**
     ```bash
     sudo apt-get update
     sudo apt-get install -y cmake g++ qt6-base-dev qt6-pdf-dev libopencv-dev qt6-image-formats-plugins
     ```
   - **Fedora:**
     ```bash
     sudo dnf install -y cmake gcc-c++ qt6-qtbase-devel qt6-qtpdf-devel opencv-devel qt6-qtimageformats
     ```
   - **Arch Linux:**
     ```bash
     sudo pacman -S --needed cmake gcc qt6-base qt6-pdf opencv
     ```

2. **Build with the helper script:**
   ```bash
   chmod +x ./scripts/build_linux.sh
   ./scripts/build_linux.sh
   ```

3. **Run the tests:**
   ```bash
   ctest --test-dir build --output-on-failure
   ```

---

## 📂 Project Layout

```text
pdf_enhancer/
├── src/
│   ├── main.cpp                # Application entry point
│   ├── MainWindow.h/.cpp       # Qt 6 UI implementation & drag-and-drop
│   ├── DocumentProcessor.h/.cpp # OpenCV page detection, cleaning & PDF output
│   └── PageShape.h             # True page proportions and paper sizes (no Qt/OpenCV)
├── tests/                      # ctest: geometry and engine tests on synthetic photos
├── docs/                       # README images
├── scripts/
│   ├── build.ps1               # Windows build helper script
│   ├── release.ps1             # Windows deployment (windeployqt + zip)
│   └── build_linux.sh          # Linux build helper script
├── .github/workflows/
│   └── release.yml             # GitHub Actions CI/CD release workflow
├── CMakeLists.txt              # CMake build configuration
├── CMakePresets.json           # Standard CMake presets
├── scanner.ico / scanner.png   # Application icons
├── README.md                   # Documentation
└── LICENSE                     # MIT License
```

---

## 📜 License

MIT License - Copyright (c) 2025-2026 Ahmed Gali.
See the [LICENSE](LICENSE) file for more details.

<div align="center">
  Developed by <a href="https://github.com/ItsSp00ky">Ahmed Gali</a>
</div>
