# Ahmed Gali
# Copyright (c) 2025 Ahmed Gali
# Licensed under the MIT License

import errno
import io
import math
import os
import secrets
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from collections import namedtuple
from tkinter import TclError, filedialog, font as tkfont, messagebox, ttk
from urllib.parse import unquote, urlparse

import customtkinter as ctk
import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk, UnidentifiedImageError
from tkinterdnd2 import DND_FILES, TkinterDnD

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif")
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS + (".pdf",)


def patterns(extensions):
    """Dialog filter; Tk matches case everywhere but on Windows, and cameras write .JPG."""
    upper = () if sys.platform == "win32" else tuple(ext.upper() for ext in extensions)
    return " ".join(f"*{ext}" for ext in (*extensions, *upper))


IMAGE_FILETYPES = [("Image Files", patterns(IMAGE_EXTENSIONS))]
PDF_FILETYPES = [("PDF Files", patterns((".pdf",)))]
# "Supported" first so the browse dialog accepts either kind without switching filter.
BROWSE_FILETYPES = [
    ("Supported Files", patterns(SUPPORTED_EXTENSIONS)),
] + PDF_FILETYPES + IMAGE_FILETYPES

DETECT_HEIGHT = 800         # page detection runs on a downscaled copy of this height
MIN_PAGE_AREA_RATIO = 0.15  # a candidate quad must cover this much of the frame
MAX_RENDER_PIXELS = 50e6   # a PDF may declare a page of any size; render no more than this

# Portrait (width, height) in PDF points.
PAPER_SIZES = {name: (w * 72 / 25.4, h * 72 / 25.4) for name, w, h in (
    ("A4", 210, 297), ("Letter", 215.9, 279.4), ("Legal", 215.9, 355.6), ("A5", 148, 210))}
AUTO, ORIGINAL = "Auto", "Original (no crop)"
PAPER_CHOICES = [AUTO, *PAPER_SIZES, ORIGINAL]
# A5 has A4's shape, so it can only be chosen by hand.
AUTO_PAPERS = ("A4", "Letter", "Legal")
SNAP_TOLERANCE = 0.044      # half the gap between A4's and Letter's proportions
FORCE_TOLERANCE = 0.08       # a chosen paper size may correct a sheet's measured proportions by this much
QUALITY_DPI = {"Draft (100 DPI)": 100, "Standard (200 DPI)": 200, "High (300 DPI)": 300, "Maximum (400 DPI)": 400}

# PDFium is not thread-safe: preview and conversion run on different threads.
PDF_LOCK = threading.Lock()

# One page of input. size_pt is set for PDF pages, focal_px only when EXIF gives it.
Source = namedtuple("Source", "image size_pt focal_px", defaults=(None, None))


class SourceError(Exception):
    """An input file cannot be used; the message is written for the user."""


class Cancelled(Exception):
    pass


# --- RESOURCE HELPER FOR EXE ---
def resource_path(relative_path):
    """ Get absolute path to resource, works for dev and for PyInstaller """
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


# --- Geometry & Cropping Helpers ---
def order_points(pts):
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    offsets = pts - pts.mean(axis=0)
    clockwise = pts[np.argsort(np.arctan2(offsets[:, 1], offsets[:, 0]))]
    return np.roll(clockwise, -int(np.argmin(clockwise.sum(axis=1))), axis=0).astype(np.float64)


def edge_lengths(rect):
    """Longest photographed (width, height) of an ordered quad, in pixels."""
    tl, tr, br, bl = rect
    return (max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)),
            max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))


def page_aspect(rect, image_size, focal_px=None):
    """True height/width of the sheet behind an ordered quad.

    The photographed edges cannot be used directly: tilting the camera
    foreshortens one direction, which is what squashed A4 pages (issue #16).
    This is Zhang & He's whiteboard rectification with the principal point at
    the image centre. The focal length comes from EXIF or is assumed to be a
    phone main camera's; deriving it from the quad is too noisy to use.
    """
    w, h = edge_lengths(rect)
    naive = h / max(w, 1e-6)
    diagonal = math.hypot(*image_size)
    if not focal_px or not 0.3 <= focal_px / diagonal <= 5:
        focal_px = 0.6 * diagonal
    centred = rect - np.array(image_size) / 2
    tl, tr, br, bl = np.column_stack([centred, np.ones(4)])
    with np.errstate(divide="ignore", invalid="ignore"):
        k2 = np.dot(np.cross(tl, br), bl) / np.dot(np.cross(tr, br), bl)
        k3 = np.dot(np.cross(tl, br), tr) / np.dot(np.cross(bl, br), tr)
        scale = np.array([1 / focal_px, 1 / focal_px, 1])
        aspect = np.linalg.norm((k3 * bl - tl) * scale) / np.linalg.norm((k2 * tr - tl) * scale)
    # A quad no real camera position explains gives an absurd ratio; trust the edges then.
    return float(aspect) if np.isfinite(aspect) and 0.4 < aspect / naive < 2.5 else float(naive)


def oriented(size, aspect):
    """Turn a portrait paper size to landscape when the page is wider than tall."""
    return size if aspect >= 1 else size[::-1]


def fit_inside(box, aspect):
    """Largest (width, height) with this height/width ratio inside box."""
    width = min(box[0], box[1] / aspect)
    return width, width * aspect


def nearest_paper(aspect):
    """(paper size, relative shape difference) of the closest automatic paper."""
    candidates = [oriented(PAPER_SIZES[name], aspect) for name in AUTO_PAPERS]
    best = min(candidates, key=lambda s: abs(math.log(s[1] / s[0] / aspect)))
    return best, abs(math.log(best[1] / best[0] / aspect))


def pixel_size(size_pt, dpi, available):
    """Output pixels for a physical size: at most `dpi`, never upscaled past `available`."""
    inches = [side / 72 for side in size_pt]
    dpi = min(dpi, max(available[0] / inches[0], available[1] / inches[1]))
    return tuple(max(1, round(side * dpi)) for side in inches)


def warp_page(img_pil, rect, out_size):
    """Perspective-correct the ordered quad onto an out_size image."""
    edges = edge_lengths(rect)
    shrink = int(min(edges[0] / out_size[0], edges[1] / out_size[1]))
    if shrink > 1:  # bicubic sampling alone would skip source pixels
        img_pil = img_pil.reduce(shrink)
        rect = rect / shrink
    w, h = out_size
    rows, target = [], []
    for (u, v), (x, y) in zip(((0, 0), (w, 0), (w, h), (0, h)), rect):
        rows += [[u, v, 1, 0, 0, 0, -u * x, -v * x], [0, 0, 0, u, v, 1, -u * y, -v * y]]
        target += [x, y]
    coefficients = np.linalg.solve(np.array(rows, float), np.array(target, float))
    return img_pil.transform(out_size, Image.Transform.PERSPECTIVE, coefficients.tolist(),
                             resample=Image.Resampling.BICUBIC)


