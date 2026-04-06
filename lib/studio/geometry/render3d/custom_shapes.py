"""An anchor's custom_shape: its operations laid out and built."""
import math

from lib.studio.geometry.render3d.furniture import _generic
from lib.studio.geometry.render3d.mesh_prims import _box, _chamfer_box, _cone, _cyl, _frame_box, _prism, _sphere

TONES = ('base', 'dark', 'light', 'accent', 'glass')  # an object's materials (_build_objects)


def _arch_prim(obj, name, mats, mat, lx, ly, z0, sx, sy, sz, border):
    """Open architectural arch in the X-Z plane: two vertical piers + 7 semicircular voussoir wedges."""
    b = min(sx * 0.36, max(0.025, border))
    inner_w = max(0.04, sx - 2 * b)
    r_in = inner_w / 2
    r_out = min(sz * 0.65, r_in + b)
    pier_h = max(0.04, sz - r_out)
    for side in (-1, 1):
        _box(obj, f'{name}-pier-{side}', mats, mat,
             lx + side * (sx / 2 - b / 2), ly, z0 + pier_h / 2, b, sy, pier_h)
    n_wedges = 7
    r_mid = (r_in + r_out) / 2
    thick = max(0.02, r_out - r_in)
    arc_len = 2 * r_out * math.sin(math.pi / (2 * n_wedges)) * 1.06
    for k in range(n_wedges):
        amid = math.pi * (k + 0.5) / n_wedges
        wx = lx - r_mid * math.cos(amid)
        wz = z0 + pier_h + r_mid * math.sin(amid)
        _box(obj, f'{name}-voussoir-{k}', mats, mat,
             wx, ly, wz, thick, sy, arc_len, roll_y=math.degrees(amid))


def _expand_custom_ops(ops: list) -> list[dict]:
    out = []
    for raw in ops or []:
        if not isinstance(raw, dict):
            continue
        rep = raw.get('repeat') if isinstance(raw.get('repeat'), dict) else {}
        count = max(1, min(12, int(raw.get('count') or rep.get('count') or 1)))
        dx = float(raw.get('dx') if raw.get('dx') is not None else (rep.get('dx') or 0.0))
        dy = float(raw.get('dy') if raw.get('dy') is not None else (rep.get('dy') or 0.0))
        dz = float(raw.get('dz') if raw.get('dz') is not None else (rep.get('dz') or 0.0))
        bx, by, bz = float(raw.get('x') or 0.0), float(raw.get('y') or 0.0), float(raw.get('z') or 0.0)
        for i in range(count):
            if len(out) >= 24:
                break
            out.append({**raw, 'x': bx + i * dx, 'y': by + i * dy, 'z': bz + i * dz})
    return out


