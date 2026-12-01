// The pipeline on synthetic photos. Built and run by ctest (needs no display).
// PDFE_SAMPLE=/path/to/photos.pdf also checks that every page of a real PDF of A4 photos comes out A4.
#include "../src/DocumentProcessor.h"
#include "../src/PageShape.h"

#include <QDir>
#include <QFile>
#include <QGuiApplication>
#include <QImage>
#include <QPdfDocument>
#include <QTemporaryDir>

#include <opencv2/imgproc.hpp>

#include <cmath>
#include <cstdio>

namespace dp = DocumentProcessor;

static int failures = 0;

static void check(const char* what, bool ok, double value = 0) {
    if (!ok) {
        std::printf("FAIL %s (%.4f)\n", what, value);
        ++failures;
    }
}

// A ruled sheet (a line every 10% of its height) on a dark desk, seen by a pinhole camera.
static cv::Mat photo(double wMm, double hMm, double tilt = 0, double pan = 0, double roll = 0, cv::Size size = {1500, 2000}) {
    cv::Mat sheet(int(hMm * 8), int(wMm * 8), CV_8UC3, cv::Scalar(245, 245, 245));
    for (int i = 1; i < 10; ++i) {
        const int y = sheet.rows * i / 10;
        cv::rectangle(sheet, {sheet.cols / 10, y - 5}, {sheet.cols * 9 / 10, y + 5}, cv::Scalar(20, 20, 20), cv::FILLED);
    }
    const double d = std::acos(-1.0) / 180, t = tilt * d, p = pan * d, r = roll * d;
    const cv::Matx33d rz(std::cos(r), -std::sin(r), 0, std::sin(r), std::cos(r), 0, 0, 0, 1);
    const cv::Matx33d rx(1, 0, 0, 0, std::cos(t), -std::sin(t), 0, std::sin(t), std::cos(t));
    const cv::Matx33d ry(std::cos(p), 0, std::sin(p), 0, 1, 0, -std::sin(p), 0, std::cos(p));
    const cv::Matx33d rot = ry * rx * rz;
    const double f = 0.6 * std::hypot(size.width, size.height);
    const cv::Matx33d camera(f, 0, size.width / 2.0, 0, f, size.height / 2.0, 0, 0, 1);
    const cv::Matx33d plane(rot(0, 0), rot(0, 1), 0, rot(1, 0), rot(1, 1), 0, rot(2, 0), rot(2, 1), 420);
    const cv::Matx33d toMm(wMm / sheet.cols, 0, -wMm / 2, 0, hMm / sheet.rows, -hMm / 2, 0, 0, 1);
    cv::Mat out;
    cv::warpPerspective(sheet, out, cv::Mat(camera * plane * toMm), size, cv::INTER_CUBIC, cv::BORDER_CONSTANT,
                        cv::Scalar(35, 45, 60));
    return out;
}

// Heights of the ruled lines as fractions of the page.
static std::vector<double> ruledLines(const cv::Mat& page) {
    std::vector<double> lines;
    int start = -1;
    for (int y = 0; y <= page.rows; ++y) {
        const bool dark = y < page.rows &&
            cv::countNonZero(page.row(y).colRange(page.cols * 3 / 10, page.cols * 7 / 10) < 128) > page.cols * 0.4 * 0.4;
        if (dark && start < 0) start = y;
        if (!dark && start >= 0) {
            const double f = (start + y - 1) / 2.0 / page.rows;
            if (f > 0.05 && f < 0.95) lines.push_back(f);
            start = -1;
        }
    }
    return lines;
}

// Height/width of the ink, in page units.
static double inkShape(const dp::Page& page) {
    const cv::Rect box = cv::boundingRect(page.binary < 128);
    return box.height / static_cast<double>(page.binary.rows) * page.sizePt.height() /
           (box.width / static_cast<double>(page.binary.cols) * page.sizePt.width());
}

static bool near(double a, double b, double tolerance) {
    return std::abs(a - b) <= tolerance;
}

static void savePng(const cv::Mat& bgr, const QString& path) {
    cv::Mat rgb;
    cv::cvtColor(bgr, rgb, cv::COLOR_BGR2RGB);
    QImage(rgb.data, rgb.cols, rgb.rows, int(rgb.step), QImage::Format_RGB888).save(path);
}

