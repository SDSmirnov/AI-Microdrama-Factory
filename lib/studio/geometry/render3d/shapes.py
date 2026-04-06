"""Engine-neutral sketch geometry: room objects, car cabin and mannequins as world-space meshes.

Builders draw through _link_mesh_object, which records Mesh objects; the engine only renders the result.
Materials are plain linear RGB tuples. Groups name the anchor object a mesh belongs to, for culling.
"""
from lib.studio.geometry.render3d.bodies import _crowd_cluster, _quadruped, build_mannequin
from lib.studio.geometry.render3d.car_cabin import _build_cabin, _car_materials
from lib.studio.geometry.render3d.custom_shapes import _custom_shape
from lib.studio.geometry.render3d.furniture import (
    _batten, _bed, _cabinet, _chair, _counter, _extinguisher, _generic, _lamp, _monitor, _plant, _rake, _shelf, _sofa,
    _spool, _table, _tray, _wheelchair,
)
from lib.studio.geometry.render3d.lens_lines import _view, lens_blockers, pulled_walls
from lib.studio.geometry.render3d.mesh_prims import CREATED, _add_box, _collect, _make_material, _shade
from lib.studio.geometry.render3d.outdoor import (
    _bench, _crate, _curb, _fence, _hedge, _lamppost, _parasol, _pool, _sidewalk, _tree, _vehicle,
)
from lib.studio.geometry.render3d.scene import Scene, View
from lib.studio.geometry.render3d.structure import (
    _artwork, _balcony, _balustrade, _column, _door, _ladder, _panel, _parapet, _patch, _pipe, _pitched_roof,
    _platform, _staircase, _window,
)

GLASS_OPACITY = 0.3  # window panes: the room beyond shows through (a panoramic window drew as a solid wall)

BUILDERS = {
    'table': _table,
    'counter': _counter,
    'chair': _chair,
    'shelf': _shelf,
    'cabinet': _cabinet,
    'monitor': _monitor,
    'batten': _batten,
    'lamp': _lamp,
    'window': _window,
    'door': _door,
    'pipe': _pipe,
    'tray': _tray,
    'column': _column,
    'vehicle': _vehicle,
    'crate': _crate,
    'extinguisher': _extinguisher,
    'bed': _bed,
    'sofa': _sofa,
    'plant': _plant,
    'artwork': _artwork,
    'patch': _patch,
    'panel': _panel,
    'staircase': _staircase,
    'platform': _platform,
    'ladder': _ladder,
    'balustrade': _balustrade,
    'parapet': _parapet,
    'pitched_roof': _pitched_roof,
    'balcony': _balcony,
    'tree': _tree,
    'parasol': _parasol,
    'pool': _pool,
    'hedge': _hedge,
    'lamppost': _lamppost,
    'bench': _bench,
    'fence': _fence,
    'gate': _fence,
    'wheelchair': _wheelchair,
    'curb': _curb,
    'sidewalk': _sidewalk,
    'quadruped': _quadruped,
    'crowd_cluster': _crowd_cluster,
    'rake': _rake,
}
# Common aliases so direct category names (and older anchor ids) reach the same builders.
BUILDERS |= {
    'stairs': _staircase, 'stair': _staircase, 'stairway': _staircase,
    'landing': _platform, 'stage': _platform, 'terrace': _platform,
    'railing': _balustrade, 'banister': _balustrade,
    'kerb': _curb, 'pavement': _sidewalk,
    'dog': _quadruped, 'cat': _quadruped, 'horse': _quadruped,
    'crowd': _crowd_cluster,
}

BUILDERS['spool'] = _spool


def _builder(obj):
    """The model an object is drawn by: its custom shape, rows of seats (`tiers`) whatever seat they are, its category."""
    if (obj.get('custom_shape') or {}).get('operations'):
        return _custom_shape
    category = 'chair' if obj.get('tiers') and obj['category'] in ('bench', 'sofa') else obj['category']
    return BUILDERS.get(category, _generic)


def _build_objects(spec):
    CREATED.clear()
    materials = {}
    for obj in spec['objects']:
        category = obj['category']
        if category not in materials:
            rgb = obj['color']
            materials[category] = {  # TONES
                'base': _make_material(f'{category}-base', rgb),
                'dark': _make_material(f'{category}-dark', _shade(rgb, 0.56)),
                'light': _make_material(f'{category}-light', _shade(rgb, 1.32)),
                'accent': _make_material(f'{category}-accent', _shade(rgb, 0.36)),
                'glass': (*_shade(rgb, 1.32), GLASS_OPACITY),
            }
    for obj in spec['objects']:
        _builder(obj)(obj, materials[obj['category']])


