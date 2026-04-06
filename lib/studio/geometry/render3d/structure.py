"""Builders of the building itself: doors, windows, stairs, platforms, balconies, roofs."""
import math

from lib.studio.geometry.render3d.mesh_prims import _box, _chamfer_box, _cyl, _frame_box, _prism, _sphere


def _window(obj, mats):
    sx, sy, sz = obj['size_m']
    sill_h = max(0.022, sz * 0.045)
    frame = max(0.035, min(sx, sz) * 0.055)
    sash = max(0.022, frame * 0.65)
    win_h = max(0.06, sz - sill_h)
    win_z = -sz / 2 + sill_h + win_h / 2

    _chamfer_box(obj, 'sill', mats, 'dark', 0, 0, -sz / 2 + sill_h / 2,
                 sx, sy, sill_h, bevel=min(0.006, sill_h * 0.25))
    _frame_box(obj, 'casing', mats, 'dark', 0, 0, win_z,
               sx * 0.96, sy * 0.84, win_h, frame, frame)
    inner_w = max(0.04, sx * 0.96 - 2 * frame)
    inner_h = max(0.04, win_h - 2 * frame)
    _frame_box(obj, 'sash', mats, 'base', 0, 0, win_z,
               inner_w, sy * 0.55, inner_h, sash, sash)

    glass_w = max(0.02, inner_w - 2 * sash)
    glass_h = max(0.02, inner_h - 2 * sash)
    _box(obj, 'glass', mats, 'glass', 0, 0, win_z,
         glass_w, max(0.008, sy * 0.16), glass_h)
    _box(obj, 'mullion-v', mats, 'dark', 0, 0, win_z,
         max(0.015, frame * 0.45), sy * 0.45, glass_h)
    _box(obj, 'mullion-h', mats, 'dark', 0, 0, win_z + glass_h * 0.12,
         glass_w, sy * 0.42, max(0.015, frame * 0.4))


DOOR_TURN = {'ajar': 30.0, 'open': 90.0, 'folded': 172.0}  # hinged leaf, degrees from closed
DOOR_SHOWN = {'ajar': 0.5, 'open': 0.0, 'folded': 0.0}       # pocket/roll-up: share of the opening still covered


