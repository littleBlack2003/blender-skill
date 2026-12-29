# Animation and frame batches (V0.7)

The four `animation` operations run in background Blender 4.2 LTS and 5.0. The parent pipeline loads an optional `.blend` or starts empty, runs the steps in order and saves successful scene edits to `model.blend`. No camera, light, Python payload or external asset is required.

## Example: a rotating plate

From the repository root, save this JSON as `plate-motion.json`:

```json
{
  "steps": [
    {"op":"geo_box", "args":{"name":"Plate", "size_mm":[80,40,8], "center_mm":[0,0,0]}},
    {"op":"animate_turntable", "args":{"object":"Plate", "axis":"Z", "degrees":360, "start":1, "end":49}},
    {"op":"animate_report", "args":{"object":"Plate", "frames":[1,13,25,37,49], "expect_motion":true}},
    {"op":"animate_render", "args":{"object":"Plate", "frames":[1,7,13,19,25,31,37,43], "width":320, "height":240}}
  ]
}
```

```sh
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file plate-motion.json --out plate-preview
```

Use a new output directory. To animate an existing object, omit `geo_box`, adjust the object name and pass `--input part.blend`. See `operations.json` for samples and measurements. The last rendered frame omits the repeated end pose for looping. For a silent movie, add `"mp4":true, "fps":8` to the render arguments.

To reproduce the [3-second video](turntable.mp4), use the [drilled plate recipe](../examples/turntable.json) instead. In a copy, replace the `animate_render` arguments with the following, then run `op pipeline` on that copy:

```json
{
  "object": "Plate", "width": 640, "height": 480, "mp4": true, "fps": 16,
  "frames": [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,
             25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48]
}
```

## Motion and checks

All frame numbers are integers from 1 to 9999. Lists of frames and keyframe rows must be strictly increasing. Unknown options and implicit conversions (including booleans as numbers) are rejected. Object names refer to the active scene and view layer.

- **`animate_turntable`** takes `object`, `start < end`, `axis` (`X`, `Y` or `Z`, default `Z`) and nonzero signed `degrees` (default `360`). It keys one Euler channel at its starting value and at that value plus the requested rotation. Linear interpolation, object origin pivot. Use a clear interval: existing intermediate keys are not removed.
- **`animate_keyframes`** accepts `object`, 1–256 `keyframes` and optional `interpolation` (`LINEAR` by default, `CONSTANT` or `BEZIER`). Each row needs `frame` and one or more XYZ triples: `location` in local Blender units (not millimetres), `rotation_degrees` in the object's Euler order, or `scale` as factors. Numeric magnitudes are limited to 1,000,000. Example arguments:

```json
{
  "object":"Plate",
  "keyframes":[
    {"frame":1, "location":[0,0,0], "rotation_degrees":[0,0,0], "scale":[1,1,1]},
    {"frame":25, "location":[0.05,0,0], "rotation_degrees":[0,0,90], "scale":[1,1,2]}
  ]
}
```

Both edits insert or replace the specified channel keys on the assigned action (legacy F-curves in 4.2, action slots in 5.0). They leave the playback range alone. Use editable, single-user actions without object drivers or NLA tracks. Rotation keys require an Euler mode. Constraints, parenting and existing curves can affect evaluated motion.

- **`animate_report`** takes `object`, 2–256 `frames` and optional `expect_motion` (default `true`). Returns evaluated world matrices and positions, sampled path length in Blender units and the largest absolute matrix-entry change between consecutive samples. A change above `0.00001` counts as motion, including rotation or scale. The verdict is `pass` when this matches the expectation, otherwise `fail`. Sample intermediate frames: the endpoints of a full revolution alone can look stationary. This is not a continuous trajectory or mesh deformation test.

## PNG and silent MP4 previews

**`animate_render`** takes 1–64 explicit `frames`, optional `object` to isolate one mesh, and `width` / `height` (default 320 × 240, each 64–1024, at most 16,777,216 pixels across the batch). Outputs are fixed `frame_0001.png`-style RGBA files named by source frame. The result lists filenames and per-frame counts of pixels with at least half opacity. Fewer than four such pixels, no visible faces or an existing destination causes an error. Outputs are staged before exclusive creation; no user-supplied filenames or render scripts are accepted.

**Preview materials only:** snapshots discard source materials, textures and shaders in favor of neutral opaque clay with a transparent background. The original meshes and material assignments are not modified. This is for checking shape, framing and motion, not final material appearance. It uses directly visible, render-enabled meshes with viewport-evaluated modifiers, not separate instances, render-only modifiers, curves or text. Realize or convert those first. Per frame, the preview limits face corners to two million and vertices to two million per mesh.

An isolated studio uses three area lights and CPU Cycles at eight samples with CPU OpenImageDenoise and a fixed seed. One orthographic camera fits the projected face vertices across **all requested frames**, accounting for aspect ratio and leaving a margin. Narrow orientations, long travel or other visible meshes may leave extra space; the camera does not zoom to follow the object. The source camera and render settings are not used. Compositing and sequencing are disabled in the studio, which is removed after rendering. Sampling and rendering restore the source frame and subframe, including on failure.

Optional `mp4` (boolean, default `false`) also produces `animation.mp4` from exactly those PNGs at `fps` (integer 1–60, default 24, only with MP4). Each sample occupies one video frame regardless of gaps in source frame numbers. Requires even dimensions and a trusted local FFmpeg with `libx264` on the host PATH. PNGs are piped directly without shell commands, network inputs or audio. No encoder is required for PNG-only batches.

Run the standalone tests with `python -B tests/test_animation.py -v`. They use temporary directories and factory Blender; the optional movie check also needs `ffprobe`.
