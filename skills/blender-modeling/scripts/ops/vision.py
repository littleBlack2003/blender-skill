"""Read-only reference image operations. Arrays are top-down, straight RGBA8."""

import math
from pathlib import Path
import struct
import zlib

import bpy
import numpy as np


SPECS = {
    'image_calibrate': {
        'summary': 'Derive a pixel scale from two points and their known distance in mm.',
        'example': {'image': 'front.png', 'a': [10, 20], 'b': [110, 20], 'known_mm': 25},
        'mutates': False, 'inputs': {'image': ['.png', '.jpg', '.jpeg']},
    },
    'image_measure': {
        'summary': 'Sample points and measure distance, optionally relative to a baseline or calibrated scale.',
        'example': {'image': 'front.png', 'a': [20, 20], 'b': [20, 70],
                    'baseline': [[10, 20], [110, 20]]},
        'mutates': False, 'inputs': {'image': ['.png', '.jpg', '.jpeg']},
    },
    'image_crop': {
        'summary': 'Crop a top-left, half-open pixel box to a new PNG.',
        'example': {'image': 'front.png', 'box': [10, 20, 110, 90]},
        'mutates': False, 'inputs': {'image': ['.png', '.jpg', '.jpeg']},
    },
    'image_profile': {
        'summary': 'Extract a silhouette mask, bounds and sampled horizontal and vertical spans.',
        'example': {'image': 'front.png', 'mode': 'auto', 'samples': 9},
        'mutates': False, 'inputs': {'image': ['.png', '.jpg', '.jpeg']},
    },
    'image_compare': {
        'summary': 'Compare registered same-view silhouettes and locate missing and extra pixels.',
        'example': {'image': 'render.png', 'reference': 'front.png', 'mode': 'auto'},
        'mutates': False, 'inputs': {'image': ['.png', '.jpg', '.jpeg'],
                                    'reference': ['.png', '.jpg', '.jpeg']},
    },
}


def _load(path):
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError('Expected an absolute image path')
    # Use a private datablock even when the source is already used by a material.
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size
        if img.file_format not in ('PNG', 'JPEG') or not 0 < w * h <= 4096 ** 2:
            raise ValueError('Expected a readable PNG/JPEG of at most 16,777,216 pixels')
        img.alpha_mode = 'CHANNEL_PACKED'
        img.colorspace_settings.name = 'Non-Color'
        pixels = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(pixels)
        pixels *= 255
        np.rint(pixels, out=pixels)
        return pixels.reshape(h, w, 4)[::-1].astype(np.uint8)
    finally:
        bpy.data.images.remove(img)


def _png(out, stem, pixels):
    """Encode unfiltered rows without changing render settings or using Blender save paths."""
    def chunk(tag, data):
        stream.write(struct.pack('>I', len(data)))
        stream.write(tag)
        stream.write(data)
        stream.write(struct.pack('>I', zlib.crc32(data, zlib.crc32(tag))))

    h, w, channels = pixels.shape
    color = {1: 0, 3: 2, 4: 6}[channels]
    rows = np.zeros((h, 1 + w * channels), dtype=np.uint8)
    rows[:, 1:] = pixels.reshape(h, -1)
    data = zlib.compress(rows)
    for index in range(1, 10001):
        path = out / (f'{stem}.png' if index == 1 else f'{stem}_{index}.png')
        try:
            stream = path.open('xb')
        except FileExistsError:
            continue
        with stream:
            stream.write(b'\x89PNG\r\n\x1a\n')
            chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, color, 0, 0, 0))
            chunk(b'IDAT', data)
            chunk(b'IEND', b'')
        return path.name
    raise FileExistsError('No unused artifact name')


def _positive(value, name):
    if type(value) not in (int, float) or not 0 < value < math.inf:
        raise ValueError(f'{name} must be finite and positive')
    return value


def _point(image, point):
    if (not isinstance(point, list) or len(point) != 2 or
            not all(type(v) in (int, float) and 0 <= v <= limit - 1
                    for v, limit in zip(point, image.shape[1::-1]))):
        raise ValueError('Expected an in-bounds pixel center [x, y]')
    x, y = point
    return image[int(y + 0.5), int(x + 0.5)].tolist()


