// Geometry only: no Qt or OpenCV. Built and run by ctest; by hand:
// g++ -std=c++17 -Wall -Wextra tests/page_shape_test.cpp -o /tmp/t && /tmp/t
#include "../src/PageShape.h"

#include <cstdio>

using namespace page_shape;

// Corners of a width x height mm sheet seen by a pinhole camera at 420 mm.
static Quad photo(double w, double h, double tiltDeg, double panDeg, double rollDeg) {
    const double rad = std::acos(-1.0) / 180, t = tiltDeg * rad, p = panDeg * rad, r = rollDeg * rad;
    const double W = 3000, H = 4000, f = 0.6 * std::hypot(W, H);
    Quad out{};
    const double sx[] = {-1, 1, 1, -1}, sy[] = {-1, -1, 1, 1};
    for (size_t i = 0; i < 4; ++i) {
        const double x0 = sx[i] * w / 2, y0 = sy[i] * h / 2;
        const double x1 = x0 * std::cos(r) - y0 * std::sin(r), y1 = x0 * std::sin(r) + y0 * std::cos(r);
        const double y2 = y1 * std::cos(t), z2 = y1 * std::sin(t);
        const double x3 = x1 * std::cos(p) + z2 * std::sin(p), z3 = -x1 * std::sin(p) + z2 * std::cos(p) + 420;
        out[i] = {f * x3 / z3 + W / 2, f * y2 / z3 + H / 2};
    }
    return out;
}

static int failures = 0;

static void expectNear(const char* what, double actual, double expected, double tolerance) {
    if (!(std::abs(actual - expected) <= tolerance)) {
        std::printf("FAIL %s: %.4f, expected %.4f\n", what, actual, expected);
        ++failures;
    }
}

static Size paperFor(double aspect) {
    const auto [paper, difference] = nearestPaper(aspect);
    return difference <= kSnapTolerance ? paper : Size{0, 0};
}

int main() {
    const double angles[][2] = {{0, 0}, {10, 0}, {20, 0}, {30, 0}, {0, 20}, {20, 15}, {40, 10}};
    for (const auto& a : angles) {
        for (const double roll : {0.0, 5.0, -8.0}) {
            expectNear("A4", paperFor(pageAspect(photo(210, 297, a[0], a[1], roll), 3000, 4000)).second, kA4.second, 1e-9);
            expectNear("Letter", paperFor(pageAspect(photo(215.9, 279.4, a[0], a[1], roll), 3000, 4000)).second, kLetter.second, 1e-9);
            expectNear("landscape A4", paperFor(pageAspect(photo(297, 210, a[0], a[1], roll), 3000, 4000)).first, kA4.second, 1e-9);
            expectNear("receipt", paperFor(pageAspect(photo(100, 297, a[0], a[1], roll), 3000, 4000)).first, 0, 0);
        }
    }
    // The rule this replaces: a 20 degree tilt made A4 look squashed.
    const Quad tilted = photo(210, 297, 20, 0, 0);
    expectNear("old rule at 20 degrees", photographedHeight(tilted) / photographedWidth(tilted), 1.20, 0.01);
    expectNear("collapsed quad is finite", std::isfinite(pageAspect({{{0, 0}, {10, 0}, {20, 0}, {30, 0}}}, 100, 100)), 1, 0);

    // Turned 45 degrees: sorting by x + y and y - x alone picks one corner twice.
    const double c = std::sqrt(0.5);
    Quad turned{};
    const Point corners[] = {{-100, -141}, {100, -141}, {100, 141}, {-100, 141}};
    for (size_t i = 0; i < 4; ++i) {
        turned[i] = {corners[i].x * c - corners[i].y * c, corners[i].x * c + corners[i].y * c};
    }
    const Quad ordered = orderPoints({turned[2], turned[0], turned[3], turned[1]});
    for (size_t i = 0; i < 4; ++i) {
        for (size_t j = i + 1; j < 4; ++j) {
            expectNear("four distinct corners", distance(ordered[i], ordered[j]) > 1, 1, 0);
        }
    }
    const Quad shuffled = orderPoints({{{90, 95}, {10, 5}, {5, 100}, {100, 0}}});
    expectNear("top-left first", shuffled[0].x, 10, 0);
    expectNear("clockwise", shuffled[1].x, 100, 0);

    expectNear("fit inside A4", fitInside(kA4, 2.97).second, kA4.second, 1e-9);
    expectNear("never upscaled", pixelSize(kA4, 400, 827, 1169).first, 827, 1);
    std::puts(failures ? "FAILED" : "ok");
    return failures != 0;
}