def _build_room(spec):
    width, depth, height = spec['room_m']
    wall_mat = _make_material('room-wall', (0.64, 0.63, 0.60))
    floor_mat = _make_material('room-floor', (0.48, 0.47, 0.44))
    wall = 0.06
    if spec.get('outdoor'):
        level = spec.get('station_level_m') or 0.0
        _add_box('ground', (width / 2, depth / 2, -level - wall / 2), (width + 40, depth + 40, wall), floor_mat)
        for i, mass in enumerate(spec.get('station_mass') or ()):
            _add_box(f'station-mass-{i}', mass['center_m'], mass['size_m'], wall_mat)
        return
    _add_box('floor', (width / 2, depth / 2, -wall / 2), (width, depth, wall), floor_mat)
    _add_box('ceiling', (width / 2, depth / 2, height + wall / 2),
             (width, depth, wall), wall_mat)

    def wall_box(name, center, size):
        for c, piece in _pierced(center, size, spec.get('openings', ())):
            _add_box(name, c, piece, wall_mat)

    wall_box('left-wall', (-wall / 2, depth / 2, height / 2),
             (wall, depth, height))
    wall_box('right-wall', (width + wall / 2, depth / 2, height / 2),
             (wall, depth, height))
    wall_box('far-wall', (width / 2, depth + wall / 2, height / 2),
             (width, wall, height))

    # The doorway is cut where the entrance door stands (a centred hole beside it drew a second, open doorway
    # in View-To-Entrance), centred without one; a closed leaf fills it, so the wall stays whole behind it.
    door = min((o for o in spec.get('objects', ()) if o['category'] == 'door' and o['center_m'][1] <= ENTRANCE_DOOR_M),
               key=lambda o: o['center_m'][1], default=None)
    if door and door.get('opens') not in ('', 'none') and door.get('leaf_state') in ('', 'closed'):
        wall_box('entrance-wall', (width / 2, -wall / 2, height / 2), (width, wall, height))
        return
    if door:
        (door_x, _, door_z), (door_width, _, door_height) = door['center_m'], door['size_m']
        bottom, top = max(0.0, door_z - door_height / 2), min(height, door_z + door_height / 2)
    else:
        door_x, door_width, bottom, top = width / 2, min(0.9, width * 0.6), 0.0, min(2.1, height * 0.8)
    left, right = max(0.0, door_x - door_width / 2), min(width, door_x + door_width / 2)
    for name, x0, x1, z0, z1 in (('entrance-wall-left', 0.0, left, 0.0, height),
                                 ('entrance-wall-right', right, width, 0.0, height),
                                 ('entrance-wall-lintel', left, right, top, height),
                                 ('entrance-wall-sill', left, right, 0.0, bottom)):
        if x1 > x0 and z1 > z0:
            wall_box(name, ((x0 + x1) / 2, -wall / 2, (z0 + z1) / 2), (x1 - x0, wall, z1 - z0))


_IN_WALL_M = 0.3  # an opening this near a wall's plane is in it


def _pierced(center, size, openings) -> list[tuple[tuple, tuple]]:
    """The wall box as (centre, size) pieces round the openings, (low, high) corners of the windows someone outside is
    seen through: behind a whole wall the sketch hid them."""
    thin = 0 if size[0] < size[1] else 1
    run = 1 - thin
    pieces = [(center[run] - size[run] / 2, center[run] + size[run] / 2, center[2] - size[2] / 2, center[2] + size[2] / 2)]
    for lo, hi in openings:
        if abs((lo[thin] + hi[thin]) / 2 - center[thin]) > _IN_WALL_M or hi[run] - lo[run] < hi[thin] - lo[thin]:
            continue
        cut = []
        for a, b, z0, z1 in pieces:
            u0, u1, v0, v1 = max(a, lo[run]), min(b, hi[run]), max(z0, lo[2]), min(z1, hi[2])
            cut += [(a, b, z0, z1)] if u0 >= u1 or v0 >= v1 else [
                p for p in ((a, u0, z0, z1), (u1, b, z0, z1), (u0, u1, z0, v0), (u0, u1, v1, z1))
                if p[1] > p[0] and p[3] > p[2]]
        pieces = cut
    out = []
    for a, b, z0, z1 in pieces:
        c, s = [0.0, 0.0, (z0 + z1) / 2], [0.0, 0.0, z1 - z0]
        c[thin], s[thin], c[run], s[run] = center[thin], size[thin], (a + b) / 2, b - a
        out.append((tuple(c), tuple(s)))
    return out


ENTRANCE_DOOR_M = 0.3  # a door centred this close to the entrance wall stands in it


def room_scenes(spec: dict) -> list[Scene]:
    """One scene per spec view: the room minus the walls the camera stands behind, its objects minus those culled for
    that camera, the view's mannequins."""
    with _collect() as base:
        _build_room(spec)
        _build_objects(spec)
        for oid, meshes in CREATED.items():  # CREATED is module state: read it under the same lock
            for mesh in meshes:
                mesh.group = oid
    scenes = []
    for view in spec['views']:
        hidden = set(view.get('culled_ids', ())) | lens_blockers(spec['objects'], view) | pulled_walls(spec, view)
        with _collect() as actors:
            for occ in view.get('mannequins', []):
                build_mannequin(occ, occ.get('seat_z', 0.45))
        scenes.append(Scene([m for m in base if (m.group or m.name) not in hidden] + actors,
                            _view(view, view.get('clip_start_m')), bool(spec.get('outdoor'))))
    return scenes


def car_scene(job: dict) -> Scene:
    with _collect() as meshes:
        _build_cabin(job, _car_materials())
        for occ in job['occupants']:
            build_mannequin(occ, job['body']['cushion_z'])
    cam = job['camera']
    return Scene(meshes, View(tuple(cam['position']), tuple(cam['target']), cam['hfov'],
                              job['width_px'], job['height_px'], 0.04))