def _calibrate(out, *, image, a, b, known_mm):
    _point(image, a)
    _point(image, b)
    distance = _positive(math.dist(a, b), 'Calibration distance')
    scale = _positive(known_mm, 'known_mm') / distance
    return {'a': a, 'b': b, 'distance_px': distance, 'known_mm': known_mm,
            'mm_per_px': _positive(scale, 'mm_per_px')}


def _measure(out, *, image, a, b=None, baseline=None, mm_per_px=None):
    result = {'a': a, 'a_rgba': _point(image, a)}
    if b is None:
        if baseline is not None or mm_per_px is not None:
            raise ValueError('A distance requires b')
        return result
    result.update(b=b, b_rgba=_point(image, b))
    distance = math.dist(a, b)
    result.update(distance_px=distance, delta_px=[b[0] - a[0], b[1] - a[1]])
    if baseline is not None:
        if not isinstance(baseline, list) or len(baseline) != 2:
            raise ValueError('baseline must contain two points')
        for point in baseline:
            _point(image, point)
        base = _positive(math.dist(*baseline), 'Baseline length')
        result.update(baseline=baseline, baseline_px=base, ratio=distance / base)
    if mm_per_px is not None:
        result.update(mm_per_px=mm_per_px, distance_mm=distance * _positive(mm_per_px, 'mm_per_px'))
    if not all(math.isfinite(result.get(key, 0)) for key in ('ratio', 'distance_mm')):
        raise ValueError('Measurement out of range')
    return result


def _crop(out, *, image, box):
    h, w = image.shape[:2]
    if not isinstance(box, list) or len(box) != 4 or not all(type(n) is int for n in box):
        raise ValueError('box must be four integers')
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError('Expected a nonempty in-bounds crop')
    return {'box': box, 'crop_size_px': [x1 - x0, y1 - y0],
            'artifact': _png(out, 'image_crop', image[y0:y1, x0:x1])}


def _region(mask):
    # Axis projections avoid allocating a coordinate pair per foreground pixel.
    area = int(np.count_nonzero(mask))
    if not area:
        return {'area_px': 0, 'bbox': None, 'centroid_px': None, 'sample_px': None}
    rows, cols = mask.sum(axis=1), mask.sum(axis=0)
    ys, xs = np.flatnonzero(rows), np.flatnonzero(cols)
    y = int(rows.argmax())
    x = int(mask[y].argmax())
    return {'area_px': area, 'bbox': [int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1],
            'centroid_px': [float(xs @ cols[xs]) / area, float(ys @ rows[ys]) / area],
            'sample_px': [x, y]}


def _edge(values):
    return np.concatenate((values[0], values[-1], values[1:-1, 0], values[1:-1, -1]))


def _mask(image, mode, threshold):
    rgb, alpha = image[:, :, :3], image[:, :, 3]
    if mode == 'auto':
        mode = 'alpha' if alpha.min() < 128 else 'border'
    if threshold is None:
        threshold = 32 if mode == 'border' else 128
    if type(threshold) is not int or not 1 <= threshold <= 255:
        raise ValueError('threshold must be an integer in [1, 255]')
    info = {'mode': mode, 'threshold': threshold, 'warnings': []}
    warnings = info['warnings']
    if mode == 'alpha':
        score = alpha
        if np.count_nonzero((alpha > 32) & (alpha < 224)) > 0.2 * np.count_nonzero(alpha):
            warnings.append('diffuse_alpha')
    elif mode == 'border':
        bg = np.rint(np.median(_edge(rgb), axis=0)).astype(np.int16)
        info['background_rgb'] = bg.tolist()
        score = np.abs(rgb - bg).max(axis=2).astype(np.uint8)
        if (_edge(score) > 16).mean() > 0.05:
            warnings.append('nonuniform_border')
    elif mode in ('dark', 'light'):
        score = np.rint(rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)).astype(np.uint8)
        if mode == 'dark':
            score = 255 - score
    else:
        raise ValueError('mode must be auto, alpha, border, dark or light')
    if mode != 'alpha':
        score[alpha < 128] = 0
    mask = score >= threshold
    info.update(_region(mask))
    if not info['area_px']:
        warnings.append('empty_foreground')
    if _edge(mask).any():
        warnings.append('foreground_touches_frame')
    # Count pixels that can flip if the threshold is perturbed by eight levels.
    unstable = (score >= max(1, threshold - 8)) & (score < min(255, threshold + 8))
    if np.count_nonzero(unstable) > 0.05 * info['area_px']:
        warnings.append('threshold_sensitive')
    return mask, info


