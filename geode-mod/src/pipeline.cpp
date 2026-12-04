#include "pipeline.hpp"

#include <Geode/Geode.hpp>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <limits>
#include <numeric>
#include <unordered_map>

using namespace geode::prelude;

namespace i2gd {

namespace {

constexpr int kBlock = 30;        // GD grid units per cell
constexpr int kHalfBlock = kBlock / 2;
constexpr int kGroundY = 105;     // world Y of the ground line
constexpr int kMaxHeightBlocks = 86;
constexpr float kFillOverlap = 1.03f;
constexpr int kFlatSquare = 3627; // 2.2 flat "Square": borderless, scales cleanly

struct Cell {
    int r, g, b;
};

int pxAt(std::vector<uint8_t> const& img, int w, int x, int y, int c) {
    return img[(static_cast<size_t>(y) * w + x) * 4 + c];
}

void removeBackground(std::vector<uint8_t>& img, Rgb bg, int tol) {
    long long t2 = static_cast<long long>(tol) * tol;
    for (size_t i = 0; i + 3 < img.size(); i += 4) {
        long long dr = img[i + 0] - bg.r;
        long long dg = img[i + 1] - bg.g;
        long long db = img[i + 2] - bg.b;
        if (dr * dr + dg * dg + db * db <= t2) {
            img[i + 3] = 0;
        }
    }
}

// Median cut: repeatedly split the bucket with the largest color spread at its
// median until the palette is full, then emit bucket means.
void medianCut(std::vector<Cell> const& pixels, int maxColors, std::vector<Rgb>& palette) {
    struct Bucket {
        std::vector<size_t> idx;
    };

    std::vector<Bucket> buckets;
    Bucket root;
    root.idx.resize(pixels.size());
    std::iota(root.idx.begin(), root.idx.end(), 0);
    buckets.push_back(std::move(root));

    auto channelOf = [&pixels](size_t i, int c) {
        return c == 0 ? pixels[i].r : (c == 1 ? pixels[i].g : pixels[i].b);
    };

    while (static_cast<int>(buckets.size()) < maxColors) {
        int best = -1;
        int bestRange = 0;
        for (size_t b = 0; b < buckets.size(); ++b) {
            if (buckets[b].idx.size() < 2) continue;
            int mn[3] = {255, 255, 255}, mx[3] = {0, 0, 0};
            for (size_t i : buckets[b].idx) {
                for (int c = 0; c < 3; ++c) {
                    int v = channelOf(i, c);
                    mn[c] = std::min(mn[c], v);
                    mx[c] = std::max(mx[c], v);
                }
            }
            for (int c = 0; c < 3; ++c) {
                int range = mx[c] - mn[c];
                if (range > bestRange) {
                    bestRange = range;
                    best = static_cast<int>(b);
                }
            }
        }
        if (best < 0 || bestRange == 0) break;

        auto& idx = buckets[best].idx;
        int mn[3] = {255, 255, 255}, mx[3] = {0, 0, 0};
        for (size_t i : idx) {
            for (int c = 0; c < 3; ++c) {
                int v = channelOf(i, c);
                mn[c] = std::min(mn[c], v);
                mx[c] = std::max(mx[c], v);
            }
        }
        int ch = 0;
        for (int c = 1; c < 3; ++c) {
            if (mx[c] - mn[c] > mx[ch] - mn[ch]) ch = c;
        }
        auto nth = idx.begin() + idx.size() / 2;
        std::nth_element(idx.begin(), nth, idx.end(),
            [&](size_t a, size_t b) { return channelOf(a, ch) < channelOf(b, ch); });

        Bucket left;
        left.idx.assign(std::make_move_iterator(idx.begin()), std::make_move_iterator(nth));
        idx.erase(idx.begin(), nth);
        buckets.push_back(std::move(left));
    }

    for (auto const& b : buckets) {
        if (b.idx.empty()) continue;
        long r = 0, g = 0, bl = 0;
        for (size_t i : b.idx) {
            r += pixels[i].r;
            g += pixels[i].g;
            bl += pixels[i].b;
        }
        palette.push_back({
            static_cast<int>(r / static_cast<long>(b.idx.size())),
            static_cast<int>(g / static_cast<long>(b.idx.size())),
            static_cast<int>(bl / static_cast<long>(b.idx.size()))
        });
    }
}

int nearestPalette(std::vector<Rgb> const& palette, Cell const& c) {
    int best = 0;
    long bestD2 = std::numeric_limits<long>::max();
    for (size_t i = 0; i < palette.size(); ++i) {
        long dr = c.r - palette[i].r;
        long dg = c.g - palette[i].g;
        long db = c.b - palette[i].b;
        long d2 = dr * dr + dg * dg + db * db;
        if (d2 < bestD2) {
            bestD2 = d2;
            best = static_cast<int>(i);
        }
    }
    return best;
}

std::vector<int> smooth(std::vector<int> indices, std::vector<uint8_t> const& opaq,
                        int width, int height, size_t paletteSize, int passes) {
    std::vector<int> counts(paletteSize);
    for (int p = 0; p < passes; ++p) {
        std::vector<int> out = indices;
        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                int i = y * width + x;
                if (!opaq[i]) continue;
                std::fill(counts.begin(), counts.end(), 0);
                for (int dy = -1; dy <= 1; ++dy) {
                    for (int dx = -1; dx <= 1; ++dx) {
                        if (dx == 0 && dy == 0) continue;
                        int nx = x + dx, ny = y + dy;
                        if (nx < 0 || nx >= width || ny < 0 || ny >= height) continue;
                        int j = ny * width + nx;
                        if (opaq[j]) ++counts[indices[j]];
                    }
                }
                int best = indices[i], bestN = 0;
                for (size_t c = 0; c < counts.size(); ++c) {
                    if (counts[c] > bestN) {
                        bestN = counts[c];
                        best = static_cast<int>(c);
                    }
                }
                if (bestN >= 6 && best != indices[i]) out[i] = best;
            }
        }
        indices = std::move(out);
    }
    return indices;
}