def _door(obj, mats):
    """Frame plus the leaf its mechanism (`opens`) and `leaf_state` put there.

    Built along the wall (u, hinge_sign end = +/-) and into the room (v, `inward`); an open or missing
    leaf shows a dark void, so a doorway reads as an opening, not a closed door; an interior doorway shows the room
    beyond it.
    """
    sx, sy, sz = obj['size_m']
    nx, ny = obj.get('inward') or ((0, 1) if sx >= sy else (1, 0))
    ux, uy = (1.0, 0.0) if ny else (0.0, 1.0)
    run, thick = (sx, sy) if ny else (sy, sx)
    s = -uy * nx + ux * ny                       # +1 when the frame's local +y points into the room
    cx, cy, cz = obj['center_m']
    frame_obj = {'id': obj['id'], 'center_m': obj['center_m'], 'yaw_degrees': math.degrees(math.atan2(uy, ux))}
    opens, state = obj.get('opens') or 'inward', obj.get('leaf_state') or 'closed'
    hs = obj.get('hinge_sign') or -1

    frame = max(0.045, min(run, sz) * 0.055)
    thresh_h = max(0.012, sz * 0.012)
    leaf_w, leaf_h = max(0.06, run - 2 * frame), max(0.08, sz - frame - thresh_h)
    leaf_z = -sz / 2 + thresh_h + leaf_h / 2
    leaf_d = max(0.024, min(0.06, thick * 0.48))
    top = sz / 2 - frame

    def part(name, mat, u, v, z, wu, wv, h, **kw):
        _box(frame_obj, name, mats, mat, u, s * v, z, wu, wv, h, **kw)

    def leaf(name, width, u0, free, turn=0.0, out=False, v0=0.0, start=None, hinges=True):
        """A leaf from (u0, v0) or world `start`, toward its free end `free` (+/-u), turned into the room (away if out)."""
        t = math.radians(turn)
        du, dv = free * math.cos(t), (-1 if out else 1) * math.sin(t)
        wx, wy = du * ux + dv * nx, du * uy + dv * ny
        bx, by = start or (cx + u0 * ux + v0 * nx, cy + u0 * uy + v0 * ny)
        lo = {'id': obj['id'], 'center_m': (bx + wx * width / 2, by + wy * width / 2, cz),
              'yaw_degrees': math.degrees(math.atan2(wy, wx))}
        if obj.get('glazed'):  # a pane in a stile frame: who stands behind it shows through
            stile = max(0.04, width * 0.08)
            _frame_box(lo, f'{name}-stiles', mats, 'base', 0, 0, leaf_z, width, leaf_d, leaf_h, stile, stile)
            _box(lo, f'{name}-pane', mats, 'glass', 0, 0, leaf_z, width - 2 * stile, leaf_d * 0.3, leaf_h - 2 * stile)
        else:
            _box(lo, f'{name}-panel', mats, 'base', 0, 0, leaf_z, width, leaf_d, leaf_h)
            _frame_box(lo, f'{name}-molding', mats, 'light', 0, 0, leaf_z + leaf_h * 0.05, width * 0.64,
                       leaf_d + 0.012, leaf_h * 0.7, max(0.018, width * 0.04), max(0.018, leaf_h * 0.02))
        lever_x = width / 2 - min(0.09, width * 0.2)
        _box(lo, f'{name}-lever', mats, 'accent', lever_x, 0, leaf_z - leaf_h * 0.04, min(0.11, width * 0.3),
             leaf_d + 0.05, 0.02)
        for i, fz in enumerate((0.38, 0.0, -0.38) if hinges else ()):
            _box(lo, f'{name}-hinge-{i}', mats, 'accent', -width / 2 + 0.02, 0, leaf_z + leaf_h * fz,
                 0.04, leaf_d + 0.04, max(0.1, leaf_h * 0.07))
        return bx + wx * width, by + wy * width

    part('threshold', 'dark', 0, 0, -sz / 2 + thresh_h / 2, run, thick, thresh_h)
    part('frame-top', 'dark', 0, 0, sz / 2 - frame / 2, run, thick, frame)
    for side in (-1, 1):
        part(f'frame-{side}', 'dark', side * (run / 2 - frame / 2), 0, 0, frame, thick, sz)

    turn = DOOR_TURN.get(state, 0.0)
    shown = DOOR_SHOWN.get(state, 1.0)
    if (opens in ('none', 'revolving') or state != 'closed') and not obj.get('interior'):  # one sees through it
        part('void', 'accent', 0, -thick * 0.2, leaf_z, leaf_w, max(0.01, thick * 0.4), leaf_h)

    if opens in ('inward', 'outward'):
        leaf('leaf', leaf_w, hs * leaf_w / 2, -hs, turn, opens == 'outward')
    elif opens in ('double-inward', 'double-outward'):
        for side in (-1, 1):
            leaf(f'leaf-{side}', leaf_w / 2, side * leaf_w / 2, -side, turn, opens == 'double-outward')
    elif opens == 'bifold':
        fold = min(turn, 85.0)
        end = leaf('fold-a', leaf_w / 2, hs * leaf_w / 2, -hs, fold)
        leaf('fold-b', leaf_w / 2, 0, -hs, fold, out=True, start=end, hinges=False)
    elif opens == 'sliding':
        shift = hs * leaf_w * (1 - shown)
        face = thick / 2 + leaf_d / 2 + 0.01
        part('track', 'dark', hs * leaf_w / 2, face, top + frame / 2, 2 * leaf_w + 2 * frame, 0.05, 0.05)
        leaf('leaf', leaf_w, shift - leaf_w / 2, 1, v0=face, hinges=False)
    elif opens == 'pocket' and shown:
        leaf('leaf', leaf_w * shown, -hs * leaf_w / 2, hs, hinges=False)
    elif opens == 'roll-up':
        h = leaf_h * shown
        if h:
            part('curtain', 'base', 0, 0, top - h / 2, leaf_w, leaf_d, h)
            for i in range(1, int(h / 0.12)):
                part(f'slat-{i}', 'dark', 0, leaf_d / 2, top - i * 0.12, leaf_w, 0.01, 0.012)
        part('drum', 'dark', 0, thick / 2 + 0.14, sz / 2 + 0.12, run, 0.26, 0.26)
    elif opens == 'up-and-over':
        a = {'closed': 0.0, 'ajar': 45.0}.get(state, 90.0)
        r = math.radians(a)
        part('panel', 'base', 0, leaf_h / 2 * math.sin(r), top - leaf_h / 2 * math.cos(r), leaf_w, leaf_d, leaf_h,
             pitch_x=s * a)
    elif opens == 'revolving':
        radius = leaf_w / 2
        _cyl(frame_obj, 'canopy', mats, 'dark', 0, 0, top + frame / 2, radius, frame)
        for wing in (45.0, 135.0):
            wo = {**frame_obj, 'yaw_degrees': frame_obj['yaw_degrees'] + wing}
            _box(wo, f'wing-{int(wing)}', mats, 'base', 0, 0, leaf_z, 2 * radius - 0.04, leaf_d, leaf_h)


