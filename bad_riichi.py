#!/usr/bin/env python3
"""riichi mahjong tile mosaic renderer."""
import argparse
import glob
import os
import subprocess
import sys
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

PRESETS = {
    "chunky": (40, 23),
    "medium": (48, 27),
    "fine": (60, 34),
    "ultra": (76, 43),
}


@dataclass(frozen=True)
class Geometry:
    """Tile grid, cell size, source dimensions, and frame rate."""
    grid_w: int
    grid_h: int
    cell_w: int
    cell_h: int
    src_w: int
    src_h: int
    fps: float

    @property
    def out_w(self):
        """Output width in pixels, rounded up to an even value for h264."""
        width = self.grid_w * self.cell_w
        return width + width % 2

    @property
    def out_h(self):
        """Output height in pixels, rounded up to an even value for h264."""
        height = self.grid_h * self.cell_h
        return height + height % 2


@dataclass(eq=False)
class Tiles:
    """Rendered tile bank, brightness lookup table, and per-cell slot map."""
    bank: np.ndarray
    lut: np.ndarray
    slots: np.ndarray


def mean_luminance(arr):
    """Mean perceptual luminance (ITU-R 601) of an RGB array."""
    red, green, blue = arr[..., 0], arr[..., 1], arr[..., 2]
    return float((0.299 * red + 0.587 * green + 0.114 * blue).mean())


def load_tile(path, shade, cell_w, cell_h):
    """Load a tile PNG onto white, scale it, and apply a shade factor."""
    img = Image.open(path).convert("RGBA")
    background = Image.new("RGBA", img.size, (255, 255, 255, 255))
    img = Image.alpha_composite(background, img).convert("RGB")
    img = img.resize((cell_w, cell_h), Image.Resampling.LANCZOS)
    shaded = np.asarray(img).astype(np.float32) * shade
    return np.clip(shaded, 0, 255).astype(np.uint8)


def build_lut(luminances, nbins, nslots, seed):
    """Map each brightness bin to a set of tile indices."""
    bin_edges = np.linspace(luminances.min(), luminances.max(), nbins + 1)
    rng = np.random.default_rng(seed)
    lut = np.zeros((nbins, nslots), dtype=np.int32)
    for bin_i in range(nbins):
        lo, hi = bin_edges[bin_i], bin_edges[bin_i + 1]
        in_bin = np.where((luminances >= lo) & (luminances <= hi))[0]
        if len(in_bin) == 0:
            nearest = np.argmin(np.abs(luminances - 0.5 * (lo + hi)))
            in_bin = np.array([int(nearest)])
        lut[bin_i] = rng.choice(in_bin, size=nslots, replace=True)
    return lut


def build_tiles(args, geom, shades):
    """Build the tile bank, brightness LUT, and per-cell slot map."""
    tile_paths = sorted(glob.glob(os.path.join(args.tiles, "*.png")))
    if not tile_paths:
        sys.exit(f"No tile PNGs found in {args.tiles!r}")

    images, luminances = [], []
    for path in tile_paths:
        for shade in shades:
            tile = load_tile(path, shade, geom.cell_w, geom.cell_h)
            images.append(tile)
            luminances.append(mean_luminance(tile))

    bank = np.stack(images)
    lut = build_lut(np.array(luminances), args.nbins, args.nslots, args.seed)
    slot_rng = np.random.default_rng(args.seed + 1)
    slots = slot_rng.integers(0, args.nslots, size=(geom.grid_h, geom.grid_w))
    return Tiles(bank, lut, slots)


def parse_fps(rate):
    """Parse an ffprobe frame-rate string ("num/den" or a plain float)."""
    try:
        num, den = rate.split("/")
        return float(num) / float(den)
    except (ValueError, ZeroDivisionError):
        try:
            return float(rate)
        except ValueError:
            return 0.0


