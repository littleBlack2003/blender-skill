# V1.0 · Native modeling showcase

Three original, editable models built from empty scenes. Each [JSON plan](../examples/showcase/) uses 29 geometry steps followed by `mesh_audit`, `assembly_gate` and one `animate_render` frame. No imports, upstream adapter, generated Python, network access or add-ons. Dimensions are in millimeters.

## Run the benchmark

From the repository root with Python 3.10+ and Blender 4.2.23 LTS or 5.0.0, choose a **new** output directory:

```sh
python -B tools/showcase.py --out runs/showcase-01
```

The [runner](../tools/showcase.py) uses the native CLI for every build. Set `BLENDER_BIN` or pass `--blender PATH` if needed. It prints the Blender version, verified interface count, foreground pixels and elapsed time per job. Each subdirectory contains `model.blend`, `frame_0001.png`, `operations.json`, `inspection.json`, `artifacts.json` and local job records. The CLI reopens each saved model for inspection in a fresh process. One further factory-startup Blender process opens the three files **read-only** for visibility and feature checks independent of the construction reports. Look for `Saved-scene probes passed` and exit 0. Earlier outputs may remain on failure.

For just one model, run the plan directly (replace `orbit` with `tideway` or `cove`). This includes the CLI reopen but not the extra probes:

```sh
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file examples/showcase/orbit.json --out runs/orbit-01
```

## [Tideway](../examples/showcase/tideway.json) · Aqueduct maquette

![Two tiers of round arches above projecting pier footings, with a twin-walled water channel](showcase/tideway.jpg)

A 610 mm plinth carries five broad vaults and ten smaller ones at half the pitch. Arrays of transverse cylinders cut the two arcades. Swept archivolts follow both faces of the lower tier. Look along the top for the open channel between the copings.

- **Gate:** great arcade → string course → frieze, including an 8 mm separation between the outer two parts.
- **Reopen:** rays must clear all fifteen openings and hit the crowns, raised lower trim, channel bed and both caps. A no-op cut can retain the correct outside dimensions but cannot pass these probes.

## [Cove](../examples/showcase/cove.json) · Tubular lounge chair

![Lounge chair with continuous bent runners, five reclining upholstered rolls and piped seat](showcase/cove.jpg)

Paired sweeps turn from the arms down to floor runners and back up into the reclined supports. Five individually rounded rolls rise 88 mm and step back 22 mm each. Cross pins, ferrules, four glides and a separate piped seam complete the frame and upholstery.

- **Gate:** front and rear bearers meet the seat pan; the cushion sits on it. The clear span between bearers is 392 mm.
- **Reopen:** measure each roll face, the four clear seams, seat height, piping, arm pads, tubes and glides. A solid slab in place of the rolls fails even at the correct overall height.

## [Orbit](../examples/showcase/orbit.json) · Record player

![Record player with a stepped platter, curved pickup arm, cylindrical counterweight, pitch slider and transport keys](showcase/orbit.jpg)

Four profiled isolators support a three-layer cabinet. Lofted rings model the platter rim, a 300 mm record with exaggerated band relief, label and spindle. A bent arm runs from the counterweight through a stepped pivot to a cartridge and finger lift. The pitch slider rides over a blind slot.

- **Gate:** cabinet → reveal → deck with a 4 mm separation across the reveal. A separate audit checks twelve parts including the pickup and tonearm.
- **Reopen:** compare the slot floor at 74 mm to the deck at 82 mm, then sample the slider, four keys, spindle, label, six record bands, pivot, arm and counterweight.

## Evidence and limits

Blender 5.0.0 reference run. Mesh counts exclude hidden cutters. Faces are polygons, not triangles. Arrays can contain several closed shells in one object. Counts describe this build, not exact cross-version requirements.

| Plan | Visible meshes | Visible faces | Gate pairs resolved | Required interfaces met | Frame |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tideway | 13 | 3,321 | 3/3 | 3/3 | 640 × 448 |
| Cove | 11 | 5,730 | 6/6 | 4/4 | 512 × 576 |
| Orbit | 17 | 6,992 | 3/3 | 3/3 | 640 × 416 |

The JPGs are the actual CPU Cycles clay frames with contrast adjusted and transparency composited over slate, saved without metadata. Colors assigned in the models are not reproduced by the neutral preview. No reference images or JPGs are inputs to modeling or verification.

[Assembly gates](assembly.md) check only the named subassemblies, with no waivers. They do **not** certify the whole scene. Array copies, embedded trim, pins and upholstery are not individually clearance-tested. The 93 saved-scene rays test specific hits (±0.08 mm) or open sight lines, not continuous clearance, load capacity, playback or manufacturability.

Run the [regression](../tests/test_showcase.py) in a temporary directory instead of retaining outputs:

```sh
python -B -m unittest discover -s tests -p test_showcase.py -v
```

It also checks artifact digests, gate coverage, PNG extent and occupancy, reopened topology, detail counts and the gallery files. The three builds plus verification took about 32 seconds on the validation host; CPU render and startup times vary.
