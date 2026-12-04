# img2gd

Import any image into Geometry Dash as real editor objects - right inside the
level editor. A [Geode](https://geode-sdk.org) mod for GD 2.2091.

## Install

1. Download `img2gd.geode` from the [latest release](https://github.com/DaxBarrink/img2gd/releases/latest)
   (each release also ships the full source code zip).
2. Move it into your Geode mods folder: in-game **Geode -> Mods -> Open Mods Folder**.
3. Works on Windows, and on Linux through Steam Play/Proton (Geode targets the
   Windows build of GD, which is what Steam installs on Linux), plus Android and Mac.

## Usage

1. Open any level in the editor.
2. Press **Import Image** (bottom-right of the screen).
3. Pick a preset, then **Pick Image** and **Import**.

| Preset | Width | Palette | Result (GT3 RS photo) |
|---|---|---|---|
| LOW | 100 | 16 | ~930 objects, chunky art style |
| MEDIUM | 160 | 32 | ~2.3k objects |
| HIGH | 220 | 64 | ~4k objects |
| ULTRA | 280 | 256 | ~7.7k objects, max detail |

Width and palette can be typed in manually before importing.

## How it works

The mod rebuilds the image above the ground line the way an artist would:

1. **Background removal** - when all four corners agree, that color is the page
   behind the artwork and is cleared, so transparent areas become nothing.
2. **Downscale** - the image is averaged onto the GD block grid (one cell =
   30x30 units). Width is what you chose; height follows the aspect ratio and is
   clamped to 86 blocks so nothing pokes through the GD ceiling.
3. **Quantization** - a median-cut palette (2-256 colors) keeps shading smooth
   without one color channel per object.
4. **Smoothing** - majority-vote despeckle removes single-cell noise so regions
   merge cleanly.
5. **Outline tracing** - cells bordering transparency or a significantly
   different color get a darkened edge color; interiors stay flat fill. The
   threshold keeps smooth gradients from being traced as bands.
6. **Rectangle merge** - every maximal rectangle of one color becomes a single
   flat 2.2 `Square` (ID 3627) stretched via separate X/Y scale, grown 3% so
   hairline seams between objects disappear.
7. **Placement** - objects are placed 500 per frame with a live progress
   counter; colors are applied as per-object absolute HSV overrides (keys 41/42)
   so every object gets an exact color with no color channels at all. Every
   chunk is undoable with Ctrl+Z.

Supported image formats: PNG, JPG, JPEG, WEBP, TIFF (via the game's own codecs).

## Building from source

The Actions workflow builds the mod on every push and uploads the combined
`.geode` as an artifact. To build locally:

```bash
export GEODE_SDK=/path/to/geode-sdk
cd geode-mod
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The compiled `.geode` ends up in `build/`.