def probe_source(input_path):
    """Return (width, height, frame_rate_string) for a video via ffprobe."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,avg_frame_rate",
         "-of", "csv=p=0:s=x", input_path],
        capture_output=True, text=True, check=False)
    if probe.returncode != 0:
        sys.exit(
            f"ffprobe failed on {input_path!r} "
            f"(is it installed and the file valid?):\n"
            f"{probe.stderr.strip()}")
    try:
        width, height, rate = probe.stdout.strip().split("x")
        return int(width), int(height), rate
    except ValueError:
        sys.exit(
            f"Could not parse video stream info from {input_path!r}:\n"
            f"{probe.stdout.strip()!r}")


def compute_geometry(args, src_w, src_h, fps):
    """Derive the tile grid, cell size, and even output dimensions."""
    grid_w, grid_h = PRESETS[args.detail]
    if args.grid:
        grid_w, grid_h = (int(x) for x in args.grid.lower().split("x"))
    cell_w, cell_h = (int(x) for x in args.cell.lower().split("x"))
    return Geometry(grid_w, grid_h, cell_w, cell_h, src_w, src_h, fps)


def build_encode_cmd(args, geom):
    """Build the ffmpeg command that encodes raw RGB frames to a file."""
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{geom.out_w}x{geom.out_h}", "-r", str(geom.fps), "-i", "-"]
    if not args.no_audio:
        cmd += ["-i", args.input, "-map", "0:v", "-map", "1:a?",
                "-c:a", "aac", "-b:a", "160k", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-crf", str(args.crf), "-preset", "medium", args.output]
    return cmd


def tile_frame(raw, args, tiles, geom):
    """Convert one raw RGB source frame into a tiled mosaic frame."""
    frame = np.frombuffer(raw, np.uint8).reshape(geom.src_h, geom.src_w, 3)
    small = Image.fromarray(frame).convert("L")
    small = small.resize((geom.grid_w, geom.grid_h), Image.Resampling.LANCZOS)
    brightness = np.asarray(small).astype(np.float32) / 255.0
    if args.contrast != 1.0:
        brightness = np.clip(
            (brightness - 0.5) * args.contrast + 0.5, 0.0, 1.0)
    bin_index = np.round(brightness * (args.nbins - 1)).astype(int)
    bin_index = np.clip(bin_index, 0, args.nbins - 1)

    cells = tiles.bank[tiles.lut[bin_index, tiles.slots]]
    rows = cells.transpose(0, 2, 1, 3, 4)
    mosaic = rows.reshape(geom.grid_h * geom.cell_h,
                          geom.grid_w * geom.cell_w, 3)
    if mosaic.shape[0] != geom.out_h or mosaic.shape[1] != geom.out_w:
        pad = ((0, geom.out_h - mosaic.shape[0]),
               (0, geom.out_w - mosaic.shape[1]), (0, 0))
        mosaic = np.pad(mosaic, pad)
    return mosaic


def render(args, tiles, geom):
    """Stream frames from the source, tile each, and encode them."""
    decode_cmd = ["ffmpeg", "-v", "error", "-i", args.input,
                  "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    encode_cmd = build_encode_cmd(args, geom)
    frame_bytes = geom.src_w * geom.src_h * 3
    frame_count = 0
    start_time = time.time()

    with subprocess.Popen(decode_cmd, stdout=subprocess.PIPE) as decoder, \
         subprocess.Popen(encode_cmd, stdin=subprocess.PIPE) as encoder:
        while True:
            raw = decoder.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            mosaic = tile_frame(raw, args, tiles, geom)
            encoder.stdin.write(mosaic.tobytes())
            frame_count += 1
            if frame_count % 300 == 0:
                elapsed = time.time() - start_time
                print(f"  {frame_count} frames "
                      f"({frame_count / elapsed:.1f} fps)", flush=True)
        encoder.stdin.close()

    elapsed = time.time() - start_time
    print(f"done: {frame_count} frames in {elapsed:.1f}s -> {args.output}",
          flush=True)


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Render a video as a riichi mahjong tile mosaic.")
    parser.add_argument("-i", "--input", required=True)
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--tiles", default="tiles",
                        help="folder of tile face PNGs")
    parser.add_argument("--detail", choices=PRESETS, default="medium")
    parser.add_argument(
        "--grid", help="override preset, e.g. 100x56 (WxH tiles)")
    parser.add_argument("--cell", default="42x56",
                        help="tile pixel size WxH (keep 3:4)")
    parser.add_argument("--fps", type=float, default=None,
                        help="output frame rate (default: match source)")
    parser.add_argument("--contrast", type=float, default=1.7,
                        help=">1 crisps flats")
    parser.add_argument(
        "--shades", default="1.0",
        help="tile brightness levels; 1.0 = natural. Add lower "
        "values (e.g. 0.4,0.7,1.0) to bring back shaded darker tiles")
    parser.add_argument("--nbins", type=int, default=18)
    parser.add_argument("--nslots", type=int, default=12,
                        help="tile variety per brightness bin")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--crf", type=int, default=21,
                        help="x264 quality (lower=better/bigger)")
    parser.add_argument("--no-audio", action="store_true")
    return parser.parse_args()


def main():
    """Render a video as a riichi mahjong tile mosaic."""
    args = parse_args()
    shades = [float(s) for s in args.shades.split(",")]

    src_w, src_h, src_rate = probe_source(args.input)
    fps = args.fps if args.fps is not None else parse_fps(src_rate)
    if not fps or fps <= 0:
        print(f"warning: could not read source fps ({src_rate!r}); using 30",
              flush=True)
        fps = 30.0

    geom = compute_geometry(args, src_w, src_h, fps)
    tiles = build_tiles(args, geom, shades)

    print(f"grid {geom.grid_w}x{geom.grid_h} | "
          f"cell {geom.cell_w}x{geom.cell_h} | "
          f"output {geom.out_w}x{geom.out_h} @ {geom.fps:g}fps | "
          f"bank {tiles.bank.shape[0]} cells", flush=True)

    render(args, tiles, geom)


if __name__ == "__main__":
    main()
