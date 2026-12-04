# img2gd

**Turn any image into Geometry Dash objects — inside the level editor.**

img2gd is a [Geode](https://geode-sdk.org) mod for Geometry Dash 2.2091. Open
your level editor, click one button, pick a picture, and the mod rebuilds that
picture on the canvas out of real, editable GD objects — like tracing and
coloring it with the editor's own blocks.

## What it does

- Rebuilds any **PNG / JPG / WEBP / TIFF** image above the ground line in the editor
- Traces the **outlines** of shapes (like an artist would) and fills the
  interiors with flat color, using GD's flat `Square` object
- Detects and skips solid backgrounds automatically, so only the artwork is rebuilt
- Keeps art **under the GD ceiling** (tall images are shrunk to fit)
- Keeps the object count low by merging every same-color region into the
  fewest, largest objects possible — a 160-block-wide photo typically lands at
  2–3k objects, not 50k
- Gives every object its exact color, with **zero color channels** used
- Everything it places is **undoable** (Ctrl+Z), and nothing else in your level is touched

## How to use it

1. **Install:** download `img2gd.geode` from the
   [latest release](https://github.com/DaxBarrink/img2gd/releases/latest) and
   drop it into your Geode mods folder (in-game: **Geode → Mods → Open Mods Folder**).
2. Open any level in the **editor**. There are **three** places to find the
   small **img2gd** button (any one of them works):
   - bottom-right of the **editor UI**, visible as soon as the editor loads,
   - bottom-right of the **editor pause menu** (Esc),
   - bottom-right of the **Level Settings** popup (wrench/settings button in the editor).
3. Pick a quality preset (LOW / MEDIUM / HIGH / ULTRA — the row of buttons at
   the **bottom**), optionally type a custom width or palette size.
4. Choose the image: either click **Browse** and pick a file, or **paste the
   image path** into the top field. Pasting a path avoids the native file
   dialog, which can break the game's resolution under Proton (if that
   happens, the mod now auto-repairs the viewport within a second).
5. Press the big green **Make out of objects** button. The pause menu closes
   automatically and the camera jumps to the art — watch the progress counter
   while the objects appear chunk by chunk. Done!

If you don't see the button, check **Geode → Mods** shows **Image to GD
v1.4.0** and is enabled.

Works on Windows, on Linux through Steam Play/Proton (Geode targets the Windows
build of GD, which is what Steam installs on Linux), and on Android/Mac.

## Quality presets

| Preset | Width | Palette | Example (GT3 RS photo) |
|---|---|---|---|
| **LOW** | 100 blocks | 16 colors | ~930 objects — chunky, cartoon-y |
| **MEDIUM** | 160 blocks | 32 colors | ~2.3k objects — good balance |
| **HIGH** | 220 blocks | 64 colors | ~4k objects — detailed |
| **ULTRA** | 280 blocks | 256 colors | ~7.7k objects — maximum detail |

Manual width (20–300 blocks) and palette (2–256 colors) override the preset
values. Bigger width + more colors = closer to the original image, but more
objects (and lower FPS in-game on big builds).

## How the algorithm works

1. **Background removal** — if all four corners of the image agree, that color
   is the page behind the artwork and is made transparent.
2. **Downscale** — the image is averaged onto the GD block grid (1 cell =
   30×30 units). Height follows the aspect ratio and is clamped to 86 blocks
   so nothing pokes through the ceiling.
3. **Quantization** — a median-cut palette (2–256 colors) keeps shading smooth
   without needing one color channel per object.
4. **Smoothing** — a majority-vote filter removes single-cell noise so regions
   merge cleanly.
5. **Outline tracing** — cells bordering transparency or a very different
   color get a darkened edge color; interiors stay flat fill. The threshold
   keeps smooth gradients (sky, car paint) from being traced as bands.
6. **Rectangle merge** — every maximal rectangle of one color becomes a single
   flat 2.2 `Square` (ID 3627) stretched via separate X/Y scale, grown 3% so
   hairline seams between objects disappear.
7. **Placement** — objects are placed 500 per frame with a live progress
   counter; colors are applied as per-object absolute HSV overrides, so each
   object renders its exact color with no color channels at all.

## Building from source

The Actions workflow builds the mod on every push and attaches the combined
`.geode` to a GitHub release whenever a `v*` tag is pushed. To build locally:

```bash
export GEODE_SDK=/path/to/geode-sdk
cd geode-mod
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The compiled `.geode` ends up in `build/`.
