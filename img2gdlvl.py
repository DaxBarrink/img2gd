#!/usr/bin/env python3
"""img2gdlvl - convert an image into a Geometry Dash level (.gdlvl).

Pipeline (tuned for the best visual fidelity per object placed):
  1. Load image as RGBA; alpha < threshold -> empty cell (no object).
  2. Optional background removal (auto-detected corner color, or forced hex color).
  3. Downscale to a block grid: each pixel becomes one 30x30 grid cell.
  4. Color quantization (median cut, no dithering) into N flat palette colors,
     so the level uses N color channels instead of one per pixel.
  5. Optional mode-filter smoothing to kill single-pixel noise.
  6. Largest-rectangle merge: every maximal rectangle of one color becomes a
     SINGLE object (GD 2.2 keys 128/129 = separate X/Y scale), stretched to fit
     exactly. Flat regions cost 1 object instead of w*h blocks - typically a
     5-20x object reduction with a cleaner, non-pixelated look.
  7. Wrap the object string into the official 2.2 container:
     inner string -> gzip -> URL-safe base64 -> k4 of a plist -> gzip -> URL-safe
     base64  ==  .gdlvl  (importable via the editor's built-in import, GD 2.209+).

Default object is 3627 (the 2.2 flat "Square"): borderless, scales cleanly.
Object ID 1 (classic block) also works via --object-id 1.

Output coordinates: block size 30 units, column 0 centered at x=15, the bottom
row rests on the ground (ground line at y=105).

Requires: Pillow  (pip install Pillow)

Usage:
  python img2gdlvl.py input.png [-o output.gdlvl] [--width 150] [--colors 96]
"""

import argparse
import base64
import gzip
import math
import re
import sys
import xml.sax.saxutils as saxutils

from PIL import Image

BLOCK = 30          # GD grid units per cell
GROUND_Y = 105      # world Y of the ground line (first solid row center = GROUND_Y + BLOCK//2)
X0 = 15             # center X of column 0
FIRST_CUSTOM_CHANNEL = 1006  # 1000-1005 are reserved default channels (BG, ground, line, 3DL, obj, obj2)
MAX_OBJECTS_WARN = 60000
DEFAULT_OBJECT = 3627  # 2.2 flat "Square" - borderless, scales cleanly

# ------------------------------------------------------------------
# Object catalog used by the shape-fitting optimizer: the 2.2
# pixel-art tab shapes - flat, borderless, scale cleanly to any size.
# Masks are coverage tests on the unit square (u right, v down).
# Each entry: object id, inside(u, v) test, useful rotations.
# ------------------------------------------------------------------

def _square(u, v):
    return True

def _circle(u, v):
    return (u - 0.5) ** 2 + (v - 0.5) ** 2 <= 0.25

def _ring(u, v):
    r2 = (u - 0.5) ** 2 + (v - 0.5) ** 2
    return 0.09 <= r2 <= 0.25

def _diamond(u, v):
    return abs(u - 0.5) + abs(v - 0.5) <= 0.5

def _triangle(u, v):
    return v >= 2 * abs(u - 0.5)

def _hexagon(u, v):
    if 0.25 <= v <= 0.75:
        return True
    if v < 0.25:
        return abs(u - 0.5) <= 2 * v
    return abs(u - 0.5) <= 2 * (1 - v)

# (object_id, inside test, rotations, max bbox aspect ratio). Shapes that
# still look right when stretched (squares -> rectangles, circles -> ellipses)
# have no cap; everything else is skipped for elongated regions, because a
# stretched/rotated heart or triangle reads as a glitch, not a shape.
SHAPES = {
    "square":        (3627, _square,   (0,), None),
    "circle":        (3621, _circle,   (0,), None),
    "hollow circle": (3622, _ring,     (0,), None),
    "triangle":      (3628, _triangle, (0, 90, 180, 270), 2.5),
    "diamond":       (3624, _diamond,  (0,), 2.0),
    "hexagon":       (3629, _hexagon,  (0, 90), 2.0),
}

MIN_SHAPE_AREA = 12
MIN_ATLAS_AREA = 40  # smaller regions stay on the rect/analytic path         # don't shape-fit tiny regions
MIN_RECT_SAVINGS = 3        # shape must replace at least this many rects
DEFAULT_TOLERANCE = 0.15    # max fraction of cells a shape may miss / overrun
DEFAULT_OUTLINE_THRESHOLD = 75  # RGB distance that counts as a real boundary
FILL_OVERLAP = 1.03         # flat fills grow 3% so hairline seams between
                            # object textures disappear (invisible on flat color)
MAX_HEIGHT_BLOCKS = 86      # GD clips art ~88.5 grid spaces above the ground;
                            # stay safely below


