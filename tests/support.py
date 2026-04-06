"""Pure fixture builders shared by tests. Every call creates its own Project and files; nothing is shared between tests."""
import json
from pathlib import Path

from lib.core.project import Project
from lib.core.utils import safe_name
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA
from lib.studio.refs.variations import file_sha256, parse_variation, variant_paths

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
STYLES = sorted(d.name for d in (ROOT / "lib" / "prompting").iterdir() if (d / "config.json").exists())


class StubLLM:
    """Records generate_video kwargs; returns fake MP4 bytes."""

    def __init__(self):
        self.calls = []

    def generate_video(self, **kwargs):
        self.calls.append(kwargs)
        return b"MP4VIDEO"


def make_ref_project(root, refs, *, desc="wide view."):
    """Build a Project with ref_thriller JSONs/PNGs for (name, type) pairs under root."""
    ref_dir = root / "ref_thriller"
    ref_dir.mkdir(parents=True, exist_ok=True)
    project = Project()
    project.ref_dir = ref_dir
    project.character_info = {}
    project.character_images = {}
    for name, kind in refs:
        slug = name.lower()
        info = {"name": name, "type": kind,
                "video_visual_desc": f"{name} visuals.",
                "visual_desc": f"{name} {desc}"}
        (ref_dir / f"{slug}.json").write_text(json.dumps(info))
        (ref_dir / f"{slug}.png").write_bytes(b"PNG" + name.encode())
        project.character_info[name] = info
        project.character_images[name] = str(ref_dir / f"{slug}.png")
    return project


ROOM_VIEWS = [s for s in _VIEW_CAMERA if not s.startswith(('View-Primary', 'View-Opposite', 'View-Ortho'))
              and not s.startswith(('Exterior', 'Interior'))]

CAFE = {'room_m': [20, 40], 'objects': [
    {'id': 'janets-table', 'label': 'Janets Table', 'x': 0.84, 'y': 0.38, 'width_x': 0.04, 'depth_y': 0.02,
     'height_m': 0.75}], 'zones': [{'id': 'cafe-passage-opening', 'x': 0.97, 'y': 0.44}]}

CAFE_ROOM = 'Cafe-View-From-Entrance'
CAFE_ANCHORS = {'room_m': [10, 4], 'objects': [
    {'id': 'key-table', 'label': 'Key table', 'x': 0.65, 'y': 0.9, 'z': 0.2, 'width_x': 0.08, 'depth_y': 0.15},
    {'id': 'key-table-chair-street-side', 'label': 'Chair', 'x': 0.65, 'y': 0.75, 'z': 0.1, 'width_x': 0.04, 'depth_y': 0.1},
    {'id': 'key-table-chair-aisle-side', 'label': 'Chair', 'x': 0.55, 'y': 0.9, 'z': 0.1, 'width_x': 0.04, 'depth_y': 0.1},
    {'id': 'long-sofa', 'label': 'Sofa', 'x': 0.2, 'y': 0.5, 'z': 0.1, 'width_x': 0.2, 'depth_y': 0.2},
    {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.0},
    # facing the far wall: a body lying on it extends toward an entrance-side camera
    {'id': 'guest-bed', 'label': 'Bed', 'x': 0.85, 'y': 0.45, 'z': 0.1, 'width_x': 0.15, 'depth_y': 0.4, 'facing_degrees_y': 180},
], 'zones': [{'id': 'window-zone', 'label': 'Window zone', 'x': 0.9, 'y': 0.5}]}
CAFE_REFS = {CAFE_ROOM: {'name': CAFE_ROOM, 'type': 'Room', 'anchor_points': CAFE_ANCHORS}}

PORTICO = {'room_m': [36, 35], 'room_height_m': 14, 'station': [0.5, 0.714], 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Granite Entrance Staircase', 'x': 0.5, 'y': 0.893,
     'width_x': 0.25, 'depth_y': 0.043, 'height_m': 0.6, 'facing_degrees_y': 0},
    {'id': 'portico-landing', 'label': 'Top Portico Stone Landing', 'x': 0.5, 'y': 0.945,
     'width_x': 0.25, 'depth_y': 0.086, 'height_m': 0.6, 'facing_degrees_y': 0}],
    'zones': [{'id': 'forecourt-center-approach', 'x': 0.5, 'y': 0.78},
              {'id': 'paved-forecourt', 'x': 0.5, 'y': 0.416}]}