def _pipe(obj, mats):
    sx, sy, sz = obj['size_m']
    r = min(sx, sz) / 2
    _cyl(obj, 'pipe', mats, 'base', 0, 0, 0, r * 0.84, sy, axis='Y')
    flange_t = max(0.018, min(0.05, sy * 0.04))
    n_joints = max(2, min(8, round(sy / 1.4) + 1))
    for i in range(n_joints):
        fy = -sy / 2 + flange_t / 2 + i * (sy - flange_t) / (n_joints - 1)
        _cyl(obj, f'flange-{i}', mats, 'dark', 0, fy, 0, r, flange_t, axis='Y')


def _column(obj, mats):
    sx, sy, sz = obj['size_m']
    r = min(sx, sy) / 2
    plinth_h = max(0.03, sz * 0.06)
    cap_h = max(0.03, sz * 0.05)
    collar_h = max(0.018, sz * 0.025)
    shaft_h = max(0.06, sz - plinth_h - cap_h - 2 * collar_h)

    _chamfer_box(obj, 'plinth', mats, 'dark', 0, 0, -sz / 2 + plinth_h / 2,
                 sx * 0.98, sy * 0.98, plinth_h, bevel=0.008)
    _cyl(obj, 'base-collar', mats, 'dark', 0, 0, -sz / 2 + plinth_h + collar_h / 2,
         r * 0.90, collar_h)
    _cyl(obj, 'shaft', mats, 'base', 0, 0, 0, r * 0.78, shaft_h)
    _cyl(obj, 'neck-collar', mats, 'dark', 0, 0, sz / 2 - cap_h - collar_h / 2,
         r * 0.88, collar_h)
    _chamfer_box(obj, 'capital', mats, 'dark', 0, 0, sz / 2 - cap_h / 2,
                 sx, sy, cap_h, bevel=0.008)


def _patch(obj, mats):
    """A surface laid on the floor; ground dug out (`sunken`) a dark hollow inside its rim."""
    sx, sy, sz = obj['size_m']
    if obj.get('sunken'):
        rim = min(0.3, 0.1 * min(sx, sy))
        _box(obj, 'rim', mats, 'light', 0, 0, 0, sx, sy, sz)
        _box(obj, 'hollow', mats, 'accent', 0, 0, sz / 2, sx - 2 * rim, sy - 2 * rim, 0.01)
        return
    _chamfer_box(obj, 'patch', mats, 'base', 0, 0, 0, sx, sy, max(0.015, sz), bevel=0.005)


