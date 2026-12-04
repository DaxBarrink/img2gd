# Image to GD

**Turn any image into Geometry Dash objects — inside the level editor.**

Open any level in the editor, click **Import Image**, pick a picture (PNG /
JPG / WEBP / TIFF), and the mod rebuilds it on the canvas out of real, editable
GD objects.

## How to use

1. Open any level in the **editor**. The small **img2gd** button appears in
   three places (any one works): bottom-right of the **editor UI**, bottom-right
   of the **pause menu** (Esc), and bottom-right of the **Level Settings** popup.
2. Press it and pick a quality preset (LOW / MEDIUM / HIGH / ULTRA — the button
   row at the bottom), optionally type a custom width or palette size.
3. Choose the image with **Browse** or by pasting its path into the top field.
4. Press the big green **Make out of objects** button. The pause menu closes
   automatically and the camera jumps straight to the art.

Everything placed is undoable (Ctrl+Z). Transparent backgrounds are detected
and skipped automatically, tall art is shrunk to stay under the GD ceiling,
and same-color regions are merged into as few objects as possible.

## How it works

The image is averaged onto the GD block grid, quantized to a median-cut
palette, then rebuilt like an artist would: a darkened outline is traced
around real shape boundaries first, then the interiors are flat-filled with
GD's flat 2.2 `Square` (ID 3627) — every maximal same-color rectangle becomes
one stretched object, grown 3% to kill seams. Colors are exact per-object HSV
overrides, so no color channels are used.

Requires [Geode](https://geode-sdk.org) 6.1.0+ and Geometry Dash 2.2091
(Windows, Mac, Android, or Linux via Proton).

## Build

CI builds the mod automatically (Actions -> Build -> artifacts, combined
`.geode` package). To build locally:

```bash
export GEODE_SDK=/path/to/geode-sdk
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```
