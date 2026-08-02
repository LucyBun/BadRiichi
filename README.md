# BadRiichi

Re-renderer I made as a joke to remake Bad Apple with Mahjong tiles. 

It uses a white tileset from [riichi-mahjong-tiles](https://github.com/fluffystuff/riichi-mahjong-tiles) without darkening by default, tinting or recolouring anything. The back of the tile is removed too.

It works best for high contrast videos but you can get some neat effects with others.

## Preview

| Source | Rendered with mahjong tiles |
| :---: | :---: |
| ![Bad Apple source clip](bad-apple.gif) | ![Rendered mahjong-tile clip](bad-riichi.gif) |

## How it works

1. Each tile PNG is composited onto white and downscaled to a cell, and its mean
   luminance is measured.
2. Tiles are bucketed into brightness bins; a lookup table maps each bin to a set
   of interchangeable tiles so cells of the same brightness can differ visually.
3. Every source frame is converted to greyscale, downscaled to the tile grid, and
   contrast-adjusted. Each grid cell picks a tile from the bin matching its
   brightness, using a fixed per-cell slot so the choice is stable over time.
4. Frames are streamed straight through ffmpeg and the
   original audio is muxed back in.

## Requirements

- Python 3.9+
- [Pillow](https://python-pillow.org/) and [NumPy](https://numpy.org/)
- [ffmpeg](https://ffmpeg.org) (including `ffprobe`) on your `PATH`

## Setup

```sh
pip install pillow numpy
# ffmpeg / ffprobe must be installed separately and on your PATH
```

## Usage

```sh
python bad_riichi.py -i input.mp4 -o output.mp4
```

The output frame rate matches the source by default, and the original audio track
is muxed in automatically.

### Options

| Flag | Default | Description |
| --- | --- | --- |
| `-i, --input` | *(required)* | Source video. |
| `-o, --output` | *(required)* | Output video. |
| `--tiles` | `tiles` | Folder of tile face PNGs. |
| `--detail` | `medium` | Grid density preset: `chunky` 40×23, `medium` 48×27, `fine` 60×34, `ultra` 76×43. |
| `--grid` | *(none)* | Exact tile grid, e.g. `52x29`; overrides `--detail`. |
| `--cell` | `42x56` | Tile pixel size (keep roughly 3:4). |
| `--contrast` | `1.7` | `>1` pushes the silhouette darker and denser. |
| `--fps` | *source* | Output frame rate; defaults to matching the source. |
| `--nslots` | `12` | Tile variety per brightness bin. |
| `--nbins` | `18` | Number of brightness bins. |
| `--shades` | `1.0` | Tile brightness levels. `1.0` is natural; add lower values (e.g. `0.4,0.7,1.0`) to reintroduce artificially darkened tiles for much higher contrast (no longer strictly authentic). |
| `--crf` | `21` | x264 quality (lower = better and larger). |
| `--seed` | `7` | Random seed for tile assignment. |
| `--no-audio` | *(none)* | Skip the audio track. |

### Examples

```sh
# Bigger, chunkier tiles, most obviously "made of mahjong tiles"
python bad_riichi.py -i input.mp4 -o out.mp4 --detail chunky --cell 54x72

# Push the silhouette as dark as the natural palette allows
python bad_riichi.py -i input.mp4 -o out.mp4 --contrast 2.1

# Trade authenticity for contrast by adding darkened tile shades
python bad_riichi.py -i input.mp4 -o out.mp4 --shades 0.4,0.7,1.0
```

## Tile credits

Tile face artwork by **FluffyStuff**, from
[riichi-mahjong-tiles](https://github.com/fluffystuff/riichi-mahjong-tiles),
released under CC0 / public domain. The set is bundled in `tiles/`, with the tile
**back** image removed; only tile faces are used by this renderer.

## License

The tile artwork is CC0 (see above). Unless noted otherwise, the code in this
repository is released under the MIT License.
