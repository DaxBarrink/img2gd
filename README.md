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
4. Emits one block (object ID 1) per opaque cell, sitting on the ground (bottom row rests on the ground line).
5. Encodes the official 2.2 container: object string -> gzip -> URL-safe base64 -> `k4` of a plist -> gzip -> URL-safe base64 = `.gdlvl`.

## Options

| Flag | Default | Description |
|---|---|---|
| `--width` | 140 | grid width in blocks (higher = more detail, more objects) |
| `--colors` | 96 | palette size / color channels (max 900) |
| `--object-id` | 1 | object to build with |
| `--resample` | box | `box` for photos, `nearest` for pixel art |
| `--bg` | auto | background to erase: `auto`, `none`, or `RRGGBB` |
| `--smooth` | 0 | noise-removal passes |
| `--raw` | off | also write the plain object string as `.txt` |