def _artwork(obj, mats):
    sx, sy, sz = obj['size_m']
    frame = max(0.025, min(sx, sz) * 0.07)
    mat_b = max(0.02, min(sx, sz) * 0.06)
    _frame_box(obj, 'frame', mats, 'dark', 0, 0, 0, sx, sy, sz, frame, frame)
    inner_w = max(0.04, sx - 2 * frame)
    inner_h = max(0.04, sz - 2 * frame)
    _frame_box(obj, 'matboard', mats, 'light', 0, 0, 0,
               inner_w, sy * 0.65, inner_h, mat_b, mat_b)
    _box(obj, 'canvas', mats, 'base', 0, 0, 0,
         max(0.02, inner_w - 2 * mat_b), sy * 0.45, max(0.02, inner_h - 2 * mat_b))


LATCH_MAX_M = 1.5


def _panel(obj, mats):
    sx, sy, sz = obj['size_m']
    _box(obj, 'enclosure', mats, 'dark', 0, sy * 0.08, 0, sx * 0.96, sy * 0.84, sz * 0.98)
    _chamfer_box(obj, 'door', mats, 'base', 0, -sy * 0.35, 0,
                 sx, max(0.012, sy * 0.30), sz, bevel=0.005)
    if sx > LATCH_MAX_M:  # a wall, not a cabinet's door
        return
    _box(obj, 'latch', mats, 'accent', sx * 0.38, -sy * 0.48, 0,
         max(0.015, sx * 0.04), max(0.01, sy * 0.12), max(0.04, sz * 0.12))


# Clear height under a raised floor people walk beneath (an attic landing over the hall): drawn on posts, no obstacle.
HEADROOM_M = 2.2


