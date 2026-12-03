# img2gd

Convert any image into a Geometry Dash level (`.gdlvl`) made out of blocks.

## Usage

```bash
pip install Pillow numpy
python img2gdlvl.py art.png -o art.gdlvl --name "My Art"
```

Import the generated file in GD 2.209+: **editor -> pause menu -> import level**.

## How it works

1. Rasterizes the image onto the GD block grid (1 pixel = one 30x30-unit cell; `--width` sets resolution in blocks).
2. Quantizes colors into a flat palette (median cut, no dithering) - each palette color becomes one color channel in the level header, so thousands of blocks share ~N channels instead of unique per-object colors. This keeps the level fast and the file small.
3. Optionally removes the background (`--bg auto`) and despeckles noise (`--smooth`).
4. **Texture fitting (real game objects, needs `--assets`):** point `--assets` at your GD `Resources` folder and the converter reads every object sprite sheet (`*.plist` + `*.png`), then scores the game's REAL object sprites against each image region at grid resolution. Each sprite is fitted with a per-channel tint gain - exactly what a GD color channel does in-game - and wins only when it explains the region's pixels better than a flat fill (errors are compared on the region interior, so edge blending doesn't skew the result). The fitted tint is emitted as a dedicated color channel. This can collapse an entire textured area into ONE object: in tests, 1525 objects -> 82.
5. **Shape fitting:** remaining regions are matched against an analytic catalog (Square 3627, Circle 3621, Hollow Circle 3622, Triangle 3628, Diamond 3624, Hexagon 3629 - all flat 2.2 pixel-tab objects, with rotations and per-axis stretch). A shape wins when it covers the region within `--shape-tolerance` AND saves at least 3 rectangles. Shapes that turn ugly when stretched (triangles, diamonds, hexagons) are skipped for elongated regions, so nothing gets emitted as a distorted or rotated blob.
6. **Rectangle merge:** every maximal rectangle of one color becomes a SINGLE object using GD 2.2's separate X/Y scale (object string keys 128/129).
7. Encodes the official 2.2 container: object string -> gzip -> URL-safe base64 -> `k4` of a plist -> gzip -> URL-safe base64 = `.gdlvl`.

## Using real GD objects (`--assets`)

Find your Geometry Dash `Resources` folder (Steam: `steamapps/common/Geometry Dash/Resources`) and pass it:

```bash
python img2gdlvl.py art.png --assets "/path/to/Geometry Dash/Resources" -o art.gdlvl
```

- Every `*.plist` sprite sheet in the folder is parsed (cocos2d v2 format, rotated frames handled); frames named `<objectid>_..._001.png` are preferred.
- Only sprites whose aspect / opacity roughly match a region are evaluated (`--assets-limit` caps how many per region).
- `--assets-ids "1-500,3621-3629"` restricts fitting to specific object IDs.
- Requires `numpy`.

## Realistic mode (photo-like results)

Maximum fidelity to the source image:

```bash
python img2gdlvl.py photo.png --width 300 --colors 256 --dither -o photo.gdlvl
```

- `--width 300` - resolution is the #1 realism lever; 300 blocks wide renders a car photo recognizably (the example GT3 RS needs ~10-11k objects at this size; expect FPS drop in-game on lower-end devices)
- `--colors 256` - more color channels = smoother shading, less posterization
- `--dither` - Floyd-Steinberg error diffusion against the palette; removes the hard color bands on gradients (car paint, sky). Costs ~10% more objects at high resolutions
- Skip `--assets` for realism: real GD sprites replace photo detail with game textures, which is a *style* choice, not fidelity

## Options

| Flag | Default | Description |
|---|---|---|
| `--width` | 140 | grid width in blocks (higher = more detail, more objects) |
| `--colors` | 96 | palette size / color channels (max 900) |
| `--object-id` | 3627 | object used for rectangular regions (3627 = flat 2.2 Square, 1 = classic block) |
| `--assets` | off | path to the GD `Resources` folder; score the game's real sprites per region |
| `--assets-limit` | 300 | max atlas sprites evaluated per region |
| `--assets-ids` | all | restrict atlas objects, e.g. `"1-500,3621-3629"` |
| `--no-shapes` | off | disable shape fitting, rectangles only |
| `--shape-tolerance` | 0.15 | max fraction of a region a fitted shape may miss/overrun (higher = more shapes, less exact) |
| `--max-scale` | 4 | max width/height in blocks per merged object; raise it (e.g. 10) for even fewer objects |
| `--resample` | box | `box` for photos, `nearest` for pixel art |
| `--bg` | auto | background to erase: `auto`, `none`, or `RRGGBB` |
| `--smooth` | 0 | noise-removal passes (try 1-3 on photos; flattens regions so they merge better) |
| `--dither` | off | Floyd-Steinberg dithering: smooth gradients instead of color bands, many more objects |
| `--raw` | off | also write the plain object string as `.txt` |
