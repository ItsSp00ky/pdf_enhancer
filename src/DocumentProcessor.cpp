#include "DocumentProcessor.h"
#include "PageShape.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QImageReader>
#include <QPageLayout>
#include <QPageSize>
#include <QPainter>
#include <QPdfDocument>
#include <QPdfWriter>
#include <QUuid>

#include <opencv2/imgproc.hpp>

#include <algorithm>
#include <cmath>
#include <filesystem>
#include <system_error>

namespace DocumentProcessor {
namespace {

using page_shape::Size;

constexpr double kDetectHeight = 800;      // page detection runs on a copy of this height
constexpr double kMinPageArea = 0.15;      // a sheet covers at least this much of the frame
constexpr double kMaxRenderPixels = 50e6;  // a PDF may declare a page of any size; render no more

const QStringList kImageSuffixes = {"jpg", "jpeg", "png", "bmp", "tif", "tiff"};
const QString kDamaged = "is damaged or incomplete. Open it in another program and save a new copy.";

std::optional<Size> paperSize(const QString& name) {
    if (name == "A4") return page_shape::kA4;
    if (name == "Letter") return page_shape::kLetter;
    if (name == "Legal") return page_shape::kLegal;
    if (name == "A5") return page_shape::kA5;
    return std::nullopt;
}

SourceError fileError(const QString& path, const QString& reason) {
    return {QFileInfo(path).fileName() + " " + reason};
}

// The PDF engine reports a file it may not read as "not a PDF", so look first.
void checkReadable(const QString& path) {
    const QFileInfo info(path);
    if (!info.exists()) {
        throw fileError(path, "can't be found. It may have been moved or deleted.");
    }
    QFile file(path);
    if (info.isDir() || !file.open(QIODevice::ReadOnly)) {
        throw fileError(path, "can't be opened. You don't have permission to read it.");
    }
}

void openPdf(QPdfDocument& doc, const QString& path) {
    checkReadable(path);
    const auto status = doc.load(path);
    if (status == QPdfDocument::Error::IncorrectPassword) {
        throw fileError(path, "is password-protected. Save a copy without the password and add that.");
    }
    if (status != QPdfDocument::Error::None) {
        throw fileError(path, "is not a readable PDF.");
    }
}

QImage readImage(const QString& path, int frame) {
    checkReadable(path);
    QImageReader reader(path);
    reader.setAutoTransform(true);  // phone photos are stored sideways with an EXIF rotation
    if (frame > 0 && !reader.jumpToImage(frame)) {
        throw fileError(path, kDamaged);
    }
    const QSize size = reader.size();
    if (size.isValid() && 4.0 * size.width() * size.height() > QImageReader::allocationLimit() * 1048576.0) {
        throw fileError(path, "is too large to process.");  // Qt would refuse it as merely unreadable
    }
    QImage image = reader.read();
    if (image.isNull()) {
        if (reader.error() == QImageReader::UnsupportedFormatError) {
            throw fileError(path, "is not a readable image.");
        }
        if (reader.errorString().contains("limit", Qt::CaseInsensitive)) {
            throw fileError(path, "is too large to process.");
        }
        throw fileError(path, kDamaged);
    }
    return image;
}

cv::Mat toBgr(QImage image) {
    if (image.hasAlphaChannel()) {  // transparency becomes white paper
        QImage flat(image.size(), QImage::Format_RGB888);
        flat.fill(Qt::white);
        QPainter painter(&flat);
        painter.drawImage(0, 0, image);
        painter.end();
        image = flat;
    } else {
        image = image.convertToFormat(QImage::Format_RGB888);
    }
    const cv::Mat rgb(image.height(), image.width(), CV_8UC3, const_cast<uchar*>(image.constBits()),
                      static_cast<size_t>(image.bytesPerLine()));
    cv::Mat bgr;
    cv::cvtColor(rgb, bgr, cv::COLOR_RGB2BGR);
    return bgr;
}

cv::Mat largestRegion(const cv::Mat& mask) {
    cv::Mat labels, stats, centroids;
    const int count = cv::connectedComponentsWithStats(mask, labels, stats, centroids, 4);
    if (count < 2) {
        return cv::Mat::zeros(mask.size(), CV_8U);
    }
    int best = 1;
    for (int i = 2; i < count; ++i) {
        if (stats.at<int>(i, cv::CC_STAT_AREA) > stats.at<int>(best, cv::CC_STAT_AREA)) {
            best = i;
        }
    }
    return labels == best;
}

// Everything the region encloses: the writing and tables on a sheet.
cv::Mat withoutHoles(const cv::Mat& region) {
    std::vector<std::vector<cv::Point>> contours;
    cv::findContours(region.clone(), contours, cv::RETR_EXTERNAL, cv::CHAIN_APPROX_SIMPLE);
    cv::Mat solid = cv::Mat::zeros(region.size(), CV_8U);
    cv::drawContours(solid, contours, -1, cv::Scalar(255), cv::FILLED);
    return solid;
}

page_shape::Quad toQuad(const std::vector<cv::Point2f>& points) {
    page_shape::Quad quad{};
    for (size_t i = 0; i < 4; ++i) {
        quad[i] = {points[i].x, points[i].y};
    }
    return page_shape::orderPoints(quad);
}

// The four corners of a region shaped like a sheet.
std::optional<page_shape::Quad> regionQuad(const cv::Mat& region) {
    std::vector<std::vector<cv::Point>> contours;
    cv::findContours(region.clone(), contours, cv::RETR_EXTERNAL, cv::CHAIN_APPROX_SIMPLE);
    if (contours.empty()) {
        return std::nullopt;
    }
    const auto& outline = *std::max_element(contours.begin(), contours.end(), [](const auto& a, const auto& b) {
        return cv::contourArea(a) < cv::contourArea(b);
    });
    std::vector<cv::Point> hull, approx;
    cv::convexHull(outline, hull);
    cv::approxPolyDP(hull, approx, 0.02 * cv::arcLength(hull, true), true);
    const double w = region.cols, h = region.rows;
    if (approx.size() != 4 || cv::contourArea(approx) < kMinPageArea * w * h) {
        return std::nullopt;
    }
    const auto quad = toQuad({approx[0], approx[1], approx[2], approx[3]});
    // A region reaching two or more frame corners is not a sheet lying in view: it is a digital
    // page, a flatbed scan or the bright part of a picture. Cropping would lose content.
    const page_shape::Point frame[] = {{0, 0}, {w - 1, 0}, {w - 1, h - 1}, {0, h - 1}};
    int corners = 0;
    for (size_t i = 0; i < 4; ++i) {
        if (std::max(std::abs(quad[i].x - frame[i].x), std::abs(quad[i].y - frame[i].y)) <= 0.01 * std::max(w, h)) {
            ++corners;
        }
    }
    if (corners >= 2) {
        return std::nullopt;
    }
    return quad;
}

// Adaptive Gaussian threshold and a median filter; strokes keep their width at any DPI.
cv::Mat binarise(const cv::Mat& bgr, double dpi) {
    cv::Mat gray, blurred, gray16, threshold;
    cv::cvtColor(bgr, gray, cv::COLOR_BGR2GRAY);
    cv::GaussianBlur(gray, blurred, cv::Size(), std::max(1.0, dpi / 200.0 * 3.5));
    blurred.convertTo(threshold, CV_16S, 1, -10);
    gray.convertTo(gray16, CV_16S);
    cv::Mat binary = gray16 > threshold;
    cv::medianBlur(binary, binary, dpi < 300 ? 3 : 5);
    return binary;
}

// The page centred on a white sheet of the given size.
cv::Mat onSheet(const cv::Mat& page, const Size& sizePt, double dpi) {
    cv::Mat sheet(std::max(1, static_cast<int>(std::lround(sizePt.second * dpi / 72))),
                  std::max(1, static_cast<int>(std::lround(sizePt.first * dpi / 72))), CV_8U, cv::Scalar(255));
    const int w = std::min(page.cols, sheet.cols), h = std::min(page.rows, sheet.rows);
    page(cv::Rect(0, 0, w, h)).copyTo(sheet(cv::Rect((sheet.cols - w) / 2, (sheet.rows - h) / 2, w, h)));
    return sheet;
}

QSizeF toQt(const Size& size) {
    return {size.first, size.second};
}

std::filesystem::path fsPath(const QString& path) {
    return std::filesystem::path(path.toStdU16String());
}

}  // namespace

QStringList paperChoices() {
    return {kAuto, "A4", "Letter", "Legal", "A5", kOriginal};
}

bool isPdf(const QString& path) {
    return QFileInfo(path).suffix().compare("pdf", Qt::CaseInsensitive) == 0;
}

bool isSupported(const QString& path) {
    return isPdf(path) || kImageSuffixes.contains(QFileInfo(path).suffix().toLower());
}

QString fileFilter() {
    QStringList patterns{"*.pdf", "*.PDF"};
    for (const auto& suffix : kImageSuffixes) {
        patterns << "*." + suffix << "*." + suffix.toUpper();
    }
    return QString("PDFs and photos (%1);;All files (*)").arg(patterns.join(' '));
}

int countPages(const QString& path) {
    int pages = 0;
    if (isPdf(path)) {
        QPdfDocument doc;
        openPdf(doc, path);
        pages = doc.pageCount();
    } else {
        checkReadable(path);
        QImageReader reader(path);
        if (!reader.canRead()) {
            throw fileError(path, "is not a readable image.");
        }
        // Only TIFF frames are pages; phone photos may carry extra pictures that are not.
        pages = reader.format() == "tiff" ? std::max(1, reader.imageCount()) : 1;
    }
    if (pages < 1) {
        throw fileError(path, "has no pages.");
    }
    return pages;
}

Source loadPage(const QString& path, int index, int dpi) {
    if (!isPdf(path)) {
        return {toBgr(readImage(path, index)), {}};
    }
    QPdfDocument doc;
    openPdf(doc, path);
    const QSizeF sizePt = doc.pagePointSize(index);
    const double scale = std::min(dpi / 72.0, std::sqrt(kMaxRenderPixels / std::max(1.0, sizePt.width() * sizePt.height())));
    const QSize pixels(std::max(1, static_cast<int>(sizePt.width() * scale)), std::max(1, static_cast<int>(sizePt.height() * scale)));
    const QImage rendered = doc.render(index, pixels);
    if (rendered.isNull()) {
        throw fileError(path, kDamaged);
    }
    return {toBgr(rendered), sizePt};
}

std::optional<std::array<cv::Point2f, 4>> findPageQuad(const cv::Mat& bgr) {
    const double scale = std::min(1.0, kDetectHeight / bgr.rows);
    cv::Mat small;
    if (scale < 1.0) {
        cv::resize(bgr, small, cv::Size(), scale, scale, cv::INTER_AREA);
    } else {
        small = bgr;
    }

    // Paper: bright and nearly grey.
    cv::Mat hsv, mask;
    cv::cvtColor(small, hsv, cv::COLOR_BGR2HSV);
    cv::inRange(hsv, cv::Scalar(0, 0, 100), cv::Scalar(180, 60, 255), mask);
    const cv::Mat kernel = cv::Mat::ones(5, 5, CV_8U);
    cv::morphologyEx(mask, mask, cv::MORPH_OPEN, kernel);
    cv::morphologyEx(mask, mask, cv::MORPH_CLOSE, kernel);

    // Only the biggest bright region: a cup or a second sheet must not stretch the outline.
    const cv::Mat region = largestRegion(mask);
    // Cut what thin bridges join to it, such as the pattern of a desk mat. Writing is filled in first,
    // so that a table is not cut up; if the cut leaves no sheet, the region as it was may still be one.
    cv::Mat cut;
    cv::morphologyEx(withoutHoles(region), cut, cv::MORPH_OPEN, cv::Mat::ones(15, 15, CV_8U));
    auto quad = regionQuad(largestRegion(cut));
    if (!quad) {
        quad = regionQuad(region);
    }
    if (!quad) {
        return std::nullopt;
    }
    std::array<cv::Point2f, 4> corners;
    for (size_t i = 0; i < 4; ++i) {
        corners[i] = {static_cast<float>((*quad)[i].x / scale), static_cast<float>((*quad)[i].y / scale)};
    }
    return corners;
}

Page processPage(const Source& source, int dpi, const QString& paper) {
    const cv::Mat& img = source.bgr;
    const auto chosen = paperSize(paper);
    const auto found = paper == kOriginal ? std::nullopt : findPageQuad(img);

    if (found) {
        page_shape::Quad rect = toQuad({(*found)[0], (*found)[1], (*found)[2], (*found)[3]});
        const double aspect = page_shape::pageAspect(rect, img.cols, img.rows);
        Size box, sizePt;
        if (chosen) {
            box = sizePt = page_shape::oriented(*chosen, aspect);
            if (std::max(aspect * box.first / box.second, box.second / box.first / aspect) > 1 + page_shape::kForceTolerance) {
                sizePt = page_shape::fitInside(box, aspect);  // another shape of sheet: margins, not stretching
            }
        } else {
            double difference = 0;
            std::tie(sizePt, difference) = page_shape::nearestPaper(aspect);
            double edge = 1e9;  // how close the sheet comes to the edge of the photo
            for (const auto& p : rect) {
                edge = std::min({edge, p.x, p.y, img.cols - p.x, img.rows - p.y});
            }
            const bool cutOff = edge <= 0.004 * std::max(img.cols, img.rows);
            if (cutOff || difference > page_shape::kSnapTolerance) {  // a receipt, a card: keep its own shape
                sizePt = page_shape::fitInside(page_shape::oriented(page_shape::kA4, aspect), aspect);
            }
            box = sizePt;
        }
        // Corners are only known to a detection pixel; step in by 1.5 to leave the paper's edge out.
        const double inset = 1.5 * std::max(1.0, img.rows / kDetectHeight);
        const double step = std::min(0.02, 2 * inset / std::min(page_shape::photographedWidth(rect), page_shape::photographedHeight(rect)));
        page_shape::Point centre{0, 0};
        for (const auto& p : rect) {
            centre = {centre.x + p.x / 4, centre.y + p.y / 4};
        }
        for (auto& p : rect) {
            p = {p.x + (centre.x - p.x) * step, p.y + (centre.y - p.y) * step};
        }
        const double edgeW = page_shape::photographedWidth(rect), edgeH = page_shape::photographedHeight(rect);
        const auto [outW, outH] = page_shape::pixelSize(sizePt, dpi, edgeW, edgeH);
        std::vector<cv::Point2f> from;
        const std::vector<cv::Point2f> to = {{0, 0}, {float(outW), 0}, {float(outW), float(outH)}, {0, float(outH)}};
        for (const auto& p : rect) {
            from.emplace_back(float(p.x), float(p.y));
        }
        // Average down first when the photo has many more pixels than the page: bicubic sampling skips them.
        const int shrink = static_cast<int>(std::min(edgeW / outW, edgeH / outH));
        cv::Mat input = img;
        if (shrink > 1) {
            cv::resize(img, input, cv::Size(img.cols / shrink, img.rows / shrink), 0, 0, cv::INTER_AREA);
            for (auto& p : from) {
                p.x *= float(input.cols) / img.cols;
                p.y *= float(input.rows) / img.rows;
            }
        }
        cv::Mat warped;
        cv::warpPerspective(input, warped, cv::getPerspectiveTransform(from, to), cv::Size(outW, outH), cv::INTER_CUBIC,
                            cv::BORDER_REPLICATE);
        const double pageDpi = outW * 72.0 / sizePt.first;
        const cv::Mat binary = binarise(warped, pageDpi);
        if (chosen) {
            return {onSheet(binary, box, pageDpi), toQt(box)};
        }
        return {binary, toQt(sizePt)};
    }

    // No sheet found: the picture is scaled to fit a page but never stretched.
    const double aspect = static_cast<double>(img.rows) / img.cols;
    Size box, sizePt;
    if (chosen) {
        box = page_shape::oriented(*chosen, aspect);
        sizePt = page_shape::fitInside(box, aspect);
    } else if (source.sizePt.isValid() && !source.sizePt.isEmpty()) {
        box = sizePt = {source.sizePt.width(), source.sizePt.height()};
    } else {
        double difference = 0;
        std::tie(box, difference) = page_shape::nearestPaper(aspect);
        if (difference > 0.01) {
            box = page_shape::oriented(page_shape::kA4, aspect);
        }
        box = sizePt = page_shape::fitInside(box, aspect);
    }
    const auto [outW, outH] = page_shape::pixelSize(sizePt, dpi, img.cols, img.rows);
    cv::Mat scaled = img;
    if (outW != img.cols || outH != img.rows) {
        cv::resize(img, scaled, cv::Size(outW, outH), 0, 0, cv::INTER_AREA);
    }
    const double pageDpi = outW * 72.0 / sizePt.first;
    cv::Mat binary = binarise(scaled, pageDpi);
    if (chosen) {
        binary = onSheet(binary, box, pageDpi);
    }
    return {binary, toQt(box)};
}

bool isSource(const QString& output, const QStringList& inputs) {
    for (const auto& input : inputs) {
        std::error_code error;
        if (std::filesystem::equivalent(fsPath(output), fsPath(input), error)) {
            return true;  // the same file, also through a symbolic or hard link
        }
    }
    return false;
}

ConvertResult convert(const QStringList& paths, int dpi, const QString& paper, const QString& output,
                      const std::function<void(int, int)>& progress, const std::function<bool()>& cancelled) {
    ConvertResult result;
    QString partial;
    try {
        if (isSource(output, paths)) {
            throw SourceError{"That would overwrite one of your source files. Choose a different name."};
        }
        std::vector<std::pair<QString, int>> jobs;
        for (const auto& path : paths) {
            const int pages = countPages(path);
            for (int i = 0; i < pages; ++i) {
                jobs.emplace_back(path, i);
            }
        }
        if (jobs.empty()) {
            throw SourceError{"There are no pages to save."};
        }
        if (QFileInfo(output).isDir()) {
            throw SourceError{"The PDF could not be saved: that name belongs to a folder."};
        }

        partial = QFileInfo(output).absoluteDir().filePath(
            ".pdf-enhancer-" + QUuid::createUuid().toString(QUuid::Id128).left(12) + ".part");
        // An unwritable folder is reported now, not after every page has been processed.
        QFile probe(partial);
        if (!probe.open(QIODevice::WriteOnly | QIODevice::NewOnly)) {
            partial.clear();
            throw SourceError{"The PDF could not be saved: " + probe.errorString()};
        }
        probe.close();

        {
            QPdfWriter writer(partial);
            writer.setCreator("PDF Enhancer");
            QPainter painter;
            for (size_t i = 0; i < jobs.size(); ++i) {
                if (cancelled && cancelled()) {
                    throw ConvertResult{0, true, {}};
                }
                if (progress) {
                    progress(static_cast<int>(i), static_cast<int>(jobs.size()));
                }
                const Page page = processPage(loadPage(jobs[i].first, jobs[i].second, dpi), dpi, paper);
                writer.setResolution(std::max(1, static_cast<int>(std::lround(page.binary.cols * 72.0 / page.sizePt.width()))));
                // Qt's PDF writer stores whole points: A4 is 595 x 842 pt, as most PDF tools write it.
                writer.setPageLayout(QPageLayout(QPageSize(page.sizePt, QPageSize::Point), QPageLayout::Portrait, QMarginsF()));
                if (i == 0) {
                    if (!painter.begin(&writer)) {
                        throw SourceError{"The PDF could not be saved: the file could not be written."};
                    }
                } else {
                    writer.newPage();
                }
                QImage mono(page.binary.cols, page.binary.rows, QImage::Format_Mono);
                mono.setColor(0, qRgb(0, 0, 0));
                mono.setColor(1, qRgb(255, 255, 255));
                for (int y = 0; y < page.binary.rows; ++y) {
                    const uchar* in = page.binary.ptr<uchar>(y);
                    uchar* out = mono.scanLine(y);
                    std::fill(out, out + mono.bytesPerLine(), uchar(0));
                    for (int x = 0; x < page.binary.cols; ++x) {
                        if (in[x]) {
                            out[x >> 3] |= static_cast<uchar>(0x80 >> (x & 7));
                        }
                    }
                }
                painter.drawImage(painter.viewport(), mono);
            }
            if (cancelled && cancelled()) {
                throw ConvertResult{0, true, {}};
            }
            painter.end();
        }
        std::error_code error;
        std::filesystem::rename(fsPath(partial), fsPath(output), error);
        if (error) {
            throw SourceError{"The PDF could not be saved: " + QString::fromStdString(error.message())};
        }
        partial.clear();
        result.pages = static_cast<int>(jobs.size());
    } catch (const ConvertResult& stopped) {
        result = stopped;
    } catch (const SourceError& e) {
        result.error = e.message;
    } catch (const cv::Exception&) {
        result.error = "A page could not be processed: it may be too large. Try a lower quality.";
    } catch (const std::bad_alloc&) {
        result.error = "There is not enough memory for these pages. Try a lower quality.";
    }
    if (!partial.isEmpty()) {
        QFile::remove(partial);
    }
    return result;
}

}  // namespace DocumentProcessor