def _platform(obj, mats):
    """A flat landing, stage or terrace: a solid slab with a deck inset and a front approach step. One higher than
    HEADROOM_M is a floor above (an attic landing over the hall): a deck on corner posts, open underneath."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    if sz > HEADROOM_M:
        deck, post = min(0.25, sz * 0.1), max(0.08, min(0.14, sx * 0.08, sy * 0.08))
        _chamfer_box(obj, 'slab', mats, 'base', 0, 0, sz / 2 - deck / 2, sx, sy, deck, bevel=0.01)
        _box(obj, 'deck', mats, 'light', 0, 0, sz / 2 - 0.006, max(0.05, sx * 0.94), max(0.05, sy * 0.94), 0.012)
        for i, (ex, ey) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            _box(obj, f'post-{i}', mats, 'dark', ex * (sx - post) / 2, ey * (sy - post) / 2, -deck / 2,
                 post, post, sz - deck)
        return
    bevel = max(0.004, min(0.03, sz * 0.12, sx * 0.05, sy * 0.05))

    _chamfer_box(obj, 'slab', mats, 'base', 0, 0, 0, sx, sy, sz, bevel=bevel)
    _box(obj, 'deck', mats, 'light', 0, 0, sz / 2 - 0.006,
         max(0.05, sx * 0.94), max(0.05, sy * 0.94), 0.012)
    _box(obj, 'nosing', mats, 'dark', 0, -sy / 2 + bevel * 0.5, sz / 2 - 0.02,
         max(0.05, sx * 0.98), max(0.01, bevel), 0.02)

    if sz > 0.35:
        # One shallow approach step centred on the front edge reads the height in a flat view.
        step_h = min(0.18, sz * 0.3)
        step_d = min(0.35, sy * 0.18)
        _box(obj, 'approach-step', mats, 'base', 0, -sy / 2 - step_d / 2 + 0.01,
             z0 + step_h / 2, max(0.1, sx * 0.5), step_d, step_h)


def _staircase(obj, mats):
    """A straight flight rising toward local +y: stepped treads, side stringers, newels and handrails."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    run = max(0.3, sy)
    rise = max(0.2, sz)
    n_steps = max(3, min(24, round(rise / 0.18)))
    step_d = run / n_steps
    step_h = rise / n_steps
    tread_w = sx * 0.96

    for i in range(n_steps):
        h = step_h * (i + 1)
        y = -run / 2 + step_d * (i + 0.5)
        _box(obj, f'step-{i}', mats, 'base', 0, y, z0 + h / 2, tread_w, step_d + 0.02, h)
        _box(obj, f'nose-{i}', mats, 'dark', 0, y - step_d / 2 + 0.02, z0 + h - 0.012,  # the tread's front lip
             tread_w, 0.04, 0.024)

    rail_t = max(0.035, min(0.09, sx * 0.06))
    post_w = max(0.045, rail_t * 1.25)
    bottom_z = z0 + min(0.9, rise * 0.65)
    top_z = z0 + rise - max(0.04, rail_t * 0.8)
    if top_z < bottom_z:
        bottom_z, top_z = top_z, bottom_z
    pitch = math.degrees(math.atan2(top_z - bottom_z, run))
    rail_center_z = (top_z + bottom_z) / 2

    for side in (-1, 1):
        x = side * (sx / 2 - rail_t / 2)
        _box(obj, f'handrail-{side}', mats, 'dark', x, 0, rail_center_z,
             rail_t, run, rail_t, pitch_x=pitch)
        for k in (0.15, 0.5, 0.85):
            y = -run / 2 + run * k
            step_i = min(n_steps - 1, int(k * n_steps))
            foot_z = z0 + step_h * (step_i + 1)
            post_h = max(0.05, rail_center_z - foot_z)
            _box(obj, f'rail-post-{side}-{k}', mats, 'dark', x, y, foot_z + post_h / 2,
                 post_w, post_w, post_h)
        for end, y in (('foot', -run / 2 + post_w / 2), ('head', run / 2 - post_w / 2)):
            _chamfer_box(obj, f'newel-{side}-{end}', mats, 'base', x, y, z0 + rise / 2,
                         post_w, post_w, rise, bevel=0.008)


def _ladder(obj, mats):
    """Two rails and evenly spaced rungs, standing on the floor."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    rail_w = max(0.03, min(0.09, sx * 0.12))
    rail_d = max(0.03, min(0.09, sy * 0.5))
    for side in (-1, 1):
        _box(obj, f'rail-{side}', mats, 'dark', side * (sx / 2 - rail_w / 2), 0, 0,
             rail_w, rail_d, sz)
    rung_r = max(0.012, min(0.028, sy * 0.3))
    n_rungs = max(2, min(20, round(sz / 0.3)))
    for i in range(n_rungs):
        z = z0 + (i + 0.5) * sz / n_rungs
        _cyl(obj, f'rung-{i}', mats, 'base', 0, 0, z, rung_r,
             max(0.05, sx - 2 * rail_w), axis='X')
    for side in (-1, 1):
        _box(obj, f'foot-{side}', mats, 'dark', side * (sx / 2 - rail_w / 2), 0, z0 + 0.02,
             rail_w * 1.2, rail_d * 1.1, 0.04)


def _parapet(obj, mats):
    """A solid low wall under a coping that overhangs it by 3 cm a side."""
    sx, sy, sz = obj['size_m']
    cap = max(0.04, min(0.12, sz * 0.1))
    _box(obj, 'wall', mats, 'base', 0, 0, -cap / 2, sx, sy, sz - cap)
    _box(obj, 'coping', mats, 'light', 0, 0, sz / 2 - cap / 2, sx, sy + 0.06, cap)


def _pitched_roof(obj, mats):
    """A gable: slopes rising from both long eaves to a ridge along its width."""
    sx, sy, sz = obj['size_m']
    _prism(obj, 'gable', mats, 'base', 0, 0, 0, sx, sy, sx, 0.0, sz)


def _balustrade(obj, mats):
    """A turned-baluster run with a top rail, base rail and end posts."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    rail_t = max(0.04, min(0.1, sz * 0.08))
    base_h = max(0.04, min(0.12, sz * 0.10))
    post_w = max(0.05, min(0.12, sx * 0.035))
    depth = max(0.05, sy)
    top_z = sz / 2 - rail_t / 2

    _box(obj, 'top-rail', mats, 'base', 0, 0, top_z, sx, depth, rail_t)
    _box(obj, 'bottom-rail', mats, 'dark', 0, 0, z0 + base_h / 2, sx * 0.98, depth, base_h)

    inner = max(0.1, sx - 2 * post_w)
    n_bal = max(2, min(24, round(inner / 0.14)))
    bal_h = max(0.05, top_z - rail_t / 2 - (z0 + base_h))
    bal_r = max(0.012, min(0.035, inner / (n_bal * 5)))
    for i in range(n_bal):
        x = -inner / 2 + (i + 0.5) * inner / n_bal
        _cyl(obj, f'baluster-{i}', mats, 'base', x, 0, z0 + base_h + bal_h / 2, bal_r, bal_h)

    for side in (-1, 1):
        x = side * (sx / 2 - post_w / 2)
        _chamfer_box(obj, f'post-{side}', mats, 'dark', x, 0, z0 + sz / 2,
                     post_w, depth * 1.1, sz, bevel=0.01)
        _sphere(obj, f'finial-{side}', mats, 'base', x, 0, sz / 2, post_w * 0.65, subdivisions=1)