def region_runs(mask):
    """Horizontal runs (row, start, end) of a boolean mask, and the 4-connected region each belongs to."""
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    ys, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]

    # Union-find over horizontal runs, joining runs that overlap the row above.
    parent = list(range(len(ys)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    y_list, s_list, e_list = ys.tolist(), starts.tolist(), ends.tolist()
    above = 0
    for i, y in enumerate(y_list):
        while y_list[above] < y - 1 or (y_list[above] == y - 1 and e_list[above] <= s_list[i]):
            above += 1
        j = above
        while y_list[j] == y - 1 and s_list[j] < e_list[i]:
            parent[root(j)] = root(i)
            j += 1

    return ys, starts, ends, np.array([root(i) for i in range(len(ys))], dtype=int)


def region_mask(mask, pick):
    """Only the regions of a mask that pick(regions, run lengths) selects."""
    ys, starts, ends, regions = region_runs(mask)
    marks = np.zeros((mask.shape[0], mask.shape[1] + 1), np.int8)
    if len(ys):
        keep = pick(regions, ends - starts)
        marks[ys[keep], starts[keep]] = 1
        marks[ys[keep], ends[keep]] = -1
    return np.cumsum(marks, axis=1)[:, :-1] > 0


def largest_region(mask):
    return region_mask(mask, lambda regions, lengths: regions == np.bincount(regions, weights=lengths).argmax())


def without_holes(mask):
    """Fill everything the mask encloses: writing and tables inside a sheet."""
    outside = region_mask(np.pad(~mask, 1, constant_values=True), lambda regions, lengths: regions == regions[0])
    return ~outside[1:-1, 1:-1]


def outline_points(mask):
    ys, starts, ends, _ = region_runs(mask)
    return np.concatenate([np.column_stack([x, y]) for x in (starts, ends) for y in (ys, ys + 1)]).astype(np.float32)


def region_quad(region):
    """The four corners of a region shaped like a sheet, or None."""
    small_h, small_w = region.shape
    pts = outline_points(region)
    if len(pts) < 4:
        return None

    # Graham scan convex hull
    start = pts[np.lexsort((pts[:, 0], pts[:, 1]))[0]]
    diff = pts - start
    angles = np.arctan2(diff[:, 1], diff[:, 0])
    dists = np.hypot(diff[:, 0], diff[:, 1])
    order = np.lexsort((-dists, angles))
    # Keep the farthest point per direction: nearer ones would pop it as collinear.
    order = order[np.r_[True, np.diff(angles[order]) > 0]]
    sorted_pts = pts[order]

    hull = [start, sorted_pts[0]]
    for p in sorted_pts[1:]:
        while len(hull) >= 2:
            v1 = hull[-1] - hull[-2]
            v2 = p - hull[-1]
            cross = v1[0] * v2[1] - v1[1] * v2[0]
            if cross <= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    hull = np.array(hull, dtype=np.float32)
    # Start at a certain corner: simplification always keeps its first point.
    hull = np.roll(hull, -int(np.argmax(np.linalg.norm(hull - hull.mean(axis=0), axis=1))), axis=0)

    # Perimeter
    diffs = np.diff(np.vstack([hull, hull[0]]), axis=0)
    perim = np.sum(np.hypot(diffs[:, 0], diffs[:, 1]))

    # Douglas-Peucker polygon simplification (at 2% perimeter)
    def point_line_distance(pts_arr, p1, p2):
        diff_l = p2 - p1
        norm_l = np.hypot(diff_l[0], diff_l[1])
        if norm_l < 1e-6:
            return np.hypot(pts_arr[:, 0] - p1[0], pts_arr[:, 1] - p1[1])
        return np.abs(diff_l[0] * (p1[1] - pts_arr[:, 1]) - (p1[0] - pts_arr[:, 0]) * diff_l[1]) / norm_l

    def dp(pts_arr, eps):
        if len(pts_arr) <= 2:
            return pts_arr
        dists_arr = point_line_distance(pts_arr[1:-1], pts_arr[0], pts_arr[-1])
        dmax_i = np.argmax(dists_arr) + 1
        if dists_arr[dmax_i - 1] > eps:
            r1 = dp(pts_arr[:dmax_i + 1], eps)
            r2 = dp(pts_arr[dmax_i:], eps)
            return np.vstack((r1[:-1], r2))
        return np.array([pts_arr[0], pts_arr[-1]])

    closed_hull = np.vstack([hull, hull[0]])
    approx = dp(closed_hull, 0.02 * perim)
    if np.allclose(approx[0], approx[-1]):
        approx = approx[:-1]

    if len(approx) != 4:
        return None

    # Shoelace formula for polygon area
    x_coords, y_coords = approx[:, 0], approx[:, 1]
    area = 0.5 * np.abs(np.dot(x_coords, np.roll(y_coords, 1)) - np.dot(y_coords, np.roll(x_coords, 1)))
    if area < MIN_PAGE_AREA_RATIO * small_w * small_h:
        return None

    # A region reaching two or more frame corners is not a sheet lying in view: it is a
    # digital page, a flatbed scan or the bright part of a picture. Cropping would lose content.
    frame = np.array([[0, 0], [small_w, 0], [small_w, small_h], [0, small_h]])
    if (np.abs(order_points(approx) - frame).max(axis=1) <= 0.01 * max(small_w, small_h)).sum() >= 2:
        return None

    return approx


def find_page_quad(img_pil):
    """Locate the document corners in full-resolution coordinates, or None."""
    orig_w, orig_h = img_pil.size
    scale = min(1.0, DETECT_HEIGHT / orig_h)
    if scale < 1.0:
        small_w = max(1, int(orig_w * scale))
        small_h = max(1, int(orig_h * scale))
        small = img_pil.resize((small_w, small_h), Image.Resampling.BILINEAR)
    else:
        small = img_pil
        small_w, small_h = orig_w, orig_h

    rgb = np.asarray(small.convert("RGB"), dtype=np.float32)
    max_c = rgb.max(axis=2)
    min_c = rgb.min(axis=2)

    # Paper mask: V >= 100 and S <= 60 (OpenCV HSV equivalent: [0,0,100] to [180,60,255])
    mask = (max_c >= 100.0) & ((max_c - min_c) <= (60.0 / 255.0) * max_c)

    mask_img = Image.fromarray(mask.astype(np.uint8) * 255)
    # Open / Close morphology with 5x5 kernel
    opened = mask_img.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
    closed = opened.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))

    # Only the biggest bright region: a cup or a second sheet must not stretch the hull.
    region = largest_region(np.asarray(closed) > 0)
    # Cut what thin bridges join to it, such as the pattern of a desk mat. Writing is filled in first,
    # so that a table is not cut up; if the cut leaves no sheet, the region as it was may still be one.
    solid = Image.fromarray(without_holes(region)).convert("L")
    cut = np.asarray(solid.filter(ImageFilter.MinFilter(15)).filter(ImageFilter.MaxFilter(15))) > 0
    quad = region_quad(largest_region(cut))
    if quad is None:
        quad = region_quad(region)
    return None if quad is None else quad * [orig_w / small_w, orig_h / small_h]


def binarise(img_pil, dpi):
    """Adaptive Gaussian threshold; returns an "L" image holding only 0 and 255."""
    gray = img_pil.convert("L")
    # Radius scaled with DPI for consistent stroke width
    radius = max(1.0, (dpi / 200.0) * 3.5)
    blurred = gray.filter(ImageFilter.GaussianBlur(radius=radius))
    arr_g = np.asarray(gray, dtype=np.int16)
    arr_b = np.asarray(blurred, dtype=np.int16)
    binary = np.where(arr_g > (arr_b - 10), 255, 0).astype(np.uint8)
    return Image.fromarray(binary).filter(ImageFilter.MedianFilter(size=3 if dpi < 300 else 5))