std::vector<uint8_t> findOutline(std::vector<int> const& indices, std::vector<Rgb> const& colors,
                                 std::vector<uint8_t> const& opaq, int width, int height,
                                 int threshold) {
    long long t2 = static_cast<long long>(threshold) * threshold;
    std::vector<uint8_t> out(width * height, 0);
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            int i = y * width + x;
            if (!opaq[i]) continue;
            if (x == 0 || x == width - 1 || y == 0 || y == height - 1) {
                out[i] = 1;
                continue;
            }
            Rgb const& cr = colors[indices[i]];
            int const neighbors[4] = {i - 1, i + 1, i - width, i + width};
            for (int n : neighbors) {
                if (!opaq[n]) {
                    out[i] = 1;
                    break;
                }
                Rgb const& d = colors[indices[n]];
                long long dr = cr.r - d.r, dg = cr.g - d.g, db = cr.b - d.b;
                if (dr * dr + dg * dg + db * db > t2) {
                    out[i] = 1;
                    break;
                }
            }
        }
    }
    return out;
}

struct Rect {
    int x, y, w, h;
    int color;
};

std::vector<Rect> mergeRectangles(std::vector<int> const& indices, std::vector<uint8_t> const& opaq,
                                  int width, int height, int maxSide) {
    std::vector<uint8_t> visited(width * height, 0);
    std::vector<Rect> rects;
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            int i = y * width + x;
            if (visited[i] || !opaq[i]) continue;
            int color = indices[i];
            int w = 1;
            while (x + w < width && !visited[i + w] && opaq[i + w] && indices[i + w] == color) ++w;
            int h = 1;
            while (y + h < height) {
                int rowBase = (y + h) * width;
                bool rowOk = true;
                for (int dx = 0; dx < w; ++dx) {
                    int j = rowBase + x + dx;
                    if (visited[j] || !opaq[j] || indices[j] != color) {
                        rowOk = false;
                        break;
                    }
                }
                if (!rowOk) break;
                ++h;
            }
            for (int dy = 0; dy < h; ++dy)
                for (int dx = 0; dx < w; ++dx)
                    visited[(y + dy) * width + x + dx] = 1;
            if (maxSide > 0) {
                for (int sy = 0; sy < h; sy += maxSide) {
                    int hh = std::min(maxSide, h - sy);
                    for (int sx = 0; sx < w; sx += maxSide) {
                        int ww = std::min(maxSide, w - sx);
                        rects.push_back({x + sx, y + sy, ww, hh, color});
                    }
                }
            } else {
                rects.push_back({x, y, w, h, color});
            }
        }
    }
    return rects;
}

std::string fmtScale(float v) {
    if (std::fabs(v - std::round(v)) < 1e-4f) {
        return std::to_string(static_cast<int>(std::lround(v)));
    }
    char buf[32];
    snprintf(buf, sizeof(buf), "%.4g", v);
    return buf;
}

