#pragma once

#include <QSizeF>
#include <QString>
#include <QStringList>

#include <opencv2/core.hpp>

#include <array>
#include <functional>
#include <optional>

// The whole pipeline, without any user interface. Every function may run on a worker thread.
namespace DocumentProcessor {

inline const QString kAuto = QStringLiteral("Auto");
inline const QString kOriginal = QStringLiteral("Original (no crop)");
QStringList paperChoices();    // Auto, A4, Letter, Legal, A5, Original (no crop)

// One page to clean up: the picture, and the page size in points when it came from a PDF.
struct Source {
    cv::Mat bgr;
    QSizeF sizePt;
};

// A finished page: 0/255 pixels and its size in points.
struct Page {
    cv::Mat binary;
    QSizeF sizePt;
};

// Problems with an input file, with a message written for the user that names the file.
struct SourceError {
    QString message;
};

bool isPdf(const QString& path);
bool isSupported(const QString& path);
QString fileFilter();

// Pages in a file. Throws SourceError.
int countPages(const QString& path);
// One page of one file. Throws SourceError.
Source loadPage(const QString& path, int index, int dpi);

std::optional<std::array<cv::Point2f, 4>> findPageQuad(const cv::Mat& bgr);
Page processPage(const Source& source, int dpi, const QString& paper);

// True if output is one of the inputs, also through a link.
bool isSource(const QString& output, const QStringList& inputs);

struct ConvertResult {
    int pages = 0;
    bool cancelled = false;
    QString error;
};

// Every page of every file, in order, into one PDF. The result is written beside the
// target and moved into place only when complete, so a failure or a cancel never
// damages an existing file.
ConvertResult convert(const QStringList& paths, int dpi, const QString& paper, const QString& output,
                      const std::function<void(int done, int total)>& progress = {},
                      const std::function<bool()>& cancelled = {});

}  // namespace DocumentProcessor