def on_sheet(page, size_pt, dpi):
    """The page centered on a white sheet of the given size."""
    sheet = Image.new("L", tuple(max(1, round(s * dpi / 72)) for s in size_pt), 255)
    sheet.paste(page, ((sheet.width - page.width) // 2, (sheet.height - page.height) // 2))
    return sheet


def process_single_page(source, dpi=200, paper=AUTO):
    """Crop, deskew and binarise one Source; returns (1-bit image, page size in points)."""
    img = source.image
    quad = None if paper == ORIGINAL else find_page_quad(img)

    if quad is not None:
        rect = order_points(quad)
        aspect = page_aspect(rect, img.size, source.focal_px)
        if paper == AUTO:
            size_pt, difference = nearest_paper(aspect)
            size = np.array(img.size)
            cut_off = np.minimum(rect, size - rect).min() <= 0.004 * max(img.size)  # it runs out of the frame
            if cut_off or difference > SNAP_TOLERANCE:  # a receipt, a card: keep its own shape
                size_pt = fit_inside(oriented(PAPER_SIZES["A4"], aspect), aspect)
        else:
            size_pt = box = oriented(PAPER_SIZES[paper], aspect)
            if max(aspect * box[0] / box[1], box[1] / box[0] / aspect) > 1 + FORCE_TOLERANCE:
                size_pt = fit_inside(box, aspect)  # another shape of sheet: margins, not stretching
        # Corners are only known to a detection pixel; step in by 1.5 to leave the paper's edge out.
        inset = 1.5 * max(1.0, img.height / DETECT_HEIGHT)
        rect = rect + (rect.mean(axis=0) - rect) * min(0.02, 2 * inset / min(edge_lengths(rect)))
        out = pixel_size(size_pt, dpi, edge_lengths(rect))
        page_dpi = out[0] * 72 / size_pt[0]
        page = binarise(warp_page(img, rect, out), page_dpi)
        if paper in PAPER_SIZES:
            return on_sheet(page, box, page_dpi).convert("1"), box
        return page.convert("1"), size_pt

    # No sheet found: the picture is scaled to fit a page but never stretched.
    aspect = img.height / img.width
    if paper in PAPER_SIZES:
        box = oriented(PAPER_SIZES[paper], aspect)
        size_pt = fit_inside(box, aspect)
    elif source.size_pt:
        box = size_pt = source.size_pt
    else:
        box, difference = nearest_paper(aspect)
        if difference > 0.01:
            box = oriented(PAPER_SIZES["A4"], aspect)
        box = size_pt = fit_inside(box, aspect)
    out = pixel_size(size_pt, dpi, img.size)
    if out != img.size:
        img = img.resize(out, Image.Resampling.LANCZOS)
    page_dpi = out[0] * 72 / size_pt[0]
    page = binarise(img, page_dpi)
    if paper in PAPER_SIZES:
        page = on_sheet(page, box, page_dpi)
    return page.convert("1"), box


# --- Input Loading ---
def is_pdf(path):
    """Input kind is decided per file by extension - there is no global mode."""
    return path.lower().endswith(".pdf")


def load_image(path, frame=0):
    """Load an image as a Source: RGB, upright, transparency flattened onto white."""
    with Image.open(path) as opened:
        if frame:
            opened.seek(frame)
        focal_35mm = opened.getexif().get_ifd(0x8769).get(0xA405)  # FocalLengthIn35mmFilm
        img = ImageOps.exif_transpose(opened)
        if img.mode[0] in "IF":  # 16/32-bit greyscale: convert("RGB") would clip it to white
            values = np.asarray(img, dtype=np.float64)
            top = max(values.max(), 1.0)
            top = 1.0 if top <= 1 else 255.0 if top <= 255 else 65535.0 if top <= 65535 else top
            img = Image.fromarray((np.clip(values / top, 0, 1) * 255).astype(np.uint8))
        if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
            rgba = img.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, (255, 255, 255))
            rgb.paste(rgba, mask=rgba)
        else:
            rgb = img.convert("RGB")
    try:
        focal_px = float(focal_35mm) / 43.27 * math.hypot(*rgb.size)
    except (TypeError, ValueError, ZeroDivisionError):
        focal_px = None
    return Source(rgb, focal_px=focal_px)


def load_pdf_page(path, number, dpi):
    with PDF_LOCK, pdfium.PdfDocument(path) as doc:
        page = doc[number]
        try:
            size_pt = page.get_size()
            scale = min(dpi / 72.0, math.sqrt(MAX_RENDER_PIXELS / max(size_pt[0] * size_pt[1], 1)))
            return Source(page.render(scale=scale).to_pil().convert("RGB"), size_pt=size_pt)
        finally:
            page.close()


def explain(error):
    """Plain-language reason a file could not be read."""
    if isinstance(error, pdfium.PdfiumError):
        if "password" in str(error).lower():
            return "is password-protected. Save a copy without the password and add that."
        return "is not a readable PDF."
    if isinstance(error, FileNotFoundError):
        return "can't be found. It may have been moved or deleted."
    if isinstance(error, PermissionError):
        return "can't be opened. You don't have permission to read it."
    if isinstance(error, (Image.DecompressionBombError, MemoryError)):
        return "is too large to process."
    if isinstance(error, UnidentifiedImageError):
        return "is not a readable image."
    return "is damaged or incomplete. Open it in another program and save a new copy."


def load_page(path, number, dpi):
    """Load one page of one file. Raises SourceError naming the file."""
    try:
        return load_pdf_page(path, number, dpi) if is_pdf(path) else load_image(path, number)
    except Exception as e:  # PDFium and Pillow raise many types on hostile files
        raise SourceError(f"{os.path.basename(path)} {explain(e)}") from e


def count_pages(path):
    """Pages in one file. Raises SourceError naming the file."""
    try:
        if is_pdf(path):
            open(path, "rb").close()  # PDFium reports "no permission" as "not a PDF"
            with PDF_LOCK, pdfium.PdfDocument(path) as doc:
                pages = len(doc)
        else:
            with Image.open(path) as img:
                # Only TIFF frames are pages; phone JPEGs (MPO) carry extra frames that are not.
                pages = getattr(img, "n_frames", 1) if img.format == "TIFF" else 1
    except Exception as e:
        raise SourceError(f"{os.path.basename(path)} {explain(e)}") from e
    if not pages:
        raise SourceError(f"{os.path.basename(path)} has no pages.")
    return pages


def is_source(output_path, paths):
    """True if output_path is one of the inputs, also through a link."""
    return any(os.path.exists(output_path) and os.path.exists(p) and os.path.samefile(output_path, p) for p in paths)


def convert(paths, dpi, paper, output_path, progress=lambda done, total: None, cancelled=lambda: False):
    """Enhance every page of every file, in order, into one PDF at output_path.

    The result is written beside the target and moved into place only when
    complete, so a failure or cancel leaves an existing file untouched.
    """
    if is_source(output_path, paths):
        raise SourceError("That would overwrite one of your source files. Choose a different name.")
    jobs = [(path, number) for path in paths for number in range(count_pages(path))]
    if not jobs:
        raise SourceError("There are no pages to save.")

    if os.path.isdir(output_path):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR))
    partial = os.path.join(os.path.dirname(os.path.abspath(output_path)), f".pdf-enhancer-{secrets.token_hex(6)}.part")
    with PDF_LOCK:
        merged = pdfium.PdfDocument.new()
    try:
        open(partial, "xb").close()  # an unwritable folder is reported now, not after every page
        for index, (path, number) in enumerate(jobs):
            if cancelled():
                raise Cancelled
            progress(index, len(jobs))
            page, size_pt = process_single_page(load_page(path, number, dpi), dpi, paper)
            # Pillow writes each 1-bit page with CCITT G4 compression; PDFium merges the
            # compressed pages. Pillow's own multi-page save keeps every page decoded in memory.
            single = io.BytesIO()
            page.save(single, "PDF", dpi=(page.width * 72 / size_pt[0], page.height * 72 / size_pt[1]))
            single.seek(0)
            with PDF_LOCK, pdfium.PdfDocument(single) as doc:
                merged.import_pages(doc)
        if cancelled():
            raise Cancelled
        data = io.BytesIO()  # PDFium swallows write errors such as a full disk; Python's file does not
        with PDF_LOCK:
            merged.save(data)
        with open(partial, "wb") as f:
            f.write(data.getbuffer())
        os.replace(partial, output_path)
    finally:
        with PDF_LOCK:
            merged.close()
        if os.path.exists(partial):
            os.remove(partial)
    return len(jobs)


def open_with_default_app(path):
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        print(f"Error opening file: {e}")


