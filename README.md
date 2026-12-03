# img2gd

Convert any image into a Geometry Dash level (`.gdlvl`) made out of blocks.

## Usage

```bash
pip install Pillow
python img2gdlvl.py art.png -o art.gdlvl --name "My Art"
```

Import the generated file in GD 2.209+: **editor -> pause menu -> import level**.

## How it works

1. Rasterizes the image onto the GD block grid (1 pixel = one 30x30-unit cell; `--width` sets resolution in blocks).
2. Quantizes colors into a flat palette (median cut, no dithering) - each palette color becomes one color channel in the level header, so thousands of blocks share ~N channels instead of unique per-object colors. This keeps the level fast and the file small.
3. Optionally removes the background (`--bg auto`) and despeckles noise (`--smooth`).
4. **Rectangle merge:** every maximal rectangle of one color becomes a SINGLE object using GD 2.2's separate X/Y scale (object string keys 128/129). Flat regions cost 1 object instead of w*h blocks (typically 3-10x fewer objects, and a cleaner non-pixelated look).
5. Emits flat "Square" objects (ID 3627 - borderless, scales cleanly) sitting on the ground.
6. Encodes the official 2.2 container: object string -> gzip -> URL-safe base64 -> `k4` of a plist -> gzip -> URL-safe base64 = `.gdlvl`.

## Options

| Flag | Default | Description |
|---|---|---|
| `--width` | 140 | grid width in blocks (higher = more detail, more objects) |
| `--colors` | 96 | palette size / color channels (max 900) |
| `--object-id` | 3627 | object to build with (3627 = flat 2.2 Square, 1 = classic block) |
| `--max-scale` | 4 | max width/height in blocks per merged object; raise it (e.g. 10) for even fewer objects |
| `--resample` | box | `box` for photos, `nearest` for pixel art |
| `--bg` | auto | background to erase: `auto`, `none`, or `RRGGBB` |
| `--smooth` | 0 | noise-removal passes (try 1-3 on photos; flattens regions so they merge better) |
| `--raw` | off | also write the plain object string as `.txt` |