def _rot(u, v, deg):
    if deg == 0:
        return u, v
    if deg == 90:
        return 1 - v, u
    if deg == 180:
        return 1 - u, 1 - v
    return v, 1 - u


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def encode_inner(inner: str) -> str:
    return b64url(gzip.compress(inner.encode("utf-8"), mtime=0))


def build_gdlvl(inner: str, name: str, desc: str, author: str) -> str:
    """Wrap a raw inner level string into the official .gdlvl container."""
    k4 = encode_inner(inner)
    k3 = base64.b64encode(desc.encode("utf-8")).decode("ascii")
    name_esc = saxutils.escape(name)
    author_esc = saxutils.escape(author)
    plist = (
        '<?xml version="1.0"?>'
        '<plist version="1.0" gjver="2.0">'
        "<dict>"
        "<k>kCEK</k><i>4</i>"
        f"<k>k2</k><s>{name_esc}</s>"
        f"<k>k3</k><s>{k3}</s>"
        f"<k>k4</k><s>{k4}</s>"
        f"<k>k5</k><s>{author_esc}</s>"
        "<k>k16</k><i>1</i>"
        "<k>k21</k><i>2</i>"
        "<k>k48</k><i>1260</i>"
        "<k>k50</k><i>45</i>"
        "<k>k80</k><i>22</i>"
        "<k>k101</k><i>0</i>"
        "<k>kI1</k><i>0</i>"
        "<k>kI2</k><i>0</i>"
        "<k>kI3</k><i>1</i>"
        "</dict>"
        "</plist>"
    )
    return b64url(gzip.compress(plist.encode("utf-8"), mtime=0))


def remove_background(img: Image.Image, color, tolerance: int) -> Image.Image:
    """Mark pixels near `color` (r,g,b) as transparent."""
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size
    r0, g0, b0 = color
    t2 = tolerance * tolerance
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            dr, dg, db = r - r0, g - g0, b - b0
            if dr * dr + dg * dg + db * db <= t2:
                px[x, y] = (0, 0, 0, 0)
    return img


def auto_background(img: Image.Image) -> tuple | None:
    """Return the corner color if all four corners roughly agree, else None."""
    w, h = img.size
    pts = [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]
    corners = [img.getpixel(p)[:3] for p in pts]
    base = corners[0]
    for c in corners[1:]:
        if sum((a - b) ** 2 for a, b in zip(base, c)) > 900:
            return None
    return base


def to_grid(img: Image.Image, width: int, resample: int):
    """Downscale to a width-by-height grid; returns (indices, palette, opaque, small_rgb)."""
    w, h = img.size
    height = max(1, round(h * width / w))
    small = img.resize((width, height), resample)
    rgb = small.convert("RGB")
    alpha = small.getchannel("A")

    quant = rgb.quantize(
        colors=args_colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
    )
    palette = quant.getpalette()
    n_colors = len(palette) // 3
    colors = [tuple(palette[i * 3 : i * 3 + 3]) for i in range(n_colors)]

    if args_dither:
        indices = _floyd_steinberg(rgb, colors)
    else:
        indices = list(quant.tobytes())
    opaq = [a >= args_alpha for a in alpha.tobytes()]
    return width, height, indices, colors, opaq, rgb


def _floyd_steinberg(rgb_img, colors):
    """Floyd-Steinberg error diffusion against the median-cut palette.
    Pillow's quantize() silently ignores dithering with MEDIANCUT, so this
    maps every pixel to its nearest palette color by hand while diffusing
    the quantization error to the neighbors. Smooth gradients lose their
    banding - at the cost of rectangle-merge efficiency, so expect many
    more objects."""
    import numpy as np

    pal = np.array(colors, dtype=np.float32)
    work = np.asarray(rgb_img, dtype=np.float32).copy()
    h, w = work.shape[:2]
    indices = [0] * (w * h)
    for y in range(h):
        base = y * w
        for x in range(w):
            old = work[y, x]
            d2 = ((pal - old) ** 2).sum(axis=1)
            i = int(np.argmin(d2))
            indices[base + x] = i
            err = old - pal[i]
            if x + 1 < w:
                work[y, x + 1] += err * (7.0 / 16.0)
            if y + 1 < h:
                if x > 0:
                    work[y + 1, x - 1] += err * (3.0 / 16.0)
                work[y + 1, x] += err * (5.0 / 16.0)
                if x + 1 < w:
                    work[y + 1, x + 1] += err * (1.0 / 16.0)
    return indices


