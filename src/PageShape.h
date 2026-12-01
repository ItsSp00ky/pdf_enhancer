#pragma once

// Page geometry: the true proportions of a photographed sheet and the paper it is.
// Plain C++ so it can be tested without Qt or OpenCV (tests/page_shape_test.cpp).

#include <algorithm>
#include <array>
#include <cmath>
#include <utility>

namespace page_shape {

struct Point {
    double x;
    double y;
};

// Corners ordered top-left, top-right, bottom-right, bottom-left.
using Quad = std::array<Point, 4>;

// Width and height in points (1/72 inch).
using Size = std::pair<double, double>;

constexpr double kMm = 72.0 / 25.4;
constexpr Size kA4{210 * kMm, 297 * kMm};
constexpr Size kLetter{215.9 * kMm, 279.4 * kMm};
constexpr Size kLegal{215.9 * kMm, 355.6 * kMm};
constexpr Size kA5{148 * kMm, 210 * kMm};

constexpr double kSnapTolerance = 0.044;   // half the gap between A4's and Letter's proportions
constexpr double kForceTolerance = 0.08;   // a chosen paper size may correct a measured shape by this much

inline double distance(const Point& a, const Point& b) {
    return std::hypot(a.x - b.x, a.y - b.y);
}

inline double photographedWidth(const Quad& q) {
    return std::max(distance(q[2], q[3]), distance(q[1], q[0]));
}

inline double photographedHeight(const Quad& q) {
    return std::max(distance(q[1], q[2]), distance(q[0], q[3]));
}

// Order four points top-left, top-right, bottom-right, bottom-left: by angle around
// their centre, starting at the one with the smallest x + y. Sorting by x + y and
// y - x alone can pick one corner twice when the sheet is turned near 45 degrees.
inline Quad orderPoints(Quad q) {
    const double cx = (q[0].x + q[1].x + q[2].x + q[3].x) / 4;
    const double cy = (q[0].y + q[1].y + q[2].y + q[3].y) / 4;
    std::sort(q.begin(), q.end(), [&](const Point& a, const Point& b) {
        return std::atan2(a.y - cy, a.x - cx) < std::atan2(b.y - cy, b.x - cx);
    });
    const auto first = std::min_element(q.begin(), q.end(), [](const Point& a, const Point& b) {
        return a.x + a.y < b.x + b.y;
    });
    std::rotate(q.begin(), first, q.end());
    return q;
}

// True height/width of the sheet behind an ordered quad.
//
// The photographed edges cannot be used directly: tilting the camera foreshortens
// one direction, which is what squashed A4 pages (issue #16). This is Zhang & He's
// whiteboard rectification with the principal point at the image centre and, unless
// it is known, the focal length of a typical phone main camera.
inline double pageAspect(const Quad& q, double imageWidth, double imageHeight, double focal = 0) {
    using Vec = std::array<double, 3>;
    const auto cross = [](const Vec& a, const Vec& b) {
        return Vec{a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
    };
    const auto dot = [](const Vec& a, const Vec& b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; };
    const auto centred = [&](const Point& p) { return Vec{p.x - imageWidth / 2, p.y - imageHeight / 2, 1.0}; };

    const double naive = photographedHeight(q) / std::max(photographedWidth(q), 1e-6);
    const double diagonal = std::hypot(imageWidth, imageHeight);
    if (!(focal / diagonal >= 0.3 && focal / diagonal <= 5)) {
        focal = 0.6 * diagonal;
    }
    const Vec tl = centred(q[0]), tr = centred(q[1]), br = centred(q[2]), bl = centred(q[3]);
    const double k2 = dot(cross(tl, br), bl) / dot(cross(tr, br), bl);
    const double k3 = dot(cross(tl, br), tr) / dot(cross(bl, br), tr);
    const auto length = [&](double k, const Vec& v) {
        return std::hypot((k * v[0] - tl[0]) / focal, (k * v[1] - tl[1]) / focal, k * v[2] - tl[2]);
    };
    const double aspect = length(k3, bl) / length(k2, tr);
    // A quad no real camera position explains gives an absurd ratio; trust the edges then.
    return std::isfinite(aspect) && aspect / naive > 0.4 && aspect / naive < 2.5 ? aspect : naive;
}

// A portrait paper size turned landscape when the page is wider than tall.
inline Size oriented(const Size& paper, double aspect) {
    return aspect >= 1 ? paper : Size{paper.second, paper.first};
}

// The largest size with this height/width ratio inside box.
inline Size fitInside(const Size& box, double aspect) {
    const double width = std::min(box.first, box.second / aspect);
    return {width, width * aspect};
}

inline double shapeDifference(const Size& paper, double aspect) {
    return std::abs(std::log(paper.second / paper.first / aspect));
}

// The closest of A4, Letter and Legal, the right way up. A5 has A4's shape, so it is chosen only by hand.
inline std::pair<Size, double> nearestPaper(double aspect) {
    Size best = oriented(kA4, aspect);
    for (const Size& paper : {kLetter, kLegal}) {
        if (shapeDifference(oriented(paper, aspect), aspect) < shapeDifference(best, aspect)) {
            best = oriented(paper, aspect);
        }
    }
    return {best, shapeDifference(best, aspect)};
}

// Output pixels for a physical size: at most `dpi`, never upscaled past the available pixels.
inline std::pair<int, int> pixelSize(const Size& sizePt, double dpi, double availableWidth, double availableHeight) {
    const double w = sizePt.first / 72, h = sizePt.second / 72;
    dpi = std::min(dpi, std::max(availableWidth / w, availableHeight / h));
    return {std::max(1, static_cast<int>(std::lround(w * dpi))), std::max(1, static_cast<int>(std::lround(h * dpi)))};
}

}  // namespace page_shape