LIVING = {'room_m': [4.5, 5.5], 'room_height_m': 2.6, 'objects': [
    {'id': 'oatmeal-sofa', 'label': 'Oatmeal three-seat sofa', 'x': 0.11, 'y': 0.49, 'z': 0.15, 'width_x': 0.21,
     'depth_y': 0.36, 'height_m': 0.85, 'facing_degrees_y': 90},
    {'id': 'sage-ottoman', 'label': 'Sage velvet ottoman', 'x': 0.66, 'y': 0.59, 'z': 0.08, 'width_x': 0.1,
     'depth_y': 0.08, 'height_m': 0.42, 'facing_degrees_y': 125}],
    'zones': [{'id': 'sofa-front-zone', 'x': 0.3, 'y': 0.49}]}


def placement_actor(name, anchor='', relation='at', target='', distance=0, gaze='', in_frame=True,
                    posture='standing', position='', pose=''):
    a = {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
         'placement': {'anchor': anchor, 'relation': relation, 'target': target, 'distance_m': distance,
                       'posture': posture}}
    if position:
        a['position'] = position
    if pose:
        a['pose'] = pose
    return a


def placement_panel(*actors, ref='Hall-View-From-Entrance', scale='MS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref], 'state': {'actors': list(actors)}, **extra}


def on(name, anchor, gaze='', **kw):
    return placement_actor(name, anchor, 'on', gaze=gaze, posture='seated', **kw)


def portico_refs(anchors):
    return {f'Portico-{v}': {'type': 'Outdoor', **({'anchor_points': anchors} if v == 'View-Primary' else {})}
            for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def blocking_actor(name, position, in_frame=True, **extra):
    return {'name': name, 'position': position, 'in_frame': in_frame, 'visual_ref': name, **extra}


def blocking_panel(*actors, ref=CAFE_ROOM, scale='WS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref], 'state': {'actors': list(actors)}, **extra}


def catacomb_shaft(steps_h=8.0, door_z=0.88, step_spot=(0.85, 0.3), steps_facing=-1):
    """Amontillado's catacomb stair: entered from the palazzo at its head, 8 m above the floor of a 3 x 5 m shaft."""
    return {'room_m': [3.0, 5.0], 'room_height_m': 10.3, 'objects': [
        {'id': 'upper-archway', 'label': 'Upper Archway', 'x': 0.5, 'y': 0.0, 'z': door_z, 'width_x': 0.33,
         'depth_y': 0.05, 'height_m': 2.2, 'opens': 'none', 'leaf_state': 'open'},
        {'id': 'central-newel-column', 'label': 'Central Newel Column', 'x': 0.5, 'y': 0.3, 'z': 0.5, 'width_x': 0.33,
         'depth_y': 0.2, 'height_m': 10.3},
        {'id': 'spiral-stone-steps', 'label': 'Spiral Stone Steps', 'x': 0.85, 'y': 0.3, 'z': 0.39, 'width_x': 0.3,
         'depth_y': 0.6, 'height_m': steps_h, 'facing_degrees_y': steps_facing},
    ], 'zones': [
        {'id': 'upper-steps-spot', 'label': 'Upper Steps Spot', 'x': step_spot[0], 'y': step_spot[1]},
        {'id': 'foot-landing', 'label': 'Foot Landing', 'x': 0.5, 'y': 0.8},
    ]}


def add_ref(root, name, kind="Room", png_bytes=None, desc="wide view"):
    ref_dir = Path(root) / "ref_thriller"
    ref_dir.mkdir(parents=True, exist_ok=True)
    slug = safe_name(name)
    info = {"name": name, "type": kind, "visual_desc": desc, "video_visual_desc": desc}
    (ref_dir / f"{slug}.json").write_text(json.dumps(info), encoding="utf-8")
    png = ref_dir / f"{slug}.png"
    png.write_bytes(png_bytes if png_bytes is not None else b"PNG" + name.encode())
    return ref_dir, info, png


def make_project(root, refs):
    project = Project(output_dir=Path(root) / "out", ref_dir=Path(root) / "ref_thriller",
                      panels_dir=Path(root) / "panels")
    project.character_info = {}
    project.character_images = {}
    for name, kind, png_bytes in refs:
        _, info, png = add_ref(root, name, kind, png_bytes)
        project.character_info[name] = info
        project.character_images[name] = str(png)
    return project


def write_variant(ref_dir, base_ref, base_png, key, image_bytes=b"VARIANT", qa_status="passed"):
    spec = parse_variation(key)
    png_path, json_path = variant_paths(ref_dir, base_ref, spec)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    png_path.write_bytes(image_bytes)
    sidecar = {
        "base_ref": base_ref,
        "variation": spec.key,
        "axes": spec.axes,
        "base_sha256": file_sha256(base_png),
        "image_sha256": file_sha256(png_path),
        "qa": {"status": qa_status, "summary": "ok"},
    }
    json_path.write_text(json.dumps(sidecar), encoding="utf-8")
    return png_path, json_path
