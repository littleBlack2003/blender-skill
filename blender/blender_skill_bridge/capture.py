"""Synchronous offscreen capture for Blender's main-thread GUI timer."""

import struct
import zlib

import bpy
import gpu


def _chunk(kind, data):
    crc = zlib.crc32(data, zlib.crc32(kind))
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', crc)


def _png(width, height, pixels):
    # GPU rows start at the bottom; PNG rows start at the top with a filter byte.
    stride = width * 3
    rows = b''.join(b'\0' + pixels[i:i + stride]
                    for i in range(len(pixels) - stride, -1, -stride))
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    png = (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header)
           + _chunk(b'IDAT', zlib.compress(rows, 1)) + _chunk(b'IEND', b''))
    if len(png) > 4 * 1024 * 1024:
        raise ValueError('PNG exceeds 4 MiB; request a smaller width')
    return png


def _camera_view(context):
    scene = context.scene
    if not scene.camera or scene.camera.type != 'CAMERA':
        raise RuntimeError('The active scene has no camera')
    depsgraph = context.evaluated_depsgraph_get()
    camera = scene.camera.evaluated_get(depsgraph)
    render = scene.render
    x, y = render.resolution_x, render.resolution_y
    sx, sy = render.pixel_aspect_x, render.pixel_aspect_y
    projection = camera.calc_matrix_camera(depsgraph, x=x, y=y, scale_x=sx, scale_y=sy)
    return camera.matrix_world.normalized().inverted(), projection, (y * sy) / (x * sx)


def _read_rgb(context, width, height, view, projection):
    offscreen = gpu.types.GPUOffScreen(width, height)
    try:
        offscreen.draw_view3d(
            context.scene, context.view_layer, context.space_data, context.region,
            view, projection, do_color_management=True,
        )
        with offscreen.bind():
            fb = gpu.state.active_framebuffer_get()
            pixels = fb.read_color(0, 0, width, height, 3, 0, 'UBYTE')
            # Flatten first: Blender 5's multidimensional buffer exports bad strides.
            pixels.dimensions = width * height * 3
            return bytes(pixels)
    finally:
        offscreen.free()


def capture(viewpoint: str, width: int) -> bytes:
    """Return an RGB PNG of the largest 3D view or the active scene camera.

    Both inherit the viewport's overlays; draw_view3d has no per-draw toggle.
    """
    if viewpoint not in ('viewport', 'camera'):
        raise ValueError("viewpoint must be 'viewport' or 'camera'")
    if type(width) is not int or not 1 <= width <= 1280:
        raise ValueError('width must be an integer from 1 to 1280')

    context = bpy.context
    if bpy.app.background or not context.window_manager.windows:
        raise RuntimeError('Capture requires a Blender GUI window')
    window = context.window
    regions = ((a, r) for a in window.screen.areas if a.type == 'VIEW_3D'
               for r in a.regions if r.type == 'WINDOW' and r.width and r.height)
    area, region = max(regions, key=lambda pair: pair[1].width * pair[1].height,
                       default=(None, None))
    if region is None:
        raise RuntimeError('A visible 3D viewport is required')

    with context.temp_override(window=window, area=area, region=region):
        shading = context.space_data.shading
        compositing = shading.type == 'MATERIAL' and shading.use_compositor != 'DISABLED'
        if shading.type == 'RENDERED' or compositing:
            raise RuntimeError('Use Solid shading to capture without rendering or compositing')
        if viewpoint == 'camera':
            view, projection, ratio = _camera_view(context)
        else:
            rv = context.region_data
            view, projection = rv.view_matrix.copy(), rv.window_matrix.copy()
            ratio = region.height / region.width
        height = max(1, round(width * ratio))
        if height > 4096:
            raise ValueError('Capture too tall; request a smaller width')

        pixels = _read_rgb(context, width, height, view, projection)
    return _png(width, height, pixels)
