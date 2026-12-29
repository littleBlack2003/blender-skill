"""Read-only assembly checks on evaluated, named mesh objects at the current frame."""

from collections import Counter
from itertools import combinations
import math
from pathlib import Path
from typing import NamedTuple

import bmesh
import bpy
from mathutils.bvhtree import BVHTree
import numpy as np


SPECS = {
    'assembly_scan': {
        'summary': 'Check scoped meshes and classify every unordered component pair in millimetres.',
        'example': {'objects': ['Base', 'Cap'], 'tolerance_mm': 0.05}, 'mutates': False,
    },
    'assembly_gate': {
        'summary': 'Check expected interfaces, interference and reachability via expected contacts.',
        'example': {'objects': ['Base', 'Cap'], 'root': 'Base',
                    'expected': [{'a': 'Base', 'b': 'Cap', 'kind': 'contact'}]}, 'mutates': False,
    },
    'mesh_audit': {
        'summary': 'Check component solid topology and optional world-axis dimensions in millimetres.',
        'example': {'objects': ['Base'], 'sizes_mm': {'Base': [100, 60, 10]}}, 'mutates': False,
    },
}

MAX_OBJECTS = 32
MAX_ELEMENTS = 100_000
MAX_EDGE_PAIRS = 100_000
MAX_PROJECTIONS = 4_000_000


class _Solid(NamedTuple):
    points: np.ndarray
    triangles: np.ndarray
    normals: np.ndarray
    eps: float


def _mm(x):
    if type(x) not in (int, float) or not 0 <= x <= 1e12:
        raise ValueError('Expected a finite nonnegative mm value up to 1e12')
    return x


def _inputs(op, args, scene):
    fields = {'objects', 'sizes_mm', 'size_tolerance_mm'}
    if op != 'mesh_audit':
        fields.update(('expected', 'root', 'tolerance_mm'))
    if op not in SPECS or not isinstance(args, dict) or args.keys() - fields:
        raise ValueError('Unknown operation or arguments')
    names = args['objects'] if 'objects' in args else sorted(o.name for o in scene.objects if o.type == 'MESH')
    if (not isinstance(names, list) or len(names) > MAX_OBJECTS or
            any(not isinstance(n, str) or not n.isprintable() or not n.strip() for n in names) or
            len(set(names)) != len(names)):
        raise ValueError(f'objects must list at most {MAX_OBJECTS} unique mesh names')
    sizes = args.get('sizes_mm', {})
    if not isinstance(sizes, dict) or sizes.keys() - set(names):
        raise ValueError('sizes_mm must map scoped names to XYZ dimensions')
    for xyz in sizes.values():
        if not isinstance(xyz, list) or len(xyz) != 3 or not all(_mm(x) > 0 for x in xyz):
            raise ValueError('Expected three positive dimensions in mm')
    root = args.get('root')
    expected = args.get('expected', [])
    if not isinstance(expected, list) or ('root' in args and root not in names):
        raise ValueError('Expected an interface list and a scoped root')
    if op == 'assembly_gate' and (not root or not expected):
        raise ValueError('assembly_gate requires root and nonempty expected')
    rules = {}
    for rule in expected:
        if not isinstance(rule, dict) or not {'a', 'b'} <= rule.keys():
            raise ValueError('Each interface needs a and b')
        a, b, kind = rule['a'], rule['b'], rule.get('kind', 'contact')
        if a not in names or b not in names or a == b or kind not in ('contact', 'gap', 'allowed'):
            raise ValueError('Expected different scoped names and kind contact, gap or allowed')
        key = frozenset((a, b))
        keys = {'a', 'b', 'kind'}
        if kind == 'gap':
            keys.update(('min_mm', 'max_mm'))
            if _mm(rule.get('min_mm', 0)) > _mm(rule.get('max_mm', 1e12)):
                raise ValueError('Reversed gap range')
        if key in rules or rule.keys() - keys:
            raise ValueError('Duplicate pair or unknown interface fields')
        rules[key] = dict(rule, kind=kind)
    return names, sizes, root, rules, _mm(args.get('tolerance_mm', 0.05)), _mm(args.get('size_tolerance_mm', 0.05))