def smooth(indices, width, height, opaq, passes: int):
    """Majority-vote filter: flips cells that disagree with most of their
    neighbors. Removes single-pixel noise, which reads much better in GD and
    visually consolidates regions."""
    for _ in range(passes):
        out = indices[:]
        for y in range(height):
            row = y * width
            for x in range(width):
                i = row + x
                if not opaq[i]:
                    continue
                counts = {}
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < width and 0 <= ny < height:
                            j = ny * width + nx
                            if opaq[j]:
                                c = indices[j]
                                counts[c] = counts.get(c, 0) + 1
                if counts:
                    best, n = max(counts.items(), key=lambda kv: kv[1])
                    if n >= 6 and best != indices[i]:
                        out[i] = best
        indices = out
    return indices


def merge_rectangles(indices, opaq, width, height, max_side):
    """Greedy largest-rectangle decomposition: grows each unvisited same-color
    cell into the widest rectangle, then extends it downward while the whole
    row segment matches. Flat regions become few big rectangles."""
    visited = bytearray(width * height)
    rects = []
    for y in range(height):
        base = y * width
        for x in range(width):
            i = base + x
            if visited[i] or not opaq[i]:
                continue
            color = indices[i]
            w = 1
            while (
                x + w < width
                and not visited[i + w]
                and opaq[i + w]
                and indices[i + w] == color
            ):
                w += 1
            h = 1
            while y + h < height:
                row_base = (y + h) * width
                row_ok = True
                for dx in range(w):
                    j = row_base + x + dx
                    if visited[j] or not opaq[j] or indices[j] != color:
                        row_ok = False
                        break
                if not row_ok:
                    break
                h += 1
            for dy in range(h):
                for dx in range(w):
                    visited[base + dy * width + x + dx] = 1
            if max_side:
                for sy in range(0, h, max_side):
                    hh = min(max_side, h - sy)
                    for sx in range(0, w, max_side):
                        ww = min(max_side, w - sx)
                        rects.append((x + sx, y + sy, ww, hh, color))
            else:
                rects.append((x, y, w, h, color))
    return rects


def fmt_scale(v):
    return str(int(v)) if float(v).is_integer() else f"{v:.4g}"


def find_components(indices, opaq, width, height):
    """4-connected components of same-color opaque cells."""
    labels = [-1] * (width * height)
    comps = []
    for start in range(width * height):
        if labels[start] != -1 or not opaq[start]:
            continue
        color = indices[start]
        labels[start] = len(comps)
        stack = [start]
        cells = []
        minx = miny = 10 ** 9
        maxx = maxy = -1
        while stack:
            i = stack.pop()
            cells.append(i)
            x, y = i % width, i // width
            minx = min(minx, x); maxx = max(maxx, x)
            miny = min(miny, y); maxy = max(maxy, y)
            for n in (i - 1, i + 1, i - width, i + width):
                if 0 <= n < width * height and labels[n] == -1 and opaq[n] and indices[n] == color:
                    labels[n] = len(comps)
                    stack.append(n)
        cellset = set(cells)
        bw, bh = maxx - minx + 1, maxy - miny + 1
        comps.append({
            "color": color, "cells": cellset, "area": len(cells),
            "bx": minx, "by": miny, "bw": bw, "bh": bh,
            "fills_bbox": len(cellset) == bw * bh,
        })
    return comps


def find_regions(indices, colors, opaq, width, height, tol=60):
    """Connected regions of SIMILAR-colored opaque cells (RGB distance <= tol).
    Unlike exact-color components, these stay whole across noisy or gradient
    areas, which is what texture fitting needs."""
    lab = [None] * (width * height)
    regions = []
    for start in range(width * height):
        if lab[start] is not None or not opaq[start]:
            continue
        lab[start] = len(regions)
        stack = [start]
        cells = []
        minx = miny = 10 ** 9
        maxx = maxy = -1
        counts = {}
        while stack:
            i = stack.pop()
            cells.append(i)
            c = indices[i]
            counts[c] = counts.get(c, 0) + 1
            x, y = i % width, i // width
            minx = min(minx, x); maxx = max(maxx, x)
            miny = min(miny, y); maxy = max(maxy, y)
            for n in (i - 1, i + 1, i - width, i + width):
                if 0 <= n < width * height and lab[n] is None and opaq[n]:
                    dr = colors[indices[n]][0] - colors[c][0]
                    dg = colors[indices[n]][1] - colors[c][1]
                    db = colors[indices[n]][2] - colors[c][2]
                    if dr * dr + dg * dg + db * db <= tol * tol:
                        lab[n] = len(regions)
                        stack.append(n)
        cellset = set(cells)
        bw, bh = maxx - minx + 1, maxy - miny + 1
        regions.append({
            "color": max(counts, key=counts.get),
            "cells": cellset, "area": len(cells),
            "bx": minx, "by": miny, "bw": bw, "bh": bh,
            "fills_bbox": len(cellset) == bw * bh,
        })
    return regions