def _custom_layout(obj) -> tuple[list, tuple] | None:
    """(parsed primitives, (kx, ky, kz, kr, min_z) scale into the object's box) of its LLM-generated (metric `dims_m`)
    or hand-written ([0..1]) custom_shape; None without operations."""
    sx, sy, sz = obj['size_m']
    cs = obj.get('custom_shape') or {}
    ops = _expand_custom_ops(cs.get('operations') or [])
    if not ops:
        return None

    dims = cs.get('dims_m')
    has_dims = isinstance(dims, (list, tuple)) and len(dims) == 3 and min(float(v) for v in dims) > 0
    rw, rd, rh = (float(dims[0]), float(dims[1]), float(dims[2])) if has_dims else (sx, sy, sz)
    unit_mode = not has_dims and cs.get('units') != 'meters'

    raw_xs = [float(p.get('x') or 0.0) for p in ops]
    raw_ys = [float(p.get('y') or 0.0) for p in ops]
    z01_x = unit_mode and min(raw_xs) >= -0.05 and max(raw_xs) > 0.5
    z01_y = unit_mode and min(raw_ys) >= -0.05 and max(raw_ys) > 0.5

    parsed = []
    all_x, all_y, all_z = [], [], []
    for p in ops:
        kind = str(p.get('type') or p.get('op') or 'box').lower()
        axis = str(p.get('axis') or 'Z').upper()
        axis = axis if axis in ('X', 'Y', 'Z') else 'Z'
        tone = p.get('tone') if p.get('tone') in TONES else 'base'
        xr, yr, zr = float(p.get('x') or 0.0), float(p.get('y') or 0.0), float(p.get('z') or 0.0)
        if unit_mode:
            wu = float(p.get('w') if p.get('w') is not None else 1.0)
            du = float(p.get('d') if p.get('d') is not None else 1.0)
            hu = float(p.get('h') if p.get('h') is not None else 0.2)
            ru = float(p.get('r') if p.get('r') is not None else 0.1)
            if z01_x and kind in ('box', 'prism', 'frame', 'arch') and xr == 0.0 and wu >= 0.8:
                xr = 0.5  # hand-written [0..1] full-width box at x=0 -> centred at 0.5
            xm = ((xr - 0.5) if z01_x else xr) * rw
            ym = ((yr - 0.5) if z01_y else yr) * rd
            zm = zr * rh
            rs = min(rw, max(rd, rw * 0.25))
            wm, dm, hm = wu * rw, du * rd, hu * rh
            rm = ru * rs
            rtm = float(p.get('r_top') if p.get('r_top') is not None else ru * 0.5) * rs
            wtm = float(p.get('w_top') if p.get('w_top') is not None else wu) * rw
            dtm = float(p.get('d_top') if p.get('d_top') is not None else du) * rd
            sym = float(p.get('shift_y') or 0.0) * rd
            bm = float(p.get('border') if p.get('border') is not None else 0.12) * rs
        else:
            xm, ym, zm = xr, yr, zr
            rm = float(p.get('r') if p.get('r') is not None else min(rw, rd) * 0.2)
            wm = float(p.get('w') if p.get('w') is not None else (2 * rm if kind in ('cyl', 'cone', 'sphere') else rw * 0.8))
            dm = float(p.get('d') if p.get('d') is not None else (2 * rm if kind in ('cyl', 'cone', 'sphere') else rd * 0.8))
            hm = float(p.get('h') if p.get('h') is not None else (2 * rm if kind == 'sphere' else rh * 0.5))
            rtm = float(p.get('r_top') if p.get('r_top') is not None else rm * 0.5)
            wtm = float(p.get('w_top') if p.get('w_top') is not None else wm)
            dtm = float(p.get('d_top') if p.get('d_top') is not None else dm)
            sym = float(p.get('shift_y') or 0.0)
            bm = float(p.get('border') if p.get('border') is not None else min(wm, hm) * 0.14)

        rmax = max(0.01, rm, rtm if kind == 'cone' else rm)
        hm = max(0.015, hm)
        if kind == 'sphere':
            ex, ey, ez = 2 * max(0.01, rm), 2 * max(0.01, rm), 2 * max(0.01, rm)
        elif kind in ('cyl', 'cone'):
            ex, ey, ez = ((hm, 2 * rmax, 2 * rmax) if axis == 'X' else
                          (2 * rmax, hm, 2 * rmax) if axis == 'Y' else
                          (2 * rmax, 2 * rmax, hm))
        elif kind == 'prism':
            ex, ey, ez = max(0.02, wm, wtm), max(0.02, dm, dtm) + abs(sym), hm
        else:
            ex, ey, ez = max(0.02, wm), max(0.02, dm), hm

        all_x += [xm - ex / 2, xm + ex / 2]
        all_y += [ym - ey / 2, ym + ey / 2]
        all_z += [zm, zm + ez]
        parsed.append((kind, tone, axis, xm, ym, zm, wm, dm, hm, rm, rtm, wtm, dtm, sym, bm, ez,
                       float(p.get('pitch') or 0.0), float(p.get('roll') or 0.0), ex, ey))

    span_x = max(rw, max(abs(v) for v in all_x) * 2, 1e-3)
    span_y = max(rd, max(abs(v) for v in all_y) * 2, 1e-3)
    min_z = min(0.0, min(all_z))
    span_z = max(rh, max(all_z) - min_z, 1e-3)
    kx, ky, kz = sx / span_x, sy / span_y, sz / span_z
    return parsed, (kx, ky, kz, min(kx, ky), min_z)