def _balcony(obj, mats):
    """A projecting slab with a railing around its front and sides."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    slab_h = max(0.06, min(0.18, sz * 0.14))
    rail_h = max(0.04, min(0.09, sz * 0.07))
    post_w = max(0.05, min(0.12, min(sx, sy) * 0.05))
    rail_z = sz / 2 - rail_h / 2
    bal_h = max(0.05, rail_z - rail_h / 2 - (z0 + slab_h))

    _chamfer_box(obj, 'slab', mats, 'dark', 0, 0, z0 + slab_h / 2, sx, sy, slab_h, bevel=0.01)
    _box(obj, 'rail-front', mats, 'base', 0, -sy / 2 + rail_h / 2, rail_z, sx, rail_h, rail_h)
    _box(obj, 'rail-back', mats, 'base', 0, sy / 2 - rail_h / 2, rail_z, sx, rail_h, rail_h)
    for side in (-1, 1):
        _box(obj, f'rail-side-{side}', mats, 'base', side * (sx / 2 - rail_h / 2), 0, rail_z,
             rail_h, sy, rail_h)

    n_x = max(2, min(16, round(sx / 0.18)))
    for i in range(n_x):
        x = -sx / 2 + (i + 0.5) * sx / n_x
        _cyl(obj, f'baluster-front-{i}', mats, 'base', x, -sy / 2 + rail_h / 2,
             z0 + slab_h + bal_h / 2, max(0.012, rail_h * 0.18), bal_h)
    n_y = max(2, min(12, round(sy / 0.18)))
    for side in (-1, 1):
        for i in range(n_y):
            y = -sy / 2 + (i + 0.5) * sy / n_y
            _cyl(obj, f'baluster-side-{side}-{i}', mats, 'base', side * (sx / 2 - rail_h / 2), y,
                 z0 + slab_h + bal_h / 2, max(0.012, rail_h * 0.18), bal_h)
    for sx_sign in (-1, 1):
        for sy_sign in (-1, 1):
            _chamfer_box(obj, f'corner-post-{sx_sign}-{sy_sign}', mats, 'dark',
                         sx_sign * (sx / 2 - post_w / 2), sy_sign * (sy / 2 - post_w / 2),
                         z0 + sz / 2, post_w, post_w, sz, bevel=0.008)