def _topology(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        unseen = set(bm.verts)
        islands = 0
        while unseen:
            islands += 1
            todo = [unseen.pop()]
            while todo:
                v = todo.pop()
                for e in v.link_edges:
                    other = e.other_vert(v)
                    if other in unseen:
                        unseen.remove(other)
                        todo.append(other)
        return dict(islands=islands, nonmanifold_vertices=sum(not v.is_manifold for v in bm.verts),
                    nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
                    winding_errors=sum(e.is_manifold and not e.is_contiguous for e in bm.edges))
    finally:
        bm.free()


def _component(obj, mm, row, target, tol):
    mesh = obj.data
    row.update(vertices=len(mesh.vertices), edges=len(mesh.edges), faces=len(mesh.polygons),
               triangles=len(mesh.loops) - 2 * len(mesh.polygons))
    if max(row['vertices'], row['edges'], row['triangles']) > MAX_ELEMENTS:
        row.update(verdict='degraded', reason='mesh element limit')
        return None
    if not row['triangles']:
        row.update(verdict='fail', reason='no triangles')
        return None
    matrix = np.array(obj.matrix_world, dtype=float)
    points = (np.array([tuple(v.co) for v in mesh.vertices]) @ matrix[:3, :3].T + matrix[:3, 3]) * mm
    if not np.isfinite(points).all() or np.abs(points).max() > 1e12:
        row.update(verdict='degraded', reason='invalid or out-of-range coordinates')
        return None
    dims = np.ptp(points, axis=0)
    row.update(dimensions_mm=dims.tolist(), verdict='pass')
    # Blender stores positions and transforms in single precision. Cap the
    # roundoff allowance so a large part cannot hide substantial penetration.
    noise = np.clip(dims * 2e-7, 1e-7, 0.001)
    eps = row['epsilon_mm'] = float(noise.max())
    if target:
        ok = bool(np.all(np.abs(dims - target) <= tol + noise))
        row.update(expected_mm=target, size_ok=ok)
        if not ok:
            row['verdict'] = 'fail'
    tri = np.array([tuple(t.vertices) for t in mesh.loop_triangles])
    p, q, r = points[tri].transpose(1, 0, 2)
    normals = np.cross(q - p, r - p)
    areas = np.linalg.norm(normals, axis=1)
    health = row['mesh'] = _topology(mesh)
    health['degenerate_triangles'] = int(np.count_nonzero(areas <= eps**2))
    volume = float(np.sum((p - points[0]) * normals) / 6)
    row['volume_mm3'] = abs(volume)
    health['inverted'] = bool(volume * np.linalg.det(matrix[:3, :3]) < 0)
    if (health['islands'] != 1 or any(v for k, v in health.items() if k != 'islands') or
            abs(volume) <= eps**3):
        row.update(verdict='fail', reason='not a single consistently wound closed solid')
        return None
    return _Solid(points, tri, normals / areas[:, None] * np.sign(volume), eps)


def _edges(tri):
    # Include tessellation diagonals, also for non-planar Blender polygons.
    return np.unique(np.sort(tri[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)), axis=0)


def _distance(a, b, ea, eb):
    # Disjoint triangles: closest features are vertex-face or interior edge-edge.
    best = math.inf
    for (vertices, faces, _, _), other in ((a, b), (b, a)):
        origin = vertices[0]
        tree = BVHTree.FromPolygons((vertices - origin).tolist(), faces.tolist(), all_triangles=True)
        for query in other.points - origin:
            distance = tree.find_nearest(tuple(query))[3]
            if distance is None or not math.isfinite(distance):
                return None
            best = min(best, distance)
    p, p1 = a.points[ea].transpose(1, 0, 2)
    q, q1 = b.points[eb].transpose(1, 0, 2)
    u, v = p1 - p, q1 - q
    delta = q - p[:, None, :]
    cross = np.cross(u[:, None, :], v)

    def dot(x):
        return np.sum(x * cross, axis=-1)

    length2 = dot(cross)
    s, t = dot(np.cross(delta, v)), dot(np.cross(delta, u[:, None, :]))
    inside = (s > 0) & (s < length2) & (t > 0) & (t < length2)
    if inside.any():
        best = min(best, np.min(np.abs(dot(delta)[inside]) / np.sqrt(length2[inside])))
    return float(best)


def _pair(a, b, tol, rule):
    if a is None or b is None:
        return dict(relation='unresolved', reason='unavailable solid')
    x, y = a.points, b.points
    eps = max(a.eps, b.eps)
    delta = np.maximum(x.min(0) - y.max(0), y.min(0) - x.max(0))
    lower = float(np.linalg.norm(np.maximum(delta, 0)))

    # AABB distance is only a lower bound. Never use box overlap to infer contact.
    def limited(reason):
        if lower > tol + eps and not {'min_mm', 'max_mm'}.intersection(rule):
            return dict(relation='gap', lower_bound_mm=lower)
        return dict(relation='unresolved', reason=reason)

    # Each edge belongs to two triangles on a closed manifold.
    if (3 * len(a.triangles) // 2) * (3 * len(b.triangles) // 2) > MAX_EDGE_PAIRS:
        return limited('edge pair limit')
    ea, eb = _edges(a.triangles), _edges(b.triangles)
    if lower <= eps:
        # Complete separating-axis test for two convex polyhedra, including
        # face-aligned penetrations for which surface intersection is ambiguous.
        u, v = x[ea[:, 1]] - x[ea[:, 0]], y[eb[:, 1]] - y[eb[:, 0]]
        cross = np.cross(u[:, None, :], v).reshape(-1, 3)
        lengths = np.linalg.norm(cross, axis=1)
        valid = lengths > 0
        axes = np.vstack((a.normals, b.normals, cross[valid] / lengths[valid, None]))
        axes = np.unique(axes.round(12), axis=0)
        if len(axes) * (len(x) + len(y)) > MAX_PROJECTIONS:
            return limited('projection limit')
        px, py = (x - x[0]) @ axes.T, (y - x[0]) @ axes.T
        xl, xh, yl, yh = px.min(0), px.max(0), py.min(0), py.max(0)
        sep = float(max((xl - yh).max(), (yl - xh).max()))
        if sep < -eps:
            for points, tri, normals, noise in (a, b):
                local = points - points[0]
                if len(points) * len(tri) > MAX_PROJECTIONS:
                    return limited('convexity limit')
                support = (local @ normals.T).max(0)
                if np.any(support - (local[tri[:, 0]] * normals).sum(1) > noise):
                    return limited('non-convex overlap')
            if np.all((xl < yl - eps) & (xh > yh + eps)):
                return dict(relation='contained', container='a', penetration_mm=-sep)
            if np.all((yl < xl - eps) & (yh > xh + eps)):
                return dict(relation='contained', container='b', penetration_mm=-sep)
            return dict(relation='clash', penetration_mm=-sep)
    # Even with a common supporting plane, concave faces need not meet.
    distance = _distance(a, b, ea, eb)
    if distance is None:
        return limited('BVH query failed')
    distance = max(lower, distance)
    return dict(relation='contact' if distance <= tol + eps else 'gap', distance_mm=distance)


def run(op: str, args: dict, out: Path) -> dict:
    scene = bpy.context.scene
    names, sizes, root, rules, tol, size_tol = _inputs(op, args, scene)
    mm = scene.unit_settings.scale_length * 1000
    graph = bpy.context.evaluated_depsgraph_get()
    components, solids, pairs = [], {}, []
    report = dict(components=components, pairs=pairs, mm_per_unit=mm, size_tolerance_mm=size_tol,
                  limitations=['Evaluated named meshes only; no generated instances or self-intersection test.',
                               'Overlapping non-convex solids and over-budget geometry may be unresolved.'])
    for name in names:
        row = dict(name=name)
        components.append(row)
        obj = graph.objects.get(name)
        if obj is None or obj.type != 'MESH' or not obj.is_evaluated:
            row.update(verdict='degraded', reason='mesh absent from evaluated view layer')
            continue
        solids[name] = _component(obj, mm, row, sizes.get(name), size_tol)
    failed = any(c['verdict'] == 'fail' for c in components)
    incomplete = not names or any(c['verdict'] == 'degraded' for c in components)
    links = {n: set() for n in names}
    if op != 'mesh_audit':
        report['tolerance_mm'] = tol
        if len(names) < 2:
            report['reason'] = 'pair checks require at least two components'
            incomplete = True
        for a, b in combinations(names, 2):
            rule = rules.get(frozenset((a, b)), {})
            pair = _pair(solids.get(a), solids.get(b), tol, rule)
            pairs.append(pair)
            pair.update(a=a, b=b)
            kind, actual = rule.get('kind'), pair['relation']
            if rule:
                pair['expected'] = rule
            if actual == 'unresolved':
                incomplete = True
                pair['ok'] = None
                continue
            if kind == 'allowed':
                pair.update(relation='allowed', measured=actual, ok=True)
            elif kind == 'gap':
                d = pair.get('distance_mm', pair.get('lower_bound_mm'))
                eps = max(solids[a].eps, solids[b].eps)
                pair['ok'] = (actual == 'gap' and
                              rule.get('min_mm', 0) - eps <= d <= rule.get('max_mm', math.inf) + eps)
            elif kind == 'contact':
                pair['ok'] = actual == 'contact'
                if pair['ok']:
                    links[a].add(b)
                    links[b].add(a)
            else:
                pair['ok'] = actual in ('contact', 'gap')
            failed |= not pair['ok']
    elif not names:
        report['reason'] = 'no scoped components'
    if root:
        reached = {root}
        stack = [root]
        while stack:
            new = links[stack.pop()] - reached
            reached.update(new)
            stack.extend(new)
        missing = sorted(set(names) - reached)
        report['connectivity'] = dict(root=root, reachable=sorted(reached), unreachable=missing)
        if missing and not incomplete:
            failed = True
    counts = Counter(p['relation'] for p in pairs)
    report['counts'] = dict(counts)
    expected = [p for p in pairs if 'expected' in p]
    report['coverage'] = dict(
        components=len(names), checked_components=sum(c['verdict'] != 'degraded' for c in components),
        sizes=len(sizes), checked_sizes=sum('size_ok' in c for c in components),
        pairs=len(pairs), resolved_pairs=len(pairs) - counts['unresolved'], unresolved_pairs=counts['unresolved'],
        expected=len(rules), checked_expected=sum(p['ok'] is not None for p in expected),
        met_expected=sum(p['ok'] is True for p in expected))
    report['verdict'] = 'fail' if failed else 'degraded' if incomplete else 'pass'
    return report
