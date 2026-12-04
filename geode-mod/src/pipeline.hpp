#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace i2gd {

struct Rgb {
    int r = 0, g = 0, b = 0;
};

struct Settings {
    int width = 140;             // grid width in GD blocks (height follows aspect)
    int colors = 96;             // median-cut palette size
    int smooth = 0;              // majority-vote smoothing passes
    int outlineThreshold = 75;   // RGB distance that counts as a real boundary
    int alphaThreshold = 128;    // alpha >= this counts as opaque
    int bgTolerance = 32;        // background removal tolerance
    int maxScale = 4;            // largest rect per axis, in cells
};

struct ObjectSpec {
    int id = 0;
    int x = 0;
    int y = 0;
    std::string scaleX;
    std::string scaleY;
    int r = 0, g = 0, b = 0;
};

struct PipelineResult {
    int gridWidth = 0;
    int gridHeight = 0;
    std::vector<ObjectSpec> objects;
    bool hitHeightLimit = false;
};

// Decodes PNG / JPG / TIFF / WEBP / BMP (via GD's bundled codecs) to RGBA8.
bool decodeImageFile(std::string const& path, std::vector<uint8_t>& rgba, int& w, int& h);

PipelineResult convertImage(std::vector<uint8_t> rgba, int w, int h, Settings const& s);

std::string rgbToHsvString(int r, int g, int b);

}