def _spans(mask, start, stop, samples):
    spans = []
    if samples == 1:
        indices = [(start + stop - 1) // 2]
    else:
        indices = np.linspace(start, stop - 1, min(samples, stop - start)).round().astype(int)
    for index in indices:
        hits = np.flatnonzero(mask[index])
        span = [int(hits[0]), int(hits[-1]) + 1] if hits.size else None
        spans.append({'at': int(index), 'span': span, 'count_px': int(hits.size)})
    return spans


def _profile(out, *, image, mode='auto', threshold=None, samples=9):
    if type(samples) is not int or not 1 <= samples <= 128:
        raise ValueError('samples must be an integer in [1, 128]')
    mask, info = _mask(image, mode, threshold)
    info.update(rows=[], columns=[])
    if info['bbox']:
        x0, y0, x1, y1 = info['bbox']
        info.update(rows=_spans(mask, y0, y1, samples), columns=_spans(mask.T, x0, x1, samples))
    info['artifact'] = _png(out, 'image_mask', mask[:, :, None] * np.uint8(255))
    return info


def _compare(out, *, image, reference, mode='auto', threshold=None,
             reference_mode=None, reference_threshold=None, min_iou=None):
    if min_iou is not None and (type(min_iou) not in (int, float) or not 0 <= min_iou <= 1):
        raise ValueError('min_iou must be in [0, 1]')
    if image.shape != reference.shape:
        raise ValueError('Same-view comparison requires identical pixel dimensions')
    actual, a = _mask(image, mode, threshold)
    target, b = _mask(reference, mode if reference_mode is None else reference_mode,
                      threshold if reference_threshold is None else reference_threshold)
    missing, extra = target & ~actual, actual & ~target
    intersection = int(np.count_nonzero(actual & target))
    total = a['area_px'] + b['area_px']
    union = total - intersection
    populated = a['area_px'] and b['area_px']
    iou = intersection / union if populated else None
    warnings = [f'{side}: {w}' for side, data in [('image', a), ('reference', b)]
                for w in data['warnings']]
    overlay = np.full((*actual.shape, 3), 24, dtype=np.uint8)
    overlay[actual] = 180
    overlay[missing] = (255, 64, 64)
    overlay[extra] = (0, 200, 255)
    return {'image': a, 'reference': b, 'intersection_px': intersection, 'union_px': union,
            'iou': iou, 'min_iou': min_iou, 'dice': 2 * intersection / total if populated else None,
            'missing': _region(missing), 'extra': _region(extra),
            'warnings': warnings,
            'artifact': _png(out, 'image_diff', overlay)}


_OPS = {'image_calibrate': _calibrate, 'image_measure': _measure, 'image_crop': _crop,
        'image_profile': _profile, 'image_compare': _compare}


def run(op: str, args: dict, out: Path) -> dict:
    if op not in _OPS or not isinstance(args, dict):
        raise ValueError('Invalid vision operation or arguments')
    params = args.copy()
    for name in SPECS[op]['inputs']:
        params[name] = _load(args.get(name))
    h, w = params['image'].shape[:2]
    result = _OPS[op](out, **params)
    result['size_px'] = [w, h]
    if result.get('warnings'):
        result['verdict'] = 'degraded'
    elif result.get('min_iou') is not None:
        result['verdict'] = 'pass' if result['iou'] >= result['min_iou'] else 'fail'
    else:
        result['verdict'] = 'not_evaluated'
    return result
