# Third-party runtime

Source: [sixtysevenlf/dsh-blender-plugin](https://github.com/sixtysevenlf/dsh-blender-plugin/tree/7eebec7321620d72d9a197c329c0009b6b9bd05a) at `7eebec7321620d72d9a197c329c0009b6b9bd05a`, plugin 3.1.0-alpha.2.1. These are unmodified files from the source repository, accompanied by its root [BSD-3-Clause LICENSE](LICENSE). No upstream `blender/addon` extension code is included here.

| Local | Original | Git object |
| --- | --- | --- |
| `dsh_blender_runtime/` | `blender/python/dsh_blender_runtime/` | tree `7e8d9af00cb307640676b29c17a29f71b8558818` |
| `catalog.json` | `contracts/source/catalog.json` | blob `7f1f61572c1cbf74c61cf0094a63368784258193` |
| `ops.json` | `contracts/derived/ops.json` | blob `01f734b60cf512757fbcc3e42e1123ebc1605997` |
| `LICENSE` | `LICENSE` | blob `cb0933bfda260442b22fa1dc6f2c35ca1b564f36` |

The offline adapter is separate in `../ops/upstream.py`. It does not reproduce the DSH gateway. Running these operations requires trusted arbitrary script access. No endorsement by the upstream project is implied.
