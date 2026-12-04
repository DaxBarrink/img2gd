# img2gd

Convert any image into a Geometry Dash level (`.gdlvl`) made out of blocks.

Two ways to use it:

- **In-game mod (recommended):** the `geode-mod/` folder is a [Geode](https://geode-sdk.org) mod - install it and press **Import Image** in the editor to place the art directly into any level. CI builds it on every push (Actions artifacts contain the combined `.geode`).
- **Python tool:** `img2gdlvl.py` generates a `.gdlvl` file from the command line with the full feature set (real sprite fitting, dithering, shape fitting).

## Quality presets (Python tool)

`--quality {low,medium,high,ultra}` applies a tested parameter bundle in one
flag - it overrides the stock defaults of `--width/--colors/--smooth/--outline-threshold`
while any explicit flag still wins:

| Preset | width | colors | smooth | outline threshold | typical objects (GT3 RS) |
|---|---|---|---|---|---|
| `low` | 100 | 16 | 2 | 90 | ~930 |
| `medium` | 160 | 32 | 2 | 75 | ~2.3k |
| `high` | 220 | 64 | 1 | 75 | ~4k |
| `ultra` | 280 | 256 | 0 | 60 | ~7.7k (auto-shrunk under the ceiling) |

```bash
python img2gdlvl.py gt3rs.webp --quality ultra -o gt3rs.gdlvl
```

## Usage

```bash
pip install Pillow numpy
python img2gdlvl.py art.png -o art.gdlvl --name "My Art"
```

Import the generated file in GD 2.209+: **editor -> pause menu -> import level**.

## How it works

1. Rasterizes the image onto the GD block grid (1 pixel = one 30x30-unit cell; `--width` sets resolution in blocks). Art taller than `--max-height` (86 blocks) is automatically shrunk so it stays below the GD ceiling.
2. Quantizes colors into a flat palette (median cut) - each palette color becomes one color channel in the level header, so thousands of blocks share ~N channels instead of unique per-object colors.
3. Optionally removes the background (`--bg auto`) and despeckles noise (`--smooth`).
4. **Outline tracing (default):** like an artist, the converter first traces the outlines - every cell bordering transparency or a significantly different color (`--outline-threshold` controls how different a neighbor must be, so smooth gradients are NOT traced as bands) - then fills the interiors. Outline strokes are merged into rectangles and drawn on top of the fills; outline color defaults to a darkened shade of each region (`--outline-color RRGGBB` for a fixed color, e.g. black).
5. **Texture fitting (real game objects, needs `--assets`):** point `--assets` at your GD `Resources` folder and the converter reads every object sprite sheet (`*.plist` + `*.png`), then scores the game's REAL object sprites against each image region at grid resolution. Each sprite is fitted with a per-channel tint gain - exactly what a GD color channel does in-game - and wins only when it explains the region's pixels better than a flat fill (errors are compared on the region interior, so edge blending doesn't skew the result). The fitted tint is emitted as a dedicated color channel. This can collapse an entire textured area into ONE object: in tests, 1525 objects -> 82.
6. **Shape fitting:** remaining regions are matched against an analytic catalog (Square 3627, Circle 3621, Hollow Circle 3622, Triangle 3628, Diamond 3624, Hexagon 3629 - all flat 2.2 pixel-tab objects, with rotations and per-axis stretch). A shape wins when it covers the region within `--shape-tolerance` AND saves at least 3 rectangles. Shapes that turn ugly when stretched (triangles, diamonds, hexagons) are skipped for elongated regions, so nothing gets emitted as a distorted or rotated blob.
7. **Rectangle merge:** every maximal rectangle of one color becomes a SINGLE object using GD 2.2's separate X/Y scale (object string keys 128/129). Flat fills are grown 3% (`FILL_OVERLAP`) so the hairline seams between object textures disappear.
8. Encodes the official 2.2 container: object string -> gzip -> URL-safe base64 -> `k4` of a plist -> gzip -> URL-safe base64 = `.gdlvl`.

## Tips per style

- **GD art style (default):** outline + flat fills. Use a low palette and a couple of smoothing passes so regions are big and clean: `--width 200 --colors 24 --smooth 2`. Raise `--outline-threshold` (e.g. 100) to outline only strong boundaries.
- **Pixel mosaic / photo realism:** `--no-outline --width 300 --colors 256 --dither` (see Realistic mode below).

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

Maximum fidelity to the source image (disable the outline art style first):

```bash
python img2gdlvl.py photo.png --no-outline --width 300 --colors 256 --dither -o photo.gdlvl
```

- `--width 300` - resolution is the #1 realism lever; 300 blocks wide renders a car photo recognizably (the example GT3 RS needs ~10-11k objects at this size; expect FPS drop in-game on lower-end devices). Heights above 86 blocks are auto-shrunk to stay under the GD ceiling.
- `--colors 256` - more color channels = smoother shading, less posterization
- `--dither` - Floyd-Steinberg error diffusion against the palette; removes the hard color bands on gradients (car paint, sky). Costs ~10% more objects at high resolutions
- Skip `--assets` for realism: real GD sprites replace photo detail with game textures, which is a *style* choice, not fidelity

## Options

| Flag | Default | Description |
|---|---|---|
| `--quality` | off | preset bundle: `low`, `medium`, `high` or `ultra` (see table above) |
| `--width` | 140 | grid width in blocks (higher = more detail, more objects) |
| `--colors` | 96 | palette size / color channels (max 900) |
| `--object-id` | 3627 | object used for rectangular regions (3627 = flat 2.2 Square, 1 = classic block) |
| `--assets` | off | path to the GD `Resources` folder; score the game's real sprites per region |
| `--assets-limit` | 300 | max atlas sprites evaluated per region |
| `--assets-ids` | all | restrict atlas objects, e.g. `"1-500,3621-3629"` |
| `--no-shapes` | off | disable shape fitting, rectangles only |
| `--no-outline` | off | disable outline tracing: pure pixel-mosaic fill (best with `--dither` for realism) |
| `--outline-color` | auto | outline color: `auto` = darkened region color, or `RRGGBB` |
| `--outline-threshold` | 75 | RGB distance between neighbors that triggers an outline; higher = fewer, stronger outlines |
| `--max-height` | 86 | max art height in blocks; taller art is shrunk to fit under the GD ceiling |
| `--shape-tolerance` | 0.15 | max fraction of a region a fitted shape may miss/overrun (higher = more shapes, less exact) |
| `--max-scale` | 4 | max width/height in blocks per merged object; raise it (e.g. 10) for even fewer objects |
| `--resample` | box | `box` for photos, `nearest` for pixel art |
| `--bg` | auto | background to erase: `auto`, `none`, or `RRGGBB` |
| `--smooth` | 0 | noise-removal passes (try 1-3 on photos; flattens regions so they merge better) |
| `--dither` | off | Floyd-Steinberg dithering: smooth gradients instead of color bands, many more objects |
| `--raw` | off | also write the plain object string as `.txt` |
