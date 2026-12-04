# Image to GD

Import any image into the Geometry Dash level editor as real editor objects.

## Usage

1. Open any level in the editor.
2. Press the **Import Image** button on the right side of the screen.
3. Pick a quality preset (LOW / MEDIUM / HIGH / ULTRA), adjust width and palette
   size if you want, then **Pick Image** and **Import**.

The image is rebuilt above the ground line using GD's flat `Square` objects:
first a traced dark outline, then flat color fills underneath, with rect
merging to keep the object count low. Object placement happens a chunk per
frame with a live progress counter, and every step is undoable (Ctrl+Z).

Formats: PNG, JPG, JPEG, WEBP, TIFF (via the game's own image codecs).
Transparent backgrounds are detected and skipped automatically.

Requires [Geode](https://geode-sdk.org) 6.1.0+ and Geometry Dash 2.2091
(Windows / Android / Mac / iOS).

## Build

CI builds the mod automatically (Actions -> Build -> artifacts, combined
`.geode` package). To build locally:

```bash
export GEODE_SDK=/path/to/geode-sdk
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The compiled `.geode` file ends up in `build/`. Move it into your Geode mods
folder (via Geode -> Mods -> Open Mods Folder).
