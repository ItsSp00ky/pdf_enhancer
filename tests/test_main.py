import math
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main as app  # noqa: E402

A4, LETTER = (210, 297), (215.9, 279.4)


def photo(page_mm, tilt=0, pan=0, roll=0, size=(1500, 2000), distance=420):
    """A ruled sheet (a line every 10% of its height) on a dark desk, seen by a pinhole camera."""
    sheet = Image.new("RGB", (int(page_mm[0] * 8), int(page_mm[1] * 8)), (245, 245, 245))
    draw = ImageDraw.Draw(sheet)
    for i in range(1, 10):
        y = sheet.height * i // 10
        draw.rectangle((sheet.width // 10, y - 5, sheet.width * 9 // 10, y + 5), fill=(20, 20, 20))
    t, p, r = map(math.radians, (tilt, pan, roll))
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    ry = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
    rot = ry @ rx @ rz
    f = 0.6 * math.hypot(*size)
    camera = np.array([[f, 0, size[0] / 2], [0, f, size[1] / 2], [0, 0, 1]])
    to_mm = np.array([[page_mm[0] / sheet.width, 0, -page_mm[0] / 2], [0, page_mm[1] / sheet.height, -page_mm[1] / 2], [0, 0, 1]])
    h = np.linalg.inv(camera @ np.column_stack([rot[:, 0], rot[:, 1], [0, 0, distance]]) @ to_mm)
    return sheet.transform(size, Image.Transform.PERSPECTIVE, (h / h[2, 2]).ravel()[:8].tolist(),
                           Image.Resampling.BICUBIC, fillcolor=(60, 45, 35))


def ruled_lines(page):
    """Heights of the ruled lines as fractions of the page."""
    a = np.asarray(page.convert("L")) < 128
    rows = np.where(a[:, int(a.shape[1] * .3):int(a.shape[1] * .7)].mean(axis=1) > .4)[0]
    groups = np.split(rows, np.where(np.diff(rows) > a.shape[0] * .03)[0] + 1)
    return [f for f in (g.mean() / a.shape[0] for g in groups) if .05 < f < .95]


class PageShape(unittest.TestCase):
    """Issue #16: A4 pages came out squashed."""

    def test_tilted_sheets_keep_their_shape(self):
        for mm in (A4, LETTER):
            for tilt, pan in ((0, 0), (10, 0), (20, 0), (30, 0), (0, 20), (20, 10)):
                with self.subTest(mm=mm, tilt=tilt, pan=pan):
                    page, size = app.process_single_page(app.Source(photo(mm, tilt, pan, roll=3)))
                    self.assertAlmostEqual(size[0], mm[0] * 72 / 25.4, places=3)
                    self.assertAlmostEqual(size[1], mm[1] * 72 / 25.4, places=3)
                    self.assertAlmostEqual(page.height / page.width, mm[1] / mm[0], delta=.005)

    def test_contents_are_evenly_spaced_after_unwarping(self):
        lines = ruled_lines(app.process_single_page(app.Source(photo(A4, tilt=25)))[0])
        self.assertEqual(len(lines), 9)
        for i, position in enumerate(lines, 1):
            self.assertAlmostEqual(position, i / 10, delta=.01)

    def test_receipt_is_not_snapped_to_paper(self):
        _, size = app.process_single_page(app.Source(photo((140, 297), tilt=10)))
        self.assertAlmostEqual(size[1] / size[0], 297 / 140, delta=.08)

    def test_landscape_sheet(self):
        _, size = app.process_single_page(app.Source(photo((297, 210), tilt=15, size=(2000, 1500))))
        self.assertAlmostEqual(size[0], 297 * 72 / 25.4, places=3)

    def test_forced_paper_pads_an_undetected_page_without_stretching(self):
        img = Image.new("RGB", (1000, 1000), (40, 40, 40))
        ImageDraw.Draw(img).ellipse((100, 100, 900, 900), outline="white", width=40)
        page, size = app.process_single_page(app.Source(img), paper="A4")
        self.assertEqual(size, app.PAPER_SIZES["A4"])
        black = np.argwhere(np.asarray(page.convert("L")) < 128)
        height, width = np.ptp(black, axis=0)
        self.assertAlmostEqual(height / width, 1, delta=.03)

    def test_forced_paper_fills_the_page_only_with_a_sheet_of_about_that_shape(self):
        def inked(sheet, paper):
            page, size = app.process_single_page(app.Source(photo(sheet, tilt=10)), paper=paper)
            self.assertEqual(size, app.PAPER_SIZES[paper])
            black = np.argwhere(np.asarray(page.convert("L")) < 128)
            height, width = np.ptp(black, axis=0) / np.array([page.height, page.width]) * size[::-1]
            return height / width

        def shape(sheet):  # the ink's own proportions, where nothing is forced
            page, size = app.process_single_page(app.Source(photo(sheet, tilt=10)))
            black = np.argwhere(np.asarray(page.convert("L")) < 128)
            height, width = np.ptp(black, axis=0) / np.array([page.height, page.width]) * size[::-1]
            return height / width

        for sheet, paper in ((A4, "Letter"), ((140, 297), "A4"), ((216, 279), "A4")):
            self.assertAlmostEqual(inked(sheet, paper) / shape(sheet), 1, delta=.03, msg=f"{sheet} on {paper}")
        # A guess that is a little off is what choosing the size is for: the sheet fills the page exactly.
        self.assertAlmostEqual(inked((205, 297), "A4") / inked(A4, "A4"), 1, delta=.02)

    def test_undetected_pdf_page_keeps_its_size(self):
        _, size = app.process_single_page(app.Source(Image.new("RGB", (400, 1000), "grey"), size_pt=(200, 500)))
        self.assertEqual(size, (200, 500))

    def test_bright_clutter_does_not_move_the_corners(self):
        img = photo(A4, tilt=10)
        expected = app.order_points(app.find_page_quad(img))
        ImageDraw.Draw(img).rectangle((5, 5, 90, 90), fill="white")
        np.testing.assert_allclose(app.order_points(app.find_page_quad(img)), expected, atol=3)

    def test_pattern_touching_the_sheet_does_not_move_the_corners(self):
        img = photo(A4, tilt=10)
        expected = app.order_points(app.find_page_quad(img))
        draw = ImageDraw.Draw(img)
        x, y = expected[0]
        draw.rectangle((5, y + 40, x - 60, y + 400), fill="white")  # a bright patch of the desk mat...
        draw.rectangle((x - 70, y + 200, x + 60, y + 222), fill="white")  # ...joined to the sheet
        np.testing.assert_allclose(app.order_points(app.find_page_quad(img)), expected, atol=8)

    def test_table_is_not_taken_for_gaps_between_sheets(self):
        img = photo(A4, tilt=10)
        expected = app.order_points(app.find_page_quad(img))
        draw = ImageDraw.Draw(img)
        (left, top), (right, bottom) = expected[0] + 60, expected[2] - 60
        for y in np.arange(top, bottom, 40):
            draw.line((left, y, right, y), fill="black", width=12)
        for x in np.arange(left, right, 40):
            draw.line((x, top, x, bottom), fill="black", width=12)
        np.testing.assert_allclose(app.order_points(app.find_page_quad(img)), expected, atol=8)

    def test_order_points_at_45_degrees(self):
        c = math.cos(math.radians(45))
        sheet = np.array([[-100, -141], [100, -141], [100, 141], [-100, 141]]) @ np.array([[c, c], [-c, c]])
        self.assertEqual(len(np.unique(app.order_points(sheet.round()), axis=0)), 4)

    def test_half_dark_picture_is_not_mistaken_for_a_sheet(self):
        gradient = np.linspace(0, 255, 600 * 800).reshape(800, 600).astype(np.uint8)
        self.assertIsNone(app.find_page_quad(Image.fromarray(gradient).convert("RGB")))

    def test_sheet_cut_off_by_the_frame_is_not_snapped(self):
        # 1.33 is within snapping distance of Letter, but the rest of this sheet is out of shot.
        img = Image.new("RGB", (1000, 1300), (40, 40, 40))
        ImageDraw.Draw(img).rectangle((100, 236, 899, 1299), fill="white")
        _, size = app.process_single_page(app.Source(img))
        self.assertAlmostEqual(size[1] / size[0], 1064 / 800, delta=.01)

    def test_exif_focal_length_is_used(self):
        with tempfile.TemporaryDirectory() as d:
            exif = Image.Exif()
            exif.get_ifd(0x8769)[0xA405] = 52
            path = os.path.join(d, "a.jpg")
            Image.new("RGB", (300, 400)).save(path, exif=exif)
            self.assertAlmostEqual(app.load_image(path).focal_px, 52 / 43.27 * 500, delta=1)


class Files(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "Windows matches extensions without case")
    def test_browse_dialog_shows_upper_case_extensions(self):
        self.assertIn("*.JPG", app.BROWSE_FILETYPES[0][1].split())
        self.assertIn("*.PDF", app.BROWSE_FILETYPES[1][1].split())

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def make_pdf(self, name, *sizes):
        doc = pdfium.PdfDocument.new()
        for size in sizes:
            doc.new_page(*size)
        doc.save(self.path(name))
        doc.close()
        return self.path(name)

    def test_mixed_selection_in_order(self):
        pdf = self.make_pdf("a.pdf", (300, 400), (500, 200))
        img = self.path("b.png")
        photo(A4).save(img)
        out, seen = self.path("out.pdf"), []
        self.assertEqual(app.convert([pdf, img], 100, app.AUTO, out, lambda d, t: seen.append((d, t))), 3)
        self.assertEqual(seen, [(0, 3), (1, 3), (2, 3)])
        with pdfium.PdfDocument(out) as doc:
            self.assertEqual([tuple(round(s) for s in page.get_size()) for page in doc], [(300, 400), (500, 200), (595, 842)])
        with open(out, "rb") as f:
            self.assertIn(b"CCITTFax", f.read())

    def test_every_tiff_frame_is_a_page(self):
        path = self.path("m.tif")
        frames = [Image.new("RGB", (60, 80), c) for c in ("red", "green", "blue")]
        frames[0].save(path, save_all=True, append_images=frames[1:])
        self.assertEqual(app.count_pages(path), 3)
        self.assertEqual(app.load_page(path, 2, 200).image.getpixel((5, 5)), (0, 0, 255))

    def test_16_bit_greyscale_is_scaled_not_clipped(self):
        path = self.path("g.png")
        Image.fromarray(np.linspace(0, 65535, 10000).reshape(100, 100).astype(np.uint16)).save(path)
        self.assertAlmostEqual(np.asarray(app.load_image(path).image).mean(), 127, delta=2)

    def test_transparency_becomes_white(self):
        path = self.path("t.png")
        Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(path)
        self.assertEqual(app.load_image(path).image.getpixel((1, 1)), (255, 255, 255))

    def test_huge_pdf_page_is_rendered_within_the_limit(self):
        path = self.make_pdf("huge.pdf", (14400, 14400))
        with mock.patch.object(app, "MAX_RENDER_PIXELS", 1e6):
            img = app.load_page(path, 0, 400).image
        self.assertLess(img.width * img.height, 1.01e6)

    def test_unreadable_files_are_named(self):
        for name, data in (("bad.pdf", b"not a pdf"), ("bad.jpg", b"nope"), ("cut.png", b"\x89PNG\r\n\x1a\n")):
            with open(self.path(name), "wb") as f:
                f.write(data)
            with self.assertRaisesRegex(app.SourceError, name):
                app.count_pages(self.path(name))
        with self.assertRaisesRegex(app.SourceError, "gone.pdf can't be found"):
            app.count_pages(self.path("gone.pdf"))

    def test_decompression_bomb_is_refused(self):
        path = self.path("bomb.png")
        Image.new("1", (3000, 3000)).save(path)
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000), self.assertRaisesRegex(app.SourceError, "too large"):
            app.load_page(path, 0, 200)

    def test_source_is_never_overwritten_even_through_a_link(self):
        src = self.make_pdf("s.pdf", (100, 100))
        os.symlink(src, self.path("sym.pdf"))
        os.link(src, self.path("hard.pdf"))
        with open(src, "rb") as f:
            before = f.read()
        for target in (src, self.path("sym.pdf"), self.path("hard.pdf")):
            with self.assertRaisesRegex(app.SourceError, "overwrite"):
                app.convert([src], 100, app.AUTO, target)
        with open(src, "rb") as f:
            self.assertEqual(f.read(), before)

    def check_old_output_survives(self, error, paths, **kwargs):
        out = self.path("out.pdf")
        with open(out, "wb") as f:
            f.write(b"old")
        with self.assertRaises(error):
            app.convert(paths, 100, app.AUTO, out, **kwargs)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"old")
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".part")])

    def test_cancel_keeps_the_old_output(self):
        self.check_old_output_survives(app.Cancelled, [self.make_pdf("a.pdf", (90, 90))], cancelled=lambda: True)

    def test_bad_file_keeps_the_old_output(self):
        with open(self.path("bad.pdf"), "wb") as f:
            f.write(b"x")
        self.check_old_output_survives(app.SourceError, [self.make_pdf("a.pdf", (90, 90)), self.path("bad.pdf")])

    def test_failed_write_keeps_the_old_output(self):
        with mock.patch.object(app.os, "replace", side_effect=OSError("disk full")):
            self.check_old_output_survives(OSError, [self.make_pdf("a.pdf", (90, 90))])

    @unittest.skipIf(sys.platform == "win32" or getattr(os, "geteuid", lambda: 1)() == 0, "needs Unix permissions")
    def test_permission_problem_is_reported_as_one(self):
        path = self.make_pdf("secret.pdf", (90, 90))
        os.chmod(path, 0)
        with self.assertRaisesRegex(app.SourceError, "permission"):
            app.count_pages(path)

    def test_unusable_destination_fails_before_any_work(self):
        pdf = self.make_pdf("a.pdf", (90, 90))
        for target in (self.path("missing/out.pdf"), self.dir):
            with mock.patch.object(app, "load_page", side_effect=AssertionError("work was done")), self.assertRaises(OSError):
                app.convert([pdf], 100, app.AUTO, target)

    def test_resource_path_does_not_depend_on_cwd(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        self.assertTrue(os.path.exists(app.resource_path("scanner.png")))


if __name__ == "__main__":
    unittest.main()