# --- GUI ---
# Palette: https://colorhunt.co/palette/2135553e5879d8c4b6f5efe7 as (light, dark) pairs.
# Shades between its colors and the error red are derived. Text keeps 4.5:1 and "edge" 3:1 on what is behind it.
COLORS = {
    "panel": ("#fcfaf7", "#213555"),
    "stage": ("#ede3d9", "#15233a"),
    "field": ("#ffffff", "#1a2b45"),
    "edge": ("#94806f", "#7c93b3"),
    "control": ("#efe6dc", "#304a70"),
    "control_hover": ("#e3d6c9", "#3e5879"),
    "text": ("#213555", "#f5efe7"),
    "muted": ("#3e5879", "#d8c4b6"),
    "accent": ("#213555", "#d8c4b6"),
    "accent_hover": ("#3e5879", "#f5efe7"),
    "on_accent": ("#f5efe7", "#213555"),
    "error": ("#9c3426", "#f2a99d"),
}
# Lines on a 24x24 grid.
ICONS = {
    "add": [[(12, 5), (12, 19)], [(5, 12), (19, 12)]],
    "up": [[(12, 19), (12, 5)], [(6, 11), (12, 5), (18, 11)]],
    "down": [[(12, 5), (12, 19)], [(6, 13), (12, 19), (18, 13)]],
    "remove": [[(4, 7), (20, 7)], [(6, 7), (7, 20), (17, 20), (18, 7)], [(9, 7), (9, 4), (15, 4), (15, 7)]],
    "previous": [[(14, 5), (8, 12), (14, 19)]],
    "next": [[(10, 5), (16, 12), (10, 19)]],
    "open": [[(6, 10), (12, 16), (18, 10)]],
    "drop": [[(12, 16), (12, 4)], [(7, 9), (12, 4), (17, 9)], [(4, 15), (4, 20), (20, 20), (20, 15)]],
    "error": [[(12, 4), (21, 20), (3, 20), (12, 4)], [(12, 10), (12, 14)], [(12, 17), (12, 17)]],
    "done": [[(5, 13), (10, 18), (19, 7)]],
}


def draw_icon(name, color, size):
    """RGBA icon, drawn large and scaled down so that its lines are smooth."""
    unit, half = size * 4 / 24, size * 4 / 24
    img = Image.new("RGBA", (size * 4, size * 4), color + "00")
    draw = ImageDraw.Draw(img)
    for line in ICONS[name]:
        points = [(x * unit, y * unit) for x, y in line]
        draw.line(points, fill=color, width=round(half * 2))
        for x, y in points:
            draw.ellipse((x - half, y - half, x + half, y + half), fill=color)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def icon(name, color, size=18):
    light, dark = (draw_icon(name, c, size * 3) for c in COLORS[color])
    return ctk.CTkImage(light, dark, (size, size))


def rounded_box(size, radius, fill, edge, edge_width, outside):
    """A rounded rectangle as an image, for ttk widgets: ttk itself only draws square ones."""
    k = 4
    img = Image.new("RGB", (size * k, size * k), outside)
    ImageDraw.Draw(img).rounded_rectangle((0, 0, size * k - 1, size * k - 1), radius * k, fill, edge, edge_width * k)
    return img.resize((size, size), Image.Resampling.LANCZOS)


class Tooltip:
    """Names an icon button on hover and on keyboard focus."""

    def __init__(self, widget, text):
        self.widget, self.text, self.window, self.job = widget, text, None, None
        for event, action in (("<Enter>", self.schedule), ("<FocusIn>", self.schedule), ("<Leave>", self.hide),
                              ("<FocusOut>", self.hide), ("<Button>", self.hide), ("<Key>", self.hide), ("<Unmap>", self.hide)):
            widget.bind(event, lambda e, action=action: action(), add="+")

    def schedule(self):
        self.hide()
        self.job = self.widget.after(400, self.show)

    def show(self):
        self.job = None
        dark = ctk.get_appearance_mode() == "Dark"
        self.window = window = tk.Toplevel(self.widget)
        window.wm_overrideredirect(True)
        tk.Label(window, text=self.text, padx=8, pady=4, bg=COLORS["accent"][dark], fg=COLORS["on_accent"][dark]).pack()
        window.update_idletasks()
        x = min(self.widget.winfo_rootx(), self.widget.winfo_screenwidth() - window.winfo_reqwidth() - 8)
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        if y + window.winfo_reqheight() > self.widget.winfo_screenheight():
            y = self.widget.winfo_rooty() - window.winfo_reqheight() - 8
        window.wm_geometry(f"+{max(0, x)}+{y}")

    def hide(self):
        if self.job:
            self.widget.after_cancel(self.job)
        if self.window:
            self.window.destroy()
        self.job = self.window = None


class Button(ctk.CTkButton):
    """CTkButton that can be reached with Tab, pressed with Space or Enter, and shows its focus.

    The focus ring is drawn around the button, so its parent needs 4 px of room on every side.
    """
    KINDS = {  # fill, hover, text
        "normal": ("control", "control_hover", "text"),
        "primary": ("accent", "accent_hover", "on_accent"),
        "plain": ("panel", "control", "text"),
    }

    def __init__(self, master, kind="normal", icon_name=None, tip=None, height=36, corner_radius=8, **kwargs):
        self._fill, hover, self._ink = self.KINDS[kind]
        self._icons = {on: icon(icon_name, self._ink if on else "edge") for on in (True, False)} if icon_name else None
        super().__init__(master, height=height, corner_radius=corner_radius, fg_color=COLORS[self._fill],
                         hover_color=COLORS[hover], text_color=COLORS[self._ink], text_color_disabled=COLORS["edge"],
                         image=self._icons[True] if self._icons else None, **kwargs)
        self._ring = ctk.CTkFrame(master, corner_radius=corner_radius + 4, fg_color="transparent",
                                  bg_color=kwargs.get("bg_color", "transparent"),
                                  border_width=2, border_color=COLORS["accent"])
        self._canvas.configure(takefocus=True)
        self._canvas.bind("<FocusIn>", lambda e: self.show_focus(True), add="+")
        self._canvas.bind("<FocusOut>", lambda e: self.show_focus(False), add="+")
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self._canvas.bind(key, lambda e: self.invoke(), add="+")
        self.tooltip = Tooltip(self._canvas, tip) if tip else None

    def show_focus(self, focused):
        if focused and self.cget("state") != "disabled":
            gap = round(4 * self._get_widget_scaling())
            # Not CTkFrame.place(), which refuses a size.
            tk.Place.place_configure(self._ring, in_=self, x=-gap, y=-gap, relwidth=1, relheight=1, width=2 * gap, height=2 * gap,
                                     bordermode="outside")
            tk.Misc.lower(self._ring, self)
        else:
            tk.Place.place_forget(self._ring)

    def has_focus(self):
        try:
            return self.focus_get() is self._canvas
        except KeyError:  # focus is in a ttk dropdown list, which tkinter does not know
            return False

    def focus_set(self):
        self._canvas.focus_set()

    def configure(self, require_redraw=False, **kwargs):
        super().configure(require_redraw=require_redraw, **kwargs)
        if "state" in kwargs:
            on = kwargs["state"] != "disabled"
            self._canvas.configure(takefocus=on)  # a disabled button must not be a Tab stop
            super().configure(fg_color=COLORS[self._fill if on or self._fill == "panel" else "control"])
            if self._icons:
                super().configure(image=self._icons[on])
            if not on:
                self.show_focus(False)


def count_text(pages):
    return "1 page" if pages == 1 else f"{pages} pages"


class InputFile:
    """One row of the file list. pages is None while it is being read."""

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.pages = None
        self.error = None