def count_runs(width, comp):
    """Number of horizontal runs among the component's cells per row - a
    cheap proxy for how many rectangles the greedy merge will need."""
    runs = 0
    for y in range(comp["by"], comp["by"] + comp["bh"]):
        prev = False
        for x in range(comp["bx"], comp["bx"] + comp["bw"]):
            cur = (y * width + x) in comp["cells"]
            if cur and not prev:
                runs += 1
            prev = cur
    return runs


def best_shape_for(comp, width, tolerance):
    """Score every catalog shape (with rotations, stretched to the region's
    bounding box) against the region; return the best acceptable one as
    (name, rot, object_id) or None."""
    bx, by, bw, bh = comp["bx"], comp["by"], comp["bw"], comp["bh"]
    comp_local = {(i % width - bx, i // width - by) for i in comp["cells"]}
    area = comp["area"]
    best = None
    bbox_aspect = max(bw, bh) / min(bw, bh)
    for name, (obj_id, inside, rotations, max_aspect) in SHAPES.items():
        if max_aspect is not None and bbox_aspect > max_aspect:
            continue
        for rot in rotations:
            shape_cells = set()
            for iy in range(bh):
                v = (iy + 0.5) / bh
                for ix in range(bw):
                    u = (ix + 0.5) / bw
                    uu, vv = _rot(u, v, rot)
                    if inside(uu, vv):
                        shape_cells.add((ix, iy))
            if not shape_cells:
                continue
            inter = len(shape_cells & comp_local)
            uncovered = (area - inter) / area
            misplaced = (len(shape_cells) - inter) / len(shape_cells)
            if uncovered <= tolerance and misplaced <= tolerance:
                score = uncovered + misplaced
                if best is None or score < best[0]:
                    best = (score, name, rot, obj_id)
    if best is None:
        return None
    return best[1], best[2], best[3]


# ------------------------------------------------------------------
# Texture-atlas support: score the game's REAL object sprites against
# image regions (requires the GD "Resources" folder, which ships with
# the game: *.plist sprite sheets + *.png atlases).
# ------------------------------------------------------------------


def _parse_rect(v):
    if isinstance(v, (list, tuple)):
        return [int(float(x)) for x in v[:4]]
    nums = re.findall(r"-?\d+(?:\.\d+)?", str(v))
    return [int(float(x)) for x in nums[:4]]


def load_atlas(resources_dir, id_filter=None, log=print):
    """Load object sprites from all cocos2d sprite sheets in a Resources
    folder. Returns {object_id: RGBA Image}."""
    import glob
    import os
    import plistlib

    sprites = {}
    for pl in sorted(glob.glob(os.path.join(resources_dir, "*.plist"))):
        png = os.path.splitext(pl)[0] + ".png"
        if not os.path.exists(png):
            continue
        try:
            with open(pl, "rb") as fh:
                data = plistlib.load(fh)
        except Exception as exc:
            log(f"  atlas skip {os.path.basename(pl)}: {exc}")
            continue
        frames = data.get("frames", data) if isinstance(data, dict) else {}
        if not isinstance(frames, dict):
            continue
        try:
            sheet = Image.open(png).convert("RGBA")
        except Exception:
            continue
        found = 0
        for name, info in frames.items():
            m = re.match(r"^(\d+)_.+?\.png$", str(name))
            if not m or not isinstance(info, dict):
                continue
            oid = int(m.group(1))
            if id_filter and oid not in id_filter:
                continue
            rect = info.get("frame", info.get("textureRect"))
            if rect is None:
                continue
            v = _parse_rect(rect)
            if len(v) < 4:
                continue
            x, y, w, h = v
            if w <= 0 or h <= 0:
                continue
            try:
                spr = sheet.crop((x, y, x + w, y + h))
                if info.get("rotated", info.get("textureRotated", False)):
                    spr = spr.transpose(Image.Transpose.ROTATE_90)
            except Exception:
                continue
            prev = sprites.get(oid)
            base_frame = str(name).endswith("_001.png")
            better = prev is None or (
                base_frame and not prev[1]
            ) or (
                base_frame == prev[1]
                and spr.width * spr.height > prev[0].width * prev[0].height
            )
            if better:
                sprites[oid] = (spr, base_frame)
                found += 1
        if found:
            log(f"  {os.path.basename(pl)}: {found} object sprites")
    return {oid: s for oid, (s, _) in sprites.items()}


def parse_id_ranges(spec):
    ids = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            ids.update(range(int(lo), int(hi) + 1))
        elif part:
            ids.add(int(part))
    return ids


def atlas_fit_regions(regions, indices, colors, opaq, width, height, atlas,
                      tolerance, limit, log=print):
    """For each region, score atlas sprites against the region's interior
    cells and keep the sprite that beats a flat fill of the region's mean
    color. Errors are computed at grid-cell resolution (a downscaled thumbnail
    erases exactly the structure that makes textured sprites win) and the
    sprite is fitted with a per-channel gain, which is exactly the freedom the
    game's tint channel gives it in-game. Returns (claimed_cells, placements)
    where each placement carries the fitted tint channel RGB (or None to use
    the sprite as-is)."""
    import numpy as np

    stats = {}
    for oid, spr in atlas.items():
        if spr.width < 2 or spr.height < 2:
            continue
        a = np.asarray(spr, dtype=np.uint8)
        opaque = a[..., 3] >= 100
        frac = float(opaque.mean())
        if frac < 0.05:
            continue
        stats[oid] = (spr.width / spr.height, frac)

    claimed = set()
    placements = []
    n_eval = 0
    for comp in regions:
        if comp["area"] < MIN_ATLAS_AREA or comp["fills_bbox"]:
            continue
        if count_runs(width, comp) < MIN_RECT_SAVINGS:
            continue
        bx, by, bw, bh = comp["bx"], comp["by"], comp["bw"], comp["bh"]
        aspect = bw / bh
        region_frac = comp["area"] / (bw * bh)

        cands = [
            oid for oid, (asp, frac) in stats.items()
            if abs(math.log(asp / aspect)) < 0.3
            and abs(frac - region_frac) < 0.35
        ]
        if not cands:
            continue
        if len(cands) > limit:
            cands = cands[:limit]
        n_eval += len(cands)

        mask = np.zeros((bh, bw), dtype=bool)
        target = np.zeros((bh, bw, 3), dtype=np.float32)
        for y in range(bh):
            row = (by + y) * width
            for x in range(bw):
                i = row + bx + x
                target[y, x] = colors[indices[i]]
                if opaq[i]:
                    mask[y, x] = True
        interior = mask.copy()
        interior[1:, :] &= mask[:-1, :]
        interior[:-1, :] &= mask[1:, :]
        interior[:, 1:] &= mask[:, :-1]
        interior[:, :-1] &= mask[:, 1:]
        if interior.sum() < 4:
            continue
        mean_rgb = target[mask].mean(axis=0)
        rect_err = float(np.abs(target - mean_rgb)[interior].mean())

        best = None
        for oid in cands:
            s = np.asarray(
                atlas[oid].convert("RGBA").resize(
                    (bw, bh), Image.Resampling.BOX
                ),
                dtype=np.float32,
            )
            sup_a = s[..., 3] >= 100
            n_a = int(sup_a.sum())
            if n_a == 0:
                continue
            uncovered = float((mask & ~sup_a).sum()) / float(mask.sum())
            if uncovered > tolerance:
                continue
            misplaced = float((sup_a & ~mask).sum()) / n_a
            if misplaced > tolerance:
                continue
            core = interior & sup_a
            if not core.any():
                continue
            rgb = s[..., :3]
            tint = np.empty_like(rgb)
            gains = []
            for c in range(3):
                denom = float((rgb[..., c][core] ** 2).sum())
                g = float((target[..., c][core] * rgb[..., c][core]).sum() / denom) \
                    if denom > 1e-6 else 1.0
                gains.append(g)
                tint[..., c] = rgb[..., c] * g
            err_tint = float(np.abs(target - tint)[core].mean())
            err_asis = float(np.abs(target - rgb)[core].mean())
            if err_tint <= err_asis:
                err, tinted = err_tint, True
                chan = tuple(min(255, max(0, round(g * 255))) for g in gains)
            else:
                err, tinted, chan = err_asis, False, None
            score = err + 10.0 * (uncovered + misplaced)
            if best is None or score < best[0]:
                best = (score, oid, err, tinted, chan)

        if best is None:
            continue
        score, oid, err, tinted, chan = best
        if score >= rect_err:
            continue
        placements.append({
            "oid": oid, "comp": comp, "tinted": tinted, "channel": chan,
            "err": err, "rect_err": rect_err,
        })
        claimed |= comp["cells"]

    if placements:
        log(
            f"  atlas fit: {len(placements)} regions replaced by textured "
            f"objects ({n_eval} sprite evaluations)"
        )
    return claimed, placements


def find_outline(indices, colors, opaq, width, height, threshold=60):
    """Cells an artist would trace: opaque cells that touch transparency or a
    significantly different color (4-neighborhood; image edges count as
    boundary). The threshold keeps smooth gradients from being traced as a
    stack of bands - only real region boundaries get an outline."""
    t2 = threshold * threshold
    out = set()
    for y in range(height):
        base = y * width
        for x in range(width):
            i = base + x
            if not opaq[i]:
                continue
            if x == 0 or x == width - 1 or y == 0 or y == height - 1:
                out.add(i)
                continue
            cr, cg, cb = colors[indices[i]]
            for n in (i - 1, i + 1, i - width, i + width):
                if not opaq[n]:
                    out.add(i)
                    break
                d = colors[indices[n]]
                dr, dg, db = cr - d[0], cg - d[1], cb - d[2]
                if dr * dr + dg * dg + db * db > t2:
                    out.add(i)
                    break
    return out


def build_inner_string(indices, colors, opaq, width, height, obj_id, channel_start,
                       max_scale, use_shapes, tolerance, atlas=None,
                       atlas_limit=300, outline_mode=False, outline_rgb=None,
                       outline_threshold=DEFAULT_OUTLINE_THRESHOLD):
    used = set(indices)
    channels = []
    seen = {}
    for i, c in enumerate(colors):
        if i in used:  # only emit channels actually used
            ch = channel_start + len(channels)
            seen[i] = ch
            channels.append(f"1_{c[0]}_2_{c[1]}_3_{c[2]}_6_{ch}_7_1_8_1")

    n_shapes = 0
    shape_objects = []
    claimed = set()
    extra_channels = {}
    if use_shapes:
        comps = find_components(indices, opaq, width, height)

        if atlas is not None:
            regions = find_regions(indices, colors, opaq, width, height)
            _, tex = atlas_fit_regions(
                regions, indices, colors, opaq, width, height, atlas,
                tolerance, atlas_limit
            )
            for p in tex:
                comp = p["comp"]
                bx, by, bw, bh = comp["bx"], comp["by"], comp["bw"], comp["bh"]
                gx = bx * BLOCK + (BLOCK // 2) * bw
                gy = GROUND_Y + BLOCK * (height - by) - (BLOCK // 2) * bh
                obj = f"1,{p['oid']},2,{gx},3,{gy}"
                chan = p["channel"]
                if chan is not None:
                    if chan not in extra_channels:
                        extra_channels[chan] = channel_start + len(channels) + len(extra_channels)
                    obj += f",21,{extra_channels[chan]}"
                obj += ",25,-1"
                if bw > 1:
                    obj += f",128,{fmt_scale(bw)}"
                if bh > 1:
                    obj += f",129,{fmt_scale(bh)}"
                shape_objects.append(obj)
                claimed |= comp["cells"]
                n_shapes += 1

        for idx, comp in enumerate(comps):
            if comp["cells"] & claimed:
                continue
            if comp["area"] < MIN_SHAPE_AREA or comp["fills_bbox"]:
                continue
            if count_runs(width, comp) < MIN_RECT_SAVINGS:
                continue
            fit = best_shape_for(comp, width, tolerance)
            if fit is None:
                continue
            name, rot, shape_id = fit
            bx, by, bw, bh = comp["bx"], comp["by"], comp["bw"], comp["bh"]
            gx = bx * BLOCK + (BLOCK // 2) * bw
            gy = GROUND_Y + BLOCK * (height - by) - (BLOCK // 2) * bh
            obj = f"1,{shape_id},2,{gx},3,{gy},21,{seen[comp['color']]},25,-1"
            if rot:
                obj += f",6,{rot}"
            if bw > 1:
                obj += f",128,{fmt_scale(bw)}"
            if bh > 1:
                obj += f",129,{fmt_scale(bh)}"
            shape_objects.append(obj)
            claimed |= comp["cells"]
            n_shapes += 1

    work_opaq = opaq[:]
    for i in claimed:
        work_opaq[i] = False
    outline_cells = set()
    outline_objects = []
    if outline_mode:
        oc = find_outline(indices, colors, opaq, width, height, outline_threshold)
        oc -= claimed  # shapes/atlas sprites already cover their whole region
        for i in oc:
            work_opaq[i] = False
        outline_cells = oc
    rects = merge_rectangles(indices, work_opaq, width, height, max_scale)

    color_str = "|".join(channels)
    parts = [f"kA13,0,kA15,0,kA16,0,kA18,0,kS38,{color_str}"]
    objects = list(shape_objects)
    for (x_img, y_img, w, h, color) in rects:
        ch = seen[color]
        row = height - 1 - y_img - (h - 1)  # top of rect in GD Y-up coords
        gx = x_img * BLOCK + (BLOCK // 2) * w
        gy = GROUND_Y + BLOCK // 2 + row * BLOCK + (BLOCK // 2) * h
        obj = f"1,{obj_id},2,{gx},3,{gy},21,{ch}"
        obj += f",128,{fmt_scale(w * FILL_OVERLAP)}"
        obj += f",129,{fmt_scale(h * FILL_OVERLAP)}"
        objects.append(obj)
    if outline_mode:
        def _ocolor(i):
            if outline_rgb is not None:
                return outline_rgb
            c = colors[indices[i]]
            return tuple(int(v * 0.35) for v in c)

        o_pal = {}
        o_indices = [0] * (width * height)
        o_opaq = [False] * (width * height)
        for i in outline_cells:
            rgb = _ocolor(i)
            if rgb not in o_pal:
                o_pal[rgb] = len(o_pal)
            o_indices[i] = o_pal[rgb]
            o_opaq[i] = True
        o_inv = {v: k for k, v in o_pal.items()}
        for (x, y, w_r, h_r, ci) in merge_rectangles(
                o_indices, o_opaq, width, height, max_scale):
            rgb = o_inv[ci]
            if rgb not in extra_channels:
                extra_channels[rgb] = channel_start + len(channels) + len(extra_channels)
            row = height - 1 - y - (h_r - 1)
            gx = x * BLOCK + (BLOCK // 2) * w_r
            gy = GROUND_Y + BLOCK // 2 + row * BLOCK + (BLOCK // 2) * h_r
            outline_objects.append(
                f"1,{obj_id},2,{gx},3,{gy},21,{extra_channels[rgb]},"
                f"128,{fmt_scale(w_r * FILL_OVERLAP)},129,{fmt_scale(h_r * FILL_OVERLAP)}"
            )
        # outline objects are appended after the fills so they render on top
        objects.extend(outline_objects)
    for rgb, ch in extra_channels.items():
        channels.append(
            f"1_{rgb[0]}_2_{rgb[1]}_3_{rgb[2]}_6_{ch}_7_1_8_1"
        )
    parts.extend(objects)
    return ";".join(parts), len(objects), len(channels), colors, seen, n_shapes


QUALITY_PRESETS = {
    "low":    {"width": 100, "colors": 16,  "smooth": 2, "outline_threshold": 90},
    "medium": {"width": 160, "colors": 32,  "smooth": 2, "outline_threshold": 75},
    "high":   {"width": 220, "colors": 64,  "smooth": 1, "outline_threshold": 75},
    "ultra":  {"width": 280, "colors": 256, "smooth": 0, "outline_threshold": 60},
}


def main():
    global args_colors, args_alpha, args_dither
    p = argparse.ArgumentParser(
        description="Convert an image into a Geometry Dash .gdlvl made of blocks."
    )
    p.add_argument("image", help="input image (png/jpg/webp/...)")
    p.add_argument("-o", "--output", help="output .gdlvl path (default: <image>.gdlvl)")
    p.add_argument(
        "--quality", choices=sorted(QUALITY_PRESETS), metavar="PRESET",
        help="quality preset: low, medium, high or ultra; overrides the stock "
             "defaults of --width/--colors/--smooth/--outline-threshold "
             "(explicit flags still win)",
    )
    p.add_argument("--width", type=int, default=140, help="grid width in blocks (default 140)")
    p.add_argument(
        "--colors", type=int, default=96, help="palette size / color channels (default 96, max 900)"
    )
    p.add_argument("--object-id", type=int, default=DEFAULT_OBJECT,
                   help="object to build with (default 3627 = flat 2.2 Square; 1 = classic block)")
    p.add_argument("--max-scale", type=int, default=4,
                   help="max width/height in blocks per merged object (default 4, editor-safe; raise for fewer objects)")
    p.add_argument("--no-shapes", action="store_true",
                   help="disable shape fitting (squares only)")
    p.add_argument("--shape-tolerance", type=float, default=DEFAULT_TOLERANCE,
                   help="max fraction of a region a fitted shape may miss/overrun (default 0.15; higher = more shapes, less exact)")
    p.add_argument("--assets", metavar="DIR",
                   help="path to the GD 'Resources' folder; scores the game's REAL object sprites against each region (requires numpy)")
    p.add_argument("--assets-limit", type=int, default=300,
                   help="max atlas sprites evaluated per region (default 300)")
    p.add_argument("--assets-ids", metavar="RANGES",
                   help="restrict atlas objects, e.g. '1-500,3621-3629'")
    p.add_argument("--name", default="Image Level", help="level name")
    p.add_argument("--author", default="img2gdlvl", help="creator name")
    p.add_argument("--desc", default="", help="level description")
    p.add_argument(
        "--resample",
        choices=["box", "nearest", "lanczos"],
        default="box",
        help="downscale filter: box = best for photos, nearest = best for pixel art (default box)",
    )
    p.add_argument("--alpha", type=int, default=128, help="alpha threshold for empty cells (default 128)")
    p.add_argument(
        "--bg",
        default="auto",
        help='background color to erase: "auto", "none", or RRGGBB (default auto)',
    )
    p.add_argument("--bg-tolerance", type=int, default=32, help="background match tolerance (default 32)")
    p.add_argument("--smooth", type=int, default=0, help="mode-filter passes to remove noise (default 0)")
    p.add_argument(
        "--channel-start", type=int, default=FIRST_CUSTOM_CHANNEL, help="first custom color channel id"
    )
    p.add_argument(
        "--dither", action="store_true",
        help="Floyd-Steinberg dithering: smooth gradients instead of color bands, at the cost of many more objects"
    )
    p.add_argument(
        "--no-outline", action="store_true",
        help="disable outline tracing: pure pixel-mosaic fill instead (best with --dither for realism)"
    )
    p.add_argument(
        "--outline-color", default="auto",
        help='outline color: "auto" = darkened region color, or RRGGBB (default auto)'
    )
    p.add_argument(
        "--outline-threshold", type=int, default=DEFAULT_OUTLINE_THRESHOLD,
        help="RGB distance between neighbors that triggers an outline; raise it to outline fewer, stronger boundaries (default 75)"
    )
    p.add_argument(
        "--max-height", type=int, default=MAX_HEIGHT_BLOCKS,
        help=f"max art height in blocks; taller art is shrunk to fit under the GD ceiling (default {MAX_HEIGHT_BLOCKS})"
    )
    p.add_argument(
        "--raw", action="store_true", help="also write the raw inner level string next to the .gdlvl"
    )
    args = p.parse_args()

    if args.quality:
        preset = QUALITY_PRESETS[args.quality]
        stock = {
            "width": 140,
            "colors": 96,
            "smooth": 0,
            "outline_threshold": DEFAULT_OUTLINE_THRESHOLD,
        }
        applied = []
        for key, value in preset.items():
            if getattr(args, key) == stock[key]:
                setattr(args, key, value)
                applied.append(f"{key}={value}")
        if applied:
            print(f"--quality {args.quality}: " + ", ".join(applied))

    args_colors = min(args.colors, 900)
    args_alpha = args.alpha
    args_dither = args.dither

    img = Image.open(args.image).convert("RGBA")

    if args.bg != "none":
        if args.bg == "auto":
            bg = auto_background(img)
        else:
            bg = tuple(int(args.bg[i : i + 2], 16) for i in (0, 2, 4))
        if bg is not None:
            img = remove_background(img, bg, args.bg_tolerance)

    resample = {"box": Image.Resampling.BOX, "nearest": Image.Resampling.NEAREST,
                "lanczos": Image.Resampling.LANCZOS}[args.resample]
    width, height, indices, colors, opaq, _small_rgb = to_grid(img, args.width, resample)
    if height > args.max_height:
        new_w = max(1, int(width * args.max_height / height))
        print(
            f"note: art is {height} blocks tall which pokes through the GD ceiling; "
            f"shrinking to {new_w} x {args.max_height} blocks"
        )
        width, height, indices, colors, opaq, _small_rgb = to_grid(img, new_w, resample)

    if args.smooth > 0:
        indices = smooth(indices, width, height, opaq, args.smooth)

    atlas = None
    if args.assets:
        id_filter = parse_id_ranges(args.assets_ids) if args.assets_ids else None
        print(f"loading atlas from {args.assets}")
        atlas = load_atlas(args.assets, id_filter)
        if not atlas:
            print("warning: no object sprites found in atlas folder; continuing without", file=sys.stderr)

    if args.outline_color.lower() == "auto":
        outline_rgb = None
    else:
        oc = args.outline_color.lstrip("#")
        outline_rgb = tuple(int(oc[i : i + 2], 16) for i in (0, 2, 4))

    inner, n_objects, n_channels, colors, seen, n_shapes = build_inner_string(
        indices, colors, opaq, width, height, args.object_id, args.channel_start,
        args.max_scale, not args.no_shapes, args.shape_tolerance,
        atlas=atlas, atlas_limit=args.assets_limit,
        outline_mode=not args.no_outline, outline_rgb=outline_rgb,
        outline_threshold=args.outline_threshold
    )
    n_cells = sum(opaq)

    if n_objects > MAX_OBJECTS_WARN:
        print(f"warning: {n_objects} objects - expect low FPS; lower --width", file=sys.stderr)

    out = args.output or (args.image.rsplit(".", 1)[0] + ".gdlvl")
    with open(out, "w", encoding="utf-8") as f:
        f.write(build_gdlvl(inner, args.name, args.desc, args.author))

    if args.raw:
        with open(out + ".txt", "w", encoding="utf-8") as f:
            f.write(inner)

    aspect_w = width * BLOCK
    aspect_h = height * BLOCK
    print(f"grid      : {width} x {height} blocks  ({aspect_w} x {aspect_h} GD units)")
    print(f"objects   : {n_objects}  ({n_cells} cells merged, {n_cells / max(1, n_objects):.1f} cells/object; {n_shapes} shape-fitted)")
    print(f"channels  : {n_channels} (ids {args.channel_start}..{args.channel_start + n_channels - 1})")
    print(f"written   : {out}")
    print("import    : GD 2.209+ -> editor -> pause menu -> import level, pick this file")


if __name__ == "__main__":
    main()
