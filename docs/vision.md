# Reference image analysis (V0.5)

These five operations run in background Blender with its bundled NumPy. No scene or `.blend` is required. They read PNG/JPG/JPEG files, create no model, and do not save over inputs or change render settings. Use workspace-relative input paths and a **new** output directory. For example, from the repository root:

```sh
python skills/blender-modeling/scripts/blender_cli.py catalog --family vision
python skills/blender-modeling/scripts/blender_cli.py op image_measure --args '{"image":"docs/plate.jpg","a":[10,20],"b":[110,20]}' --out runs/measure
python skills/blender-modeling/scripts/blender_cli.py op image_compare --args-file compare.json --out runs/compare
```

Example `compare.json` for two **already registered** images:

```json
{
  "image": "render.png",
  "reference": "front.png",
  "mode": "alpha",
  "reference_mode": "dark",
  "min_iou": 0.95
}
```

Read `steps[].result` in `operations.json`. Each result includes source `size_px: [width,height]` and a `verdict`. A measurement is `not_evaluated`, not a quality pass. Only an explicit `min_iou` sets an acceptance target. Ambiguous masks produce `degraded`, even when IoU is 1. Review `warnings` and the PNG before proceeding. A degraded or failed step stops the pipeline. `artifact` is a basename inside the job directory. Repeated jobs within a pipeline get `_2`, `_3`, etc. No output paths are accepted in operation arguments.

## Coordinates and scale

Coordinates are `[x,y]` from the top left, right and down positive. Pixel centers run from `[0,0]` to `[width-1,height-1]`. Points may be fractional; RGBA samples use the nearest center (ties right/down). Distances use the original coordinates. Boxes are integer `[left,top,right,bottom]`, **excluding** right and bottom. Nothing is clipped or resized.

- `image_calibrate` — `{"image":"front.png","a":[10,20],"b":[110,20],"known_mm":25}` returns `distance_px: 100` and `mm_per_px: 0.25`. The known length must be positive and the points distinct.
- `image_measure` — `{"image":"front.png","a":[20,20],"b":[20,70],"baseline":[[10,20],[110,20]],"mm_per_px":0.25}` returns endpoint colors, signed `delta_px`, Euclidean `distance_px: 50`, `baseline_px: 100`, `ratio: 0.5` (distance / baseline) and `distance_mm: 12.5`. Omit `b` for a single `a_rgba` sample. `baseline` and `mm_per_px` are independent, optional distance arguments. No scale means **no mm result**.
- `image_crop` — `{"image":"front.png","box":[10,20,110,90]}` writes `image_crop.png` (100 × 70). Add `[10,20]` to crop coordinates to recover source coordinates.

There is no implicit calibration state. Copy the returned scale only to measurements at the same magnification and depth plane. Use square pixels and a perpendicular or rectified view. Perspective, lens distortion, rescaling or an incorrect known length invalidate physical measurements. DPI metadata is not a ruler.

## Silhouettes

`image_profile` — `{"image":"front.png","mode":"auto","samples":9}` writes `image_mask.png` (white foreground). It reports `area_px`, `bbox`, `centroid_px`, an actual foreground `sample_px`, and `rows`/`columns` sampled across the bounds. Set `samples` to 1–128 per axis (default 9; 1 selects the middle). In rows, `at` is y and `span` is `[first_x, last_x+1]`; columns swap axes. `count_px` excludes holes that the outer span includes. Empty regions have null locations.

`image_compare` requires `image` (candidate) and `reference` (target). Match camera, projection, scale, crop, framing and orientation **before** running. Different sizes raise an error; equal sizes do not prove alignment. The operation never registers, shifts or fits the masks.

- IoU = intersection / union. Dice = 2 × intersection / sum of foreground areas. Both are null if either mask is empty. `min_iou` (optional, 0–1 inclusive) passes at or above the specified value only on unambiguous masks.
- `missing` = reference only; `extra` = candidate only. Both include `area_px`, `bbox`, `centroid_px` and `sample_px` (leftmost hit in the first densest row). These summarize all defect pixels together, not individual components.
- `image_diff.png`: **red** missing, **cyan** extra, light gray overlap, dark gray background. The comparison checks occupancy, not texture, color, hidden geometry or real dimensions.

### Mask controls and failure modes

`mode` and integer `threshold` (1–255) apply to both images. Override either with `reference_mode` or `reference_threshold`. Defaults are resolved per image. A pixel enters the mask when its score is **at least** the threshold.

| Mode | Score | Default threshold |
|---|---|---:|
| `auto` | `alpha` if any alpha < 128; otherwise `border` | per resolved mode |
| `alpha` | Alpha byte | 128 |
| `border` | Largest absolute RGB channel difference from the median frame color | 32 |
| `light` | Rounded 0.299R + 0.587G + 0.114B | 128 |
| `dark` | 255 minus that brightness | 128 |

Color modes exclude pixels with alpha < 128. The result records the resolved mode, threshold and, for `border`, background RGB. Empty masks, foreground touching the frame, diffuse alpha (>20% of nonzero alpha between 32 and 224 exclusive), nonuniform border (>5% farther than 16 levels) or threshold sensitivity (±8 levels can affect >5% of the foreground count) degrade the result. Degraded numbers and overlays are diagnostic only. Inspect the mask, isolate the object on a uniform background with a margin or supply clean alpha, then rerun. Shadows, labels, multiple objects and similar colors can still fool these heuristics.

Use trusted images of at most 16,777,216 pixels each. Blender decodes the source; processing uses straight 8-bit RGBA channel values, not a display transform. Crops are new PNGs without metadata; high bit depth is quantized. Prefer lossless PNG for exact edges.

Run the independent Blender-backed tests with `python -B tests/test_vision.py -v`.