ObjectSpec rectToSpec(Rect const& r, int gridHeight) {
    int row = gridHeight - 1 - r.y - (r.h - 1);
    ObjectSpec o;
    o.id = kFlatSquare;
    o.x = r.x * kBlock + kHalfBlock * r.w;
    o.y = kGroundY + kHalfBlock + row * kBlock + kHalfBlock * r.h;
    o.scaleX = fmtScale(r.w * kFillOverlap);
    o.scaleY = fmtScale(r.h * kFillOverlap);
    return o;
}

}

bool decodeImageFile(std::string const& path, std::vector<uint8_t>& rgba, int& w, int& h) {
    std::ifstream file(path, std::ios::binary);
    if (!file) return false;
    std::vector<char> bytes((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    if (bytes.empty()) return false;

    CCImage image;
    if (!image.initWithImageData(
            reinterpret_cast<void*>(bytes.data()),
            static_cast<int>(bytes.size()),
            CCImage::kFmtUnKnown)) {
        return false;
    }

    w = image.getWidth();
    h = image.getHeight();
    if (w <= 0 || h <= 0) return false;

    unsigned char* data = image.getData();
    rgba.assign(static_cast<size_t>(w) * h * 4, 255);
    if (image.hasAlpha()) {
        std::copy(data, data + static_cast<size_t>(w) * h * 4, rgba.begin());
    } else {
        for (size_t i = 0; i < static_cast<size_t>(w) * h; ++i) {
            rgba[i * 4 + 0] = data[i * 3 + 0];
            rgba[i * 4 + 1] = data[i * 3 + 1];
            rgba[i * 4 + 2] = data[i * 3 + 2];
        }
    }
    return true;
}

PipelineResult convertImage(std::vector<uint8_t> img, int iw, int ih, Settings const& s) {
    PipelineResult result;

    // Background removal: when the four corners agree, that color is the page
    // behind the artwork - clear it so only the artwork itself is rebuilt.
    if (iw > 5 && ih > 5) {
        Rgb base = { pxAt(img, iw, 2, 2, 0), pxAt(img, iw, 2, 2, 1), pxAt(img, iw, 2, 2, 2) };
        Rgb corners[3] = {
            { pxAt(img, iw, iw - 3, 2, 0), pxAt(img, iw, iw - 3, 2, 1), pxAt(img, iw, iw - 3, 2, 2) },
            { pxAt(img, iw, 2, ih - 3, 0), pxAt(img, iw, 2, ih - 3, 1), pxAt(img, iw, 2, ih - 3, 2) },
            { pxAt(img, iw, iw - 3, ih - 3, 0), pxAt(img, iw, iw - 3, ih - 3, 1), pxAt(img, iw, iw - 3, ih - 3, 2) }
        };
        bool uniform = true;
        for (auto const& c : corners) {
            long long dr = c.r - base.r, dg = c.g - base.g, db = c.b - base.b;
            if (dr * dr + dg * dg + db * db > 900) {
                uniform = false;
                break;
            }
        }
        if (uniform) removeBackground(img, base, s.bgTolerance);
    }

    // Grid size: width chosen by the user, height from the aspect ratio,
    // clamped to what GD keeps visible above the ground.
    int gw = std::max(1, std::min(s.width, 300));
    int gh = std::max(1, static_cast<int>(std::lround(static_cast<double>(ih) * gw / iw)));
    if (gh > kMaxHeightBlocks) {
        gh = kMaxHeightBlocks;
        gw = std::max(1, static_cast<int>(std::lround(static_cast<double>(iw) * gh / ih)));
        result.hitHeightLimit = true;
    }

    // Box downscale (average every channel, including alpha).
    std::vector<Cell> small(static_cast<size_t>(gw) * gh);
    std::vector<int> alpha(static_cast<size_t>(gw) * gh);
    for (int gy = 0; gy < gh; ++gy) {
        int y0 = static_cast<int>(static_cast<long long>(gy) * ih / gh);
        int y1 = std::max(y0 + 1, static_cast<int>(static_cast<long long>(gy + 1) * ih / gh));
        for (int gx = 0; gx < gw; ++gx) {
            int x0 = static_cast<int>(static_cast<long long>(gx) * iw / gw);
            int x1 = std::max(x0 + 1, static_cast<int>(static_cast<long long>(gx + 1) * iw / gw));
            long r = 0, g = 0, b = 0, a = 0, n = 0;
            for (int y = y0; y < y1; ++y) {
                for (int x = x0; x < x1; ++x) {
                    size_t i = (static_cast<size_t>(y) * iw + x) * 4;
                    r += img[i + 0];
                    g += img[i + 1];
                    b += img[i + 2];
                    a += img[i + 3];
                    ++n;
                }
            }
            size_t o = static_cast<size_t>(gy) * gw + gx;
            small[o] = { static_cast<int>(r / n), static_cast<int>(g / n), static_cast<int>(b / n) };
            alpha[o] = static_cast<int>(a / n);
        }
    }

    // Median-cut quantization on all cells, then nearest-color mapping.
    std::vector<Rgb> palette;
    medianCut(small, std::clamp(s.colors, 2, 256), palette);
    std::vector<int> indices(static_cast<size_t>(gw) * gh);
    for (size_t i = 0; i < small.size(); ++i) indices[i] = nearestPalette(palette, small[i]);

    std::vector<uint8_t> opaq(static_cast<size_t>(gw) * gh);
    for (size_t i = 0; i < opaq.size(); ++i) opaq[i] = alpha[i] >= s.alphaThreshold ? 1 : 0;

    if (s.smooth > 0) {
        indices = smooth(indices, opaq, gw, gh, palette.size(), std::min(s.smooth, 4));
    }

    // Outline first: the cells an artist would trace get a darkened edge color,
    // everything else stays flat fill.
    auto outlineMask = findOutline(indices, palette, opaq, gw, gh, s.outlineThreshold);

    std::vector<uint8_t> work = opaq;
    for (size_t i = 0; i < work.size(); ++i) {
        if (outlineMask[i]) work[i] = 0;
    }
    auto fillRects = mergeRectangles(indices, work, gw, gh, s.maxScale);
    for (auto const& r : fillRects) {
        ObjectSpec o = rectToSpec(r, gh);
        Rgb const& c = palette[r.color];
        o.r = c.r;
        o.g = c.g;
        o.b = c.b;
        result.objects.push_back(std::move(o));
    }

    // Outline rects are appended after the fills so they render on top.
    std::unordered_map<uint32_t, int> outlinePalette;
    std::vector<int> outlineIndices(static_cast<size_t>(gw) * gh, 0);
    std::vector<uint8_t> outlineOpaque(static_cast<size_t>(gw) * gh, 0);
    for (size_t i = 0; i < outlineMask.size(); ++i) {
        if (!outlineMask[i]) continue;
        Rgb const& c = palette[indices[i]];
        Rgb oc{ static_cast<int>(c.r * 0.35f), static_cast<int>(c.g * 0.35f), static_cast<int>(c.b * 0.35f) };
        uint32_t key = (static_cast<uint32_t>(oc.r) << 16) | (static_cast<uint32_t>(oc.g) << 8) | static_cast<uint32_t>(oc.b);
        auto it = outlinePalette.find(key);
        int idx;
        if (it == outlinePalette.end()) {
            idx = static_cast<int>(outlinePalette.size());
            outlinePalette.emplace(key, idx);
        } else {
            idx = it->second;
        }
        outlineIndices[i] = idx;
        outlineOpaque[i] = 1;
    }
    if (!outlinePalette.empty()) {
        std::vector<Rgb> outlineColors(outlinePalette.size());
        for (auto const& [key, idx] : outlinePalette) {
            outlineColors[idx] = { static_cast<int>((key >> 16) & 0xFF),
                                   static_cast<int>((key >> 8) & 0xFF),
                                   static_cast<int>(key & 0xFF) };
        }
        auto outlineRects = mergeRectangles(outlineIndices, outlineOpaque, gw, gh, s.maxScale);
        for (auto const& r : outlineRects) {
            ObjectSpec o = rectToSpec(r, gh);
            Rgb const& c = outlineColors[r.color];
            o.r = c.r;
            o.g = c.g;
            o.b = c.b;
            result.objects.push_back(std::move(o));
        }
    }

    result.gridWidth = gw;
    result.gridHeight = gh;
    return result;
}

std::string rgbToHsvString(int r, int g, int b) {
    float rn = r / 255.0f, gn = g / 255.0f, bn = b / 255.0f;
    float v = std::max({rn, gn, bn});
    float s = v == 0.f ? 0.f : (v - std::min({rn, gn, bn})) / v;
    float h = 0.f;
    if (s > 0.f) {
        float delta = v - std::min({rn, gn, bn});
        if (v == rn) h = 60.f * (gn - bn) / delta;
        else if (v == gn) h = 60.f * (2.f + (bn - rn) / delta);
        else h = 60.f * (4.f + (rn - gn) / delta);
        if (h < 0.f) h += 360.f;
    }
    char buf[64];
    snprintf(buf, sizeof(buf), "%.2fa%.2fa%.2fa1a1", h, s, v);
    return buf;
}

}