int main(int argc, char** argv) {
    qputenv("QT_QPA_PLATFORM", "offscreen");
    QGuiApplication app(argc, argv);
    const QSizeF a4(210 * page_shape::kMm, 297 * page_shape::kMm), letter(215.9 * page_shape::kMm, 279.4 * page_shape::kMm);

    // Issue #16: a tilted camera foreshortens the sheet; the page must keep its shape, and its contents even spacing.
    for (const double tilt : {0.0, 10.0, 20.0, 30.0}) {
        const auto page = dp::processPage({photo(210, 297, tilt, 5, 3), {}}, 200, dp::kAuto);
        check("tilted A4 is A4", page.sizePt == a4, tilt);
        const auto lines = ruledLines(page.binary);
        check("nine ruled lines", lines.size() == 9, double(lines.size()));
        for (size_t i = 0; i < lines.size(); ++i) {
            check("evenly spaced", near(lines[i], (i + 1) / 10.0, 0.012), lines[i]);
        }
    }
    check("tilted Letter is Letter", dp::processPage({photo(215.9, 279.4, 20, 0, -4), {}}, 200, dp::kAuto).sizePt == letter);
    const auto receipt = dp::processPage({photo(140, 297, 10, 0, 2), {}}, 200, dp::kAuto);
    check("receipt keeps its shape", near(receipt.sizePt.height() / receipt.sizePt.width(), 297.0 / 140, 0.08));
    const auto landscape = dp::processPage({photo(297, 210, 15, 0, 3, {2000, 1500}), {}}, 200, dp::kAuto);
    check("landscape A4", near(landscape.sizePt.width(), a4.height(), 1e-6), landscape.sizePt.width());

    // A chosen size: a sheet of nearly that shape fills it, another shape gets margins.
    const double ownShape = inkShape(dp::processPage({photo(210, 297, 10), {}}, 200, dp::kAuto));
    const auto forced = dp::processPage({photo(210, 297, 10), {}}, 200, "Letter");
    check("forced size is used", forced.sizePt == letter);
    check("other shape is not stretched", near(inkShape(forced) / ownShape, 1, 0.03), inkShape(forced) / ownShape);
    const auto close = dp::processPage({photo(205, 297, 10), {}}, 200, "A4");
    check("close shape fills the page", near(inkShape(close) / ownShape, 1, 0.03), inkShape(close) / ownShape);

    // No sheet in view: fitted, never stretched; a PDF page keeps its size.
    cv::Mat ring(1000, 1000, CV_8UC3, cv::Scalar(40, 40, 40));
    cv::circle(ring, {500, 500}, 400, cv::Scalar(255, 255, 255), 40);
    const auto padded = dp::processPage({ring, {}}, 200, "A4");
    check("undetected page padded to A4", padded.sizePt == a4);
    check("undetected page not stretched", near(inkShape(padded), 1, 0.03), inkShape(padded));
    check("PDF page keeps its size",
          dp::processPage({cv::Mat(1000, 400, CV_8UC3, cv::Scalar(128, 128, 128)), {200, 500}}, 200, dp::kAuto).sizePt == QSizeF(200, 500));

    // Bright things beside the sheet must not move its corners.
    const cv::Mat base = photo(210, 297, 10);
    const auto expected = *dp::findPageQuad(base);
    const auto same = [&](const cv::Mat& img, const char* what) {
        const auto found = dp::findPageQuad(img);
        double worst = found ? 0 : 1e9;
        for (size_t i = 0; found && i < 4; ++i) {
            worst = std::max(worst, cv::norm((*found)[i] - expected[i]));
        }
        check(what, worst <= 10, worst);
    };
    cv::Mat cup = base.clone();
    cv::rectangle(cup, {5, 5}, {90, 90}, cv::Scalar(255, 255, 255), cv::FILLED);
    same(cup, "bright clutter");
    cv::Mat mat = base.clone();
    const cv::Point corner(int(expected[0].x), int(expected[0].y));
    cv::rectangle(mat, {5, corner.y + 40}, {corner.x - 60, corner.y + 400}, cv::Scalar(255, 255, 255), cv::FILLED);
    cv::rectangle(mat, {corner.x - 70, corner.y + 200}, {corner.x + 60, corner.y + 222}, cv::Scalar(255, 255, 255), cv::FILLED);
    same(mat, "desk mat joined to the sheet");
    cv::Mat table = base.clone();
    for (int y = corner.y + 60; y < int(expected[2].y) - 60; y += 40) {
        cv::line(table, {corner.x + 60, y}, {int(expected[2].x) - 60, y}, cv::Scalar(0, 0, 0), 12);
    }
    for (int x = corner.x + 60; x < int(expected[2].x) - 60; x += 40) {
        cv::line(table, {x, corner.y + 60}, {x, int(expected[2].y) - 60}, cv::Scalar(0, 0, 0), 12);
    }
    same(table, "table on the sheet");
    cv::Mat half(1000, 800, CV_8UC3, cv::Scalar(30, 30, 30));
    half(cv::Rect(0, 0, 800, 500)).setTo(cv::Scalar(250, 250, 250));
    check("bright half of a picture is no sheet", !dp::findPageQuad(half));

    // Saving.
    QTemporaryDir dir;
    const QString a = dir.filePath("a.png"), b = dir.filePath("b.png"), out = dir.filePath("out.pdf");
    savePng(photo(210, 297, 15), a);
    savePng(photo(215.9, 279.4, 10), b);
    auto saved = dp::convert({a, b}, 150, dp::kAuto, out);
    QPdfDocument doc;
    check("saved", saved.error.isEmpty() && saved.pages == 2 && doc.load(out) == QPdfDocument::Error::None);
    check("two pages", doc.pageCount() == 2);
    check("page sizes", near(doc.pagePointSize(0).width(), a4.width(), 0.5) && near(doc.pagePointSize(1).height(), letter.height(), 0.5),
          doc.pagePointSize(0).width());
    doc.close();
    QFile old(out);
    old.open(QIODevice::ReadOnly);
    const QByteArray before = old.readAll();
    old.close();
    QFile(dir.filePath("broken.pdf")).open(QIODevice::WriteOnly);
    const auto broken = dp::convert({a, dir.filePath("broken.pdf")}, 150, dp::kAuto, out);
    check("unreadable file named", broken.error.startsWith("broken.pdf "));
    const auto stopped = dp::convert({a, b}, 150, dp::kAuto, out, {}, [] { return true; });
    check("cancel reported", stopped.cancelled);
    old.open(QIODevice::ReadOnly);
    check("old output kept after a failure and a cancel", old.readAll() == before);
    old.close();
    check("source never overwritten", dp::convert({a}, 150, dp::kAuto, a).error.contains("overwrite"));
#ifndef Q_OS_WIN  // on Windows QFile::link makes a .lnk shortcut, which is a file of its own
    QFile::link(a, dir.filePath("link.png"));
    check("not through a link either", dp::convert({a}, 150, dp::kAuto, dir.filePath("link.png")).error.contains("overwrite"));
#endif
    check("no partial files left", QDir(dir.path()).entryList({"*.part"}, QDir::Files | QDir::Hidden).isEmpty());
    check("missing file named", dp::convert({dir.filePath("gone.pdf")}, 150, dp::kAuto, out).error == "gone.pdf can't be found. It may have been moved or deleted.");

    if (const QString sample = qEnvironmentVariable("PDFE_SAMPLE"); !sample.isEmpty()) {
        for (int i = 0; i < dp::countPages(sample); ++i) {
            const auto page = dp::processPage(dp::loadPage(sample, i, 200), 200, dp::kAuto);
            std::printf("sample page %d: %.1f x %.1f mm\n", i + 1, page.sizePt.width() / page_shape::kMm, page.sizePt.height() / page_shape::kMm);
            // A sheet touching the edge of the photo may be cut off, so it keeps its own shape instead of snapping.
            check("sample page has A4's shape", near(page.sizePt.height() / page.sizePt.width(), a4.height() / a4.width(), 0.015));
        }
    }

    std::puts(failures ? "FAILED" : "ok");
    return failures != 0;
}