def _placed(prim: tuple, scale: tuple, sz: float) -> tuple[float, float, float, float]:
    """(x, y, bottom z, height) of a parsed primitive in its object's own metres."""
    xm, ym, zm, ez = prim[3], prim[4], prim[5], prim[15]
    kx, ky, kz, _, min_z = scale
    return xm * kx, ym * ky, -sz / 2 + (zm - min_z) * kz, max(0.012, ez * kz)


def custom_parts(obj) -> list[tuple[str, tuple, tuple]]:
    """(tone, centre, size) of each custom_shape primitive's box in the object's own metres (origin its centre, yaw
    unturned): the parts people and lenses meet, as the sketch draws them (a hollow fence, a booth's glass door)."""
    if not (layout := _custom_layout(obj)):
        return []
    parsed, scale = layout
    out = []
    for prim in parsed:
        lx, ly, z_bot, ez_s = _placed(prim, scale, obj['size_m'][2])
        out.append((prim[1], (lx, ly, z_bot + ez_s / 2),
                    (max(0.015, prim[18] * scale[0]), max(0.015, prim[19] * scale[1]), ez_s)))
    return out


def slope_at(obj, x: float, y: float) -> float:
    """Height over the object's foot of its custom_shape's prisms, their sides sloping, under a point of its own metres
    (origin its centre, yaw unturned); a cylinder or sphere on them is a tree, not ground."""
    parsed, scale = _custom_layout(obj) or ((), None)
    top = 0.0
    for prim in (p for p in parsed if p[0] == 'prism'):
        lx, ly, z_bot, h = _placed(prim, scale, obj['size_m'][2])
        sides = ((abs(x - lx), prim[18] * scale[0] / 2, prim[11] * scale[0] / 2),
                 (abs(y - ly), prim[19] * scale[1] / 2, prim[12] * scale[1] / 2))
        share = min(1.0 if off <= crest else (foot - off) / (foot - crest) if off < foot else 0.0
                    for off, foot, crest in sides)
        if share:
            top = max(top, z_bot + obj['size_m'][2] / 2 + h * share)
    return top


def _custom_shape(obj, mats):
    """Build a compound 3D silhouette from the object's custom_shape primitives (_custom_layout)."""
    if not (layout := _custom_layout(obj)):
        return _generic(obj, mats)
    parsed, scale = layout
    kx, ky, kz, kr, _ = scale
    sz = obj['size_m'][2]
    for idx, prim in enumerate(parsed):
        kind, tone, axis, xm, ym, zm, wm, dm, hm, rm, rtm, wtm, dtm, sym, bm, ez, pitch, roll = prim[:18]
        lx, ly, z_bot, ez_s = _placed(prim, scale, sz)
        lz = z_bot + ez_s / 2
        if kind == 'cyl':
            len_s = hm * (kx if axis == 'X' else ky if axis == 'Y' else kz)
            _cyl(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.008, rm * kr), max(0.012, len_s), axis=axis)
        elif kind == 'cone':
            len_s = hm * (kx if axis == 'X' else ky if axis == 'Y' else kz)
            _cone(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.0, rm * kr), max(0.0, rtm * kr), max(0.012, len_s), axis=axis)
        elif kind == 'sphere':
            _sphere(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.01, rm * min(kr, kz)))
        elif kind == 'prism':
            _prism(obj, f'cs-{idx}', mats, tone, lx, ly, lz,
                   max(0.015, wm * kx), max(0.015, dm * ky), max(0.01, wtm * kx), max(0.01, dtm * ky),
                   ez_s, shift_top_y=sym * ky, pitch_x=pitch, roll_y=roll)
        elif kind == 'frame':
            b_s = max(0.015, bm * min(kr, kz))
            _frame_box(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.03, wm * kx), max(0.015, dm * ky), ez_s, b_s, b_s)
        elif kind == 'arch':
            _arch_prim(obj, f'cs-{idx}', mats, tone, lx, ly, z_bot, max(0.06, wm * kx), max(0.015, dm * ky), ez_s, bm * kr)
        else:
            _chamfer_box(obj, f'cs-{idx}', mats, tone, lx, ly, lz,
                         max(0.015, wm * kx), max(0.015, dm * ky), ez_s, pitch_x=pitch, roll_y=roll)