# Inherit from TkinterDnD.DnDWrapper to enable drag and drop in CTk
class ScannerApp(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self, paths=()):
        super().__init__(fg_color=COLORS["stage"])
        try:
            if self.tk.call("tk::pkgconfig", "get", "fontsystem") == "x11":
                # Tk built without Xft cannot load the font CTk draws rounded corners with.
                ctk.DrawEngine.preferred_drawing_method = "circle_shapes"
        except TclError:
            pass  # Tk 8.6 on Windows has no such command, and no such problem

        # --- Initialize Drag and Drop ---
        try:
            self.TkdndVersion = TkinterDnD._require(self)
            self.drop_target_register(DND_FILES)
            self.dnd_bind('<<Drop>>', self.handle_drop)
            self.dnd_bind('<<DropEnter>>', lambda e: self.show_drop(True) or e.action)
            self.dnd_bind('<<DropLeave>>', lambda e: self.show_drop(False))
        except Exception as e:
            print(f"Warning: Drag and Drop functionality could not be loaded: {e}")

        # One typeface throughout: the system's, which the ttk list and dropdowns use already.
        ctk.ThemeManager.theme["CTkFont"]["family"] = tkfont.nametofont("TkDefaultFont").actual("family")
        self.title("PDF Enhancer")
        self.geometry("1100x740")
        self.minsize(780, 600)
        self.set_icon(self)

        # Application State
        self.files = {}              # tree row id -> InputFile; order is the tree's
        self.page_index = 0          # previewed page, counted across all files
        self.preview_image = None    # last enhanced page (PIL), rescaled when the window resizes
        self.preview_failed = False
        self.preview_wanted = None   # newest preview request
        self.preview_running = False
        self.worker = None           # conversion thread
        self.cancel_event = threading.Event()
        self.is_closing = False
        self.asking = False          # a file dialog is open
        self.dropping = False        # files are being dragged over the window

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build_ui()
        self.bind_shortcuts()
        self.refresh()
        self.show_summary()
        if paths:  # once the main loop runs: workers cannot reach the UI before that
            self.after(0, self.add_files, paths)

    # --- Layout ---
    def build_ui(self):
        self.grid_columnconfigure(0, minsize=352)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build_sidebar(ctk.CTkFrame(self, fg_color=COLORS["panel"], corner_radius=0, width=352))
        self.build_stage(ctk.CTkFrame(self, fg_color=COLORS["stage"], corner_radius=0))
        self.style_ttk()

    def build_sidebar(self, side):
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(1, weight=1)
        margin = 20

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=(margin, margin - 4), pady=(margin - 4, 8))
        ctk.CTkLabel(head, text="Files", text_color=COLORS["text"], font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        self.btn_add = Button(head, text="Add files", icon_name="add", width=110, command=self.browse_file)
        self.btn_add.pack(side="right", padx=4, pady=4)

        self.table = table = ctk.CTkFrame(side, fg_color=COLORS["field"], border_color=COLORS["edge"], border_width=1, corner_radius=10)
        table.grid(row=1, column=0, sticky="nsew", padx=margin)
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("name", "pages"), show="", selectmode="extended", style="App.Treeview", height=3)
        self.tree.column("name", width=180, minwidth=80, anchor="w")
        self.tree.column("pages", width=92, minwidth=60, anchor="e", stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview, style="App.Vertical.TScrollbar")

        def on_scroll(first, last):
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scroll.grid_remove()
            else:
                scroll.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=8)

        self.tree.configure(yscrollcommand=on_scroll)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<FocusIn>", self.on_list_focus)
        self.tree.bind("<FocusOut>", lambda e: self.table.configure(border_color=COLORS["edge"], border_width=1))

        tools = ctk.CTkFrame(side, fg_color="transparent")
        tools.grid(row=2, column=0, sticky="ew", padx=margin - 4, pady=(4, 0))
        self.btn_up = Button(tools, "plain", "up", "Move up (Alt+Up)", text="", width=40, command=lambda: self.move_selected(-1))
        self.btn_down = Button(tools, "plain", "down", "Move down (Alt+Down)", text="", width=40, command=lambda: self.move_selected(1))
        self.btn_remove = Button(tools, "plain", "remove", "Remove from the list (Delete)", text="", width=40, command=self.remove_selected)
        self.btn_up.pack(side="left", padx=4, pady=4)
        self.btn_down.pack(side="left", padx=4, pady=4)
        self.btn_remove.pack(side="right", padx=4, pady=4)

        options = ctk.CTkFrame(side, fg_color="transparent")
        options.grid(row=3, column=0, sticky="ew", padx=margin, pady=(12, 0))
        options.grid_columnconfigure(0, weight=2, uniform="options")
        options.grid_columnconfigure(1, weight=3, uniform="options")
        self.cmb_paper = self.add_option(options, 0, "Page size", PAPER_CHOICES, AUTO)
        self.cmb_quality = self.add_option(options, 1, "Quality", list(QUALITY_DPI), "Standard (200 DPI)")

        self.btn_save = Button(side, "primary", text="Save PDF", height=44, corner_radius=10, command=self.save_or_cancel,
                               font=ctk.CTkFont(size=15, weight="bold"))
        self.btn_save.grid(row=4, column=0, sticky="ew", padx=margin, pady=(20, 8))
        # Always in the layout, so that starting to save moves nothing; invisible until then.
        self.progress = ctk.CTkProgressBar(side, height=6, corner_radius=3, border_width=0)
        self.progress.grid(row=5, column=0, sticky="ew", padx=margin, pady=(0, 8))
        status = ctk.CTkFrame(side, fg_color="transparent")
        status.grid(row=6, column=0, sticky="ew", padx=margin)
        status.grid_columnconfigure(1, weight=1)
        self.lbl_icon = ctk.CTkLabel(status, text="", width=18, height=20)
        self.status_icons = {"error": icon("error", "error"), "done": icon("done", "muted")}
        self.lbl_icon.grid(row=0, column=0, sticky="n", padx=(0, 8))
        self.lbl_status = ctk.CTkLabel(status, text="", height=40, anchor="nw", justify="left", wraplength=280)
        self.lbl_status.grid(row=0, column=1, sticky="ew")
        self.btn_github = Button(side, "plain", text="View on GitHub", width=110, height=28, command=self.open_github,
                                 font=ctk.CTkFont(size=12, underline=True))
        self.btn_github.grid(row=7, column=0, sticky="w", padx=margin - 12, pady=(4, 12))

    def build_stage(self, right):
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.lbl_name = ctk.CTkLabel(right, text="", height=20, text_color=COLORS["muted"])
        self.lbl_name.grid(row=0, column=0, sticky="ew", padx=24, pady=(16, 0))
        right.bind("<Configure>", lambda e: self.lbl_name.configure(
            wraplength=max(100, int(e.width / self.lbl_name._get_widget_scaling()) - 48)))
        # A plain canvas: CTkLabel cannot drop an image once it has one.
        self.stage = tk.Canvas(right, highlightthickness=0, borderwidth=0)
        self.stage.grid(row=1, column=0, sticky="nsew", padx=8)
        self.stage.bind("<Configure>", lambda e: self.draw_preview())
        self.btn_start = Button(self.stage, "primary", "add", text="Add files", height=44, corner_radius=10, width=150,
                                bg_color=COLORS["stage"], command=self.browse_file, font=ctk.CTkFont(size=15, weight="bold"))
        # Its radius is the buttons' radius plus the padding above them.
        self.nav = nav = ctk.CTkFrame(right, fg_color=COLORS["panel"], corner_radius=14)
        nav.grid(row=2, column=0, pady=(0, 16))
        self.btn_prev = Button(nav, "plain", "previous", "Previous page (Alt+Left)", text="", width=40, command=lambda: self.turn_page(-1))
        self.btn_next = Button(nav, "plain", "next", "Next page (Alt+Right)", text="", width=40, command=lambda: self.turn_page(1))
        self.lbl_page = ctk.CTkLabel(nav, text="", width=120, text_color=COLORS["text"])
        self.btn_prev.pack(side="left", padx=(11, 4), pady=6)
        self.lbl_page.pack(side="left", padx=4)
        self.btn_next.pack(side="left", padx=(4, 11), pady=6)

    def add_option(self, master, column, label, values, value):
        gap = (0, 6) if column == 0 else (6, 0)
        ctk.CTkLabel(master, text=label, text_color=COLORS["muted"], anchor="w", height=20).grid(
            row=0, column=column, sticky="ew", padx=gap, pady=(0, 4))
        box = ttk.Combobox(master, values=values, state="readonly", style="App.TCombobox", width=8)
        box.set(value)
        box.grid(row=1, column=column, sticky="ew", padx=gap)
        box.bind("<<ComboboxSelected>>", lambda e: (box.selection_clear(), self.request_preview()))
        return box

    def color(self, name):
        return self._apply_appearance_mode(COLORS[name])

    def style_ttk(self):
        """The list and dropdowns are ttk (native keyboard support) and need the palette by hand."""
        c = self.color
        px = self._get_window_scaling()
        row = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("App.Treeview", background=c("field"), fieldbackground=c("field"), foreground=c("text"),
                        borderwidth=0, relief="flat", rowheight=row + round(16 * px))
        style.layout("App.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.map("App.Treeview", background=[("selected", c("accent"))], foreground=[("selected", c("on_accent"))])
        style.configure("App.Vertical.TScrollbar", background=c("edge"), troughcolor=c("field"), gripcount=0, arrowsize=round(8 * px),
                        bordercolor=c("field"), lightcolor=c("edge"), darkcolor=c("edge"))
        style.map("App.Vertical.TScrollbar", background=[("active", c("muted"))])
        style.layout("App.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])

        radius = round(8 * px)
        images = [rounded_box(3 * radius, radius, c(fill), c(edge), max(1, round(width * px)), c("panel"))
                  for fill, edge, width in (("field", "edge", 1), ("field", "accent", 2), ("control", "control", 1))]
        arrow = Image.new("RGBA", (round(24 * px), round(16 * px)))
        arrow.paste(draw_icon("open", c("text"), round(16 * px)))
        images.append(arrow)
        if not hasattr(self, "ttk_images"):  # elements can be made only once; a theme change repaints their images
            self.ttk_images = [ImageTk.PhotoImage(image, master=self) for image in images]
            rest, focus, disabled, arrow = self.ttk_images
            style.element_create("App.field", "image", rest, ("disabled", disabled), ("focus", focus), border=radius, sticky="nswe")
            style.element_create("App.arrow", "image", arrow)
        else:
            for photo, image in zip(self.ttk_images, images):
                photo.paste(image)
        style.layout("App.TCombobox", [("App.field", {"sticky": "nswe", "children": [
            ("App.arrow", {"side": "right", "sticky": ""}),
            ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [("Combobox.textarea", {"sticky": "nswe"})]})]})])
        style.configure("App.TCombobox", padding=(round(10 * px), round(8 * px), 0, round(8 * px)), foreground=c("text"),
                        selectbackground=c("field"), selectforeground=c("text"))
        style.map("App.TCombobox", foreground=[("disabled", c("muted")), ("readonly", c("text"))])
        for box in (self.cmb_paper, self.cmb_quality):
            popdown = self.tk.call("ttk::combobox::PopdownWindow", box)
            self.tk.call(f"{popdown}.f.l", "configure", "-background", c("field"), "-foreground", c("text"),
                         "-selectbackground", c("accent"), "-selectforeground", c("on_accent"))
        self.tree.tag_configure("error", foreground=c("error"))
        self.stage.configure(background=c("stage"))
        self.draw_preview()

    def _set_appearance_mode(self, mode_string):
        super()._set_appearance_mode(mode_string)
        if hasattr(self, "btn_save"):
            self.style_ttk()

    def bind_shortcuts(self):
        # Letters are bound in both cases: Caps Lock changes the keysym.
        for key, action in {
            "<Control-o>": self.browse_file, "<Control-O>": self.browse_file,
            "<Control-s>": self.save_if_idle, "<Control-S>": self.save_if_idle,
            "<Escape>": self.cancel, "<Alt-Left>": lambda: self.turn_page(-1), "<Alt-Right>": lambda: self.turn_page(1),
        }.items():
            self.bind(key, lambda e, action=action: action())
        self.tree.bind("<Delete>", lambda e: self.remove_selected())
        for key, step in (("<Shift-Up>", -1), ("<Shift-Down>", 1)):
            self.tree.bind(key, lambda e, step=step: self.extend_selection(step) or "break")
        for key, step in (("<Alt-Up>", -1), ("<Alt-Down>", 1)):
            self.tree.bind(key, lambda e, step=step: self.move_selected(step) or "break")
        self.tree.bind("<Control-a>", lambda e: self.tree.selection_set(self.tree.get_children()))

    # --- Small UI helpers ---
    def on_close(self):
        if self.is_busy():
            if not messagebox.askyesno("Stop saving?", "A PDF is still being saved. Stop and quit?", parent=self):
                return
            self.cancel_event.set()
        self.is_closing = True
        self.withdraw()
        self.close_when_idle()

    def close_when_idle(self):
        """Let a cancelled conversion remove its partial file before the process ends."""
        if self.worker and self.worker.is_alive():
            self.after(50, self.close_when_idle)
        else:
            self.destroy()

    def run_on_ui(self, func, *args):
        """Schedule a callback on the Tk thread; a no-op once the app is closing.

        Worker threads must never touch widgets directly. Scheduling can still
        lose a race with teardown, which surfaces as TclError (widget already
        destroyed) or RuntimeError (main loop no longer running) - both mean the
        UI is gone and the update is simply dropped.
        """
        if self.is_closing:
            return
        try:
            self.after(0, lambda: func(*args))
        except (TclError, RuntimeError):
            pass

    def set_icon(self, window):
        """Apply the app icon across Windows, Linux, and macOS. CTk re-applies
        its own icon shortly after a window is created, so ours has to be
        re-asserted once that has happened."""
        def apply():
            try:
                if not window.winfo_exists():
                    return
                if sys.platform == "win32":
                    window.iconbitmap(resource_path("scanner.ico"))
                else:
                    window._icon_photo_ref = ImageTk.PhotoImage(Image.open(resource_path("scanner.png")))
                    window.iconphoto(False, window._icon_photo_ref)
            except Exception:
                pass

        window.after(200, apply)

    def set_status(self, text, error=False, done=False):
        for name, shown in (("error", error), ("done", done)):
            if shown:
                self.lbl_icon.configure(image=self.status_icons[name])
        if error or done:
            self.lbl_icon.grid()
        else:
            self.lbl_icon.grid_remove()
        self.lbl_status.configure(text=text, text_color=COLORS["error" if error else "muted"])

    def is_busy(self):
        return self.worker is not None

    def set_busy(self, busy):
        self.progress.set(0)
        if not busy:
            self.worker = None
        self.refresh()

    def rows(self):
        return [self.files[row] for row in self.tree.get_children()]

    def refresh(self):
        """Put every control in the state the current data calls for."""
        busy = self.is_busy()
        selected = bool(self.tree.selection())
        total = self.total_pages()

        def enable(widget, on, normal="normal"):
            state = normal if on else "disabled"
            if str(widget.cget("state")) != state:
                widget.configure(state=state)

        self.progress.configure(fg_color=COLORS["control" if busy else "panel"], progress_color=COLORS["accent" if busy else "panel"])
        for button in (self.btn_add, self.btn_start):
            enable(button, not busy)
        for button in (self.btn_up, self.btn_down, self.btn_remove):
            enable(button, selected and not busy)
        for box in (self.cmb_paper, self.cmb_quality):
            enable(box, not busy, "readonly")
        turning = self.btn_prev.has_focus() or self.btn_next.has_focus()
        enable(self.btn_prev, self.page_index > 0)
        enable(self.btn_next, self.page_index < total - 1)
        if turning:  # a button that just disabled itself must not take the focus with it
            usable = next((b for b in (self.btn_next, self.btn_prev) if b.cget("state") != "disabled"), self.tree)
            if not any(b.has_focus() and b.cget("state") != "disabled" for b in (self.btn_prev, self.btn_next)):
                usable.focus_set()
        enable(self.btn_save, bool(self.files) and not (busy and self.cancel_event.is_set()))
        self.btn_save.configure(text=("Stopping..." if self.cancel_event.is_set() else "Cancel") if busy else "Save PDF")
        self.lbl_page.configure(text=f"Page {self.page_index + 1} of {total}" if total else "")
        place = self.locate_page()
        self.lbl_name.configure(text=os.path.basename(place[0]) if place else "")
        for widget in (self.nav, self.lbl_name):
            if total:
                widget.grid()
            else:
                widget.grid_remove()

    def show_summary(self):
        files = self.rows()
        broken = [f for f in files if f.error]
        if broken:
            self.set_status(broken[0].error, error=True)
        elif not files:
            self.set_status("Add the pages you want to clean up.")
        elif any(f.pages is None for f in files):
            self.set_status("Reading files...")
        else:
            self.set_status(f"Ready to save {count_text(self.total_pages())}.")

    def open_github(self):
        webbrowser.open("https://github.com/ItsSp00ky/pdf_enhancer")

    # --- File list ---
    def handle_drop(self, event):
        """Handles files dropped into the application window."""
        self.show_drop(False)
        # splitlist handles Tcl's brace-quoting of paths containing spaces
        paths = []
        for item in self.tk.splitlist(event.data):
            if item.startswith("file://"):
                item = unquote(urlparse(item).path)
                if sys.platform == "win32" and len(item) > 2 and item[0] == "/" and item[2] == ":":
                    item = item[1:]
            paths.append(item)
        self.add_files(paths)

    def show_drop(self, dropping):
        self.dropping = dropping
        self.draw_preview()

    def ask(self, dialog, **options):
        """Open a file dialog, one at a time: Tk reuses its window, so a second one (a double-click) jams both."""
        if self.asking:
            return None
        self.asking = True
        self.after(600, self.focus_dialog)
        try:
            return dialog(parent=self, **options)
        finally:
            self.asking = False

    def focus_dialog(self):
        """Give the dialog back the focus that the second click of a double-click took from it."""
        dialog = self.tk.splitlist(self.tk.call("grab", "current")) if self.asking else ()
        if dialog and not str(self.tk.call("focus")):  # only Tk's own dialog, on Linux, holds a grab
            self.tk.call("focus", "-force", dialog[0])

    def browse_file(self):
        if not self.is_busy():
            self.add_files(self.ask(filedialog.askopenfilenames, filetypes=BROWSE_FILETYPES))

    def add_files(self, paths):
        if not paths:
            return
        if self.is_busy():
            self.set_status("Wait for the current PDF to finish, or cancel it, before adding files.", error=True)
            return
        known = {os.path.normcase(f.path) for f in self.files.values()}
        added, skipped, missing = [], [], []
        for path in map(os.path.abspath, paths):
            if not os.path.exists(path):
                missing.append(os.path.basename(path))
            elif not path.lower().endswith(SUPPORTED_EXTENSIONS) or not os.path.isfile(path):
                skipped.append(os.path.basename(path))
            elif os.path.normcase(path) not in known:
                known.add(os.path.normcase(path))
                entry = InputFile(path)
                self.files[self.tree.insert("", "end", values=(entry.name, "..."))] = entry
                added.append(entry)
        self.show_summary()
        if missing:
            names = missing[0] if len(missing) == 1 else f"{len(missing)} items"
            self.set_status(f"{names} can't be found. It may have been moved or deleted." if len(missing) == 1 else
                            f"{names} can't be found. They may have been moved or deleted.", error=True)
        elif skipped:
            names = skipped[0] if len(skipped) == 1 else f"{len(skipped)} items"
            self.set_status(f"Skipped {names}. Add PDF, JPG, PNG, BMP or TIFF files.", error=True)
        elif not added:
            self.set_status("Those files are already in the list.")
        self.refresh()
        if added:
            threading.Thread(target=self.run_count, args=(added, bool(skipped or missing)), daemon=True).start()

    def run_count(self, entries, keep_status):
        for entry in entries:
            try:
                pages, error = count_pages(entry.path), None
            except SourceError as e:
                pages, error = 0, str(e)
            self.run_on_ui(self.counted, entry, pages, error)
        if not keep_status:
            self.run_on_ui(self.summary_if_idle)

    def summary_if_idle(self):
        if not self.is_busy():
            self.show_summary()

    def counted(self, entry, pages, error):
        row = next((r for r, f in self.files.items() if f is entry), None)
        if row is None:
            return  # removed while it was being read
        had_pages = self.total_pages() > 0
        entry.pages, entry.error = pages, error
        self.tree.item(row, values=(entry.name, "Can't open" if error else count_text(pages)), tags=("error",) if error else ())
        self.refresh()
        if not had_pages:
            self.request_preview()

    def remove_selected(self):
        if self.is_busy() or not self.tree.selection():
            return
        children = self.tree.get_children()
        position = children.index(self.tree.selection()[0])
        shown = self.locate_page()
        for row in self.tree.selection():
            del self.files[row]
            self.tree.delete(row)
        left = self.tree.get_children()
        if left:
            row = left[min(position, len(left) - 1)]
            self.tree.focus(row)
            self.tree.selection_set(row)
        self.after_list_change(shown)
        self.show_summary()

    def move_selected(self, step):
        if self.is_busy():
            return
        rows = list(self.tree.selection())
        limit = 0 if step < 0 else len(self.files) - 1
        if not rows or self.tree.index(rows[0 if step < 0 else -1]) == limit:
            return
        shown = self.locate_page()
        for row in rows if step < 0 else reversed(rows):
            self.tree.move(row, "", self.tree.index(row) + step)
        self.after_list_change(shown)

    def on_select(self, _event):
        """Preview the selected file, unless one of its pages is already showing."""
        selection = self.tree.selection()
        if len(selection) == 1:
            first = 0
            for row in self.tree.get_children():
                pages = self.files[row].pages or 0
                if row == selection[0]:
                    if self.files[row].error and not self.is_busy():
                        self.set_status(self.files[row].error, error=True)
                    if pages and not first <= self.page_index < first + pages:
                        self.page_index = first
                        self.request_preview()
                    break
                first += pages
        self.refresh()

    def on_list_focus(self, _event):
        """Show the focus and give the arrow keys a starting row: ttk ignores them without one."""
        self.table.configure(border_color=COLORS["accent"], border_width=2)
        if self.files and not self.tree.selection():
            shown = self.locate_page()
            rows = self.tree.get_children()
            row = next((r for r in rows if shown and self.files[r].path == shown[0]), rows[0])
            self.tree.focus(row)
            self.tree.selection_set(row)

    def extend_selection(self, step):
        """Shift+Up/Down, which ttk.Treeview lacks."""
        rows = self.tree.get_children()
        row = self.tree.focus()
        if row not in rows or not 0 <= rows.index(row) + step < len(rows):
            return
        target = rows[rows.index(row) + step]
        if target in self.tree.selection():
            self.tree.selection_remove(row)
        else:
            self.tree.selection_add(target)
        self.tree.focus(target)
        self.tree.see(target)

    def after_list_change(self, shown):
        """Keep previewing the page that was shown, wherever its file went."""
        self.page_index = max(0, min(self.page_index, self.total_pages() - 1))
        first = 0
        for entry in self.rows():
            if shown and entry.path == shown[0]:
                self.page_index = first + shown[1]
            first += entry.pages or 0
        self.refresh()
        self.request_preview()

    # --- Preview ---
    def total_pages(self):
        return sum(f.pages or 0 for f in self.files.values())

    def locate_page(self):
        """(path, page number in that file) of the previewed page, or None."""
        number = self.page_index
        for entry in self.rows():
            if number < (entry.pages or 0):
                return entry.path, number
            number -= entry.pages or 0
        return None

    def turn_page(self, step):
        target = self.page_index + step
        if 0 <= target < self.total_pages():
            self.page_index = target
            self.refresh()
            self.request_preview()

    def settings(self):
        return QUALITY_DPI[self.cmb_quality.get()], self.cmb_paper.get()

    def request_preview(self):
        """Show the current page. At most one preview renders at a time; the newest request wins."""
        place = self.locate_page()
        wanted = (*place, *self.settings()) if place else None
        if wanted and wanted == self.preview_wanted and (self.preview_running or self.preview_image):
            return
        self.preview_wanted = wanted
        self.preview_image = None
        self.preview_failed = False
        self.draw_preview()
        if wanted and not self.preview_running:
            self.start_preview()

    def start_preview(self):
        self.preview_running = True
        # Snapshot: the worker must not read widgets.
        threading.Thread(target=self.run_preview, args=(self.preview_wanted,), daemon=True).start()

    def run_preview(self, request):
        path, number, dpi, paper = request
        try:
            page, _ = process_single_page(load_page(path, number, dpi), dpi, paper)
        except Exception as e:
            self.run_on_ui(self.preview_done, request, None, e)
        else:
            # Greyscale so that scaling down is smooth.
            self.run_on_ui(self.preview_done, request, page.convert("L"), None)

    def preview_done(self, request, image, error):
        self.preview_running = False
        if request != self.preview_wanted:
            if self.preview_wanted:
                self.start_preview()
            return
        self.preview_image = image
        self.preview_failed = bool(error)
        self.draw_preview()
        if error:
            for row, entry in self.files.items():
                if entry.path == request[0] and isinstance(error, SourceError):  # found out only by decoding it; saving would fail too
                    entry.error = str(error)
                    self.tree.item(row, values=(entry.name, "Can't open"), tags=("error",))
            if not self.is_busy():
                self.set_status(str(error), error=True)

    def draw_preview(self):
        canvas, color = self.stage, self.color
        width, height = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("all")
        self.stage_photo = None
        if width < 20 or height < 20:
            return
        px = self._get_window_scaling()
        family = ctk.ThemeManager.theme["CTkFont"]["family"]
        middle = width // 2, height // 2

        def write(y, text, size, name, weight="normal"):
            canvas.create_text(middle[0], y, text=text, fill=color(name), justify="center", width=width - round(64 * px),
                               font=(family, -round(size * px), weight))

        if not self.files:
            gap = round(16 * px)
            canvas.create_rectangle(gap, gap, width - gap, height - gap, width=max(1, round(2 * px)), dash=(6, 6),
                                    outline=color("accent" if self.dropping else "edge"),
                                    fill=color("control") if self.dropping else "")
            top = middle[1] - round(90 * px)
            self.stage_photo = ImageTk.PhotoImage(draw_icon("drop", color("muted"), round(48 * px)))
            canvas.create_image(middle[0], top, image=self.stage_photo)
            write(top + round(56 * px), "Drop PDFs or photos here", 20, "text", "bold")
            write(top + round(88 * px), "Get back clean, straight, black and white pages.", 14, "muted")
            if not self.dropping:
                canvas.create_window(middle[0], top + round(148 * px), window=self.btn_start)
                write(top + round(194 * px), "or press Ctrl+O", 13, "muted")
            return
        if self.preview_image:
            img, pad = self.preview_image, round(20 * px)
            scale = min((width - 2 * pad) / img.width, (height - 2 * pad) / img.height)
            if scale > 0:
                size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
                page = img.resize(size, Image.Resampling.BOX if scale < 1 else Image.Resampling.NEAREST)
                # Held on the instance so the image is not garbage collected while shown.
                self.stage_photo = ImageTk.PhotoImage(self.with_shadow(page, pad))
                canvas.create_image(*middle, image=self.stage_photo)
        else:
            write(middle[1], "This page can't be previewed" if self.preview_failed else "Working..." if self.preview_wanted else "",
                  16, "muted")
        if self.dropping:
            line = max(2, round(3 * px))
            canvas.create_rectangle(line, line, width - line, height - line, outline=color("accent"), width=line)

    def with_shadow(self, page, pad):
        """The page on the stage color with a soft shadow; in dark mode, where shadows vanish, a thin light edge."""
        size = page.width + 2 * pad, page.height + 2 * pad
        stage = Image.new("RGB", size, self.color("stage"))
        box = (pad, pad, pad + page.width, pad + page.height)
        if ctk.get_appearance_mode() == "Light":
            shadow = Image.new("L", size, 0)
            shadow.paste(56, (box[0], box[1] + pad // 5, box[2], box[3] + pad // 5))
            stage.paste(self.color("text"), mask=shadow.filter(ImageFilter.GaussianBlur(pad / 3)))
        else:
            ImageDraw.Draw(stage).rectangle((box[0] - 1, box[1] - 1, box[2], box[3]), outline=self.color("edge"))
        stage.paste(page, box)
        return stage

    # --- Saving ---
    def save_if_idle(self):
        if not self.is_busy() and self.files:
            self.save_or_cancel()

    def save_or_cancel(self):
        if self.is_busy():
            self.cancel()
            return
        files = self.rows()
        broken = next((f for f in files if f.error), None)
        if broken:
            self.set_status(f"{broken.error} Remove it from the list to save the rest.", error=True)
            return

        base = os.path.splitext(files[0].name)[0]
        save_path = self.ask(
            filedialog.asksaveasfilename,
            defaultextension=".pdf",
            filetypes=PDF_FILETYPES,
            initialdir=os.path.dirname(files[0].path),
            initialfile=f"{base}_scanned.pdf",
            title="Save Scanned PDF As"
        )
        # The dialog runs the event loop, so a second save may have started meanwhile.
        if not save_path or self.is_busy():
            return
        paths = [f.path for f in self.rows()]
        if not paths:
            return
        if is_source(save_path, paths):
            self.set_status("That would overwrite one of your source files. Choose a different name.", error=True)
            return

        self.cancel_event.clear()
        dpi, paper = self.settings()
        self.worker = threading.Thread(target=self.run_pipeline, args=(paths, dpi, paper, save_path), daemon=True)
        self.set_busy(True)
        self.set_status("Starting...")
        self.worker.start()

    def cancel(self):
        if self.is_busy():
            self.cancel_event.set()
            self.refresh()

    def run_pipeline(self, paths, dpi, paper, output_path):
        def progress(done, total):
            self.run_on_ui(self.show_progress, done, total)

        try:
            pages = convert(paths, dpi, paper, output_path, progress, self.cancel_event.is_set)
        except Cancelled:
            # Not at once: the button turns back into Save PDF under a double-click on Cancel.
            self.run_on_ui(self.after, 600, self.conversion_failed, "Cancelled. Nothing was saved.", False)
        except SourceError as e:
            self.run_on_ui(self.conversion_failed, str(e), True)
        except Exception as e:
            reason = getattr(e, "strerror", None) or e
            self.run_on_ui(self.conversion_failed, f"The PDF could not be saved: {reason}", True)
        else:
            self.run_on_ui(self.conversion_success, output_path, pages)

    def show_progress(self, done, total):
        if self.is_busy():
            self.progress.set(done / total)
            self.set_status(f"Cleaning page {done + 1} of {total}...")

    def conversion_failed(self, message, error):
        self.set_busy(False)
        self.set_status(message, error=error)

    def conversion_success(self, path, pages):
        self.set_busy(False)
        self.set_status(f"Saved {count_text(pages)} to {os.path.basename(path)}.", done=True)
        open_with_default_app(path)


def restore_child_environment():
    """PyInstaller points LD_LIBRARY_PATH at its bundle; the PDF viewer and browser must not inherit that."""
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        os.environ.pop("LD_LIBRARY_PATH", None)
        if original:
            os.environ["LD_LIBRARY_PATH"] = original


def main():
    restore_child_environment()
    ctk.set_appearance_mode("System")
    app = ScannerApp(sys.argv[1:])
    app.mainloop()


if __name__ == "__main__":
    main()
