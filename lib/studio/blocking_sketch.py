"""Panel blocking for cars and anchored rooms/outdoor locations, and its 3D sketches.

Sketches are cached in <ref_dir>/.blocking_sketches/ by spec hash and rendered through render3d.
"""
import dataclasses
import functools
import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from lib.core.utils import safe_name
from lib.studio import room_blocking, vehicle_geometry
from lib.studio.blocking import is_aerial
from lib.studio.render3d.factory import commit_sidecar, get_engine
from lib.studio.render3d.shapes import car_scene, room_scenes
from lib.studio.room_blocking import RoomBlocking

logger = logging.getLogger(__name__)

SKETCH_VERSION = 6  # bump when the sketch geometry or engine output changes for the same spec
_RENDER_LOCK = threading.Lock()  # panel workers share cache files; one render batch at a time


def panel_blocking(panel: dict, scene: dict | None, lookup, aspect: str = '9:16', images: dict | None = None):
    """Car blocking for vehicle interiors, else room/outdoor blocking from anchors, else None.
    A wide shot from above gets no room blocking: its eye-level sketch would override the text's camera.
    `images` (ref name → PNG) widens a sketch to its room, outdoor or car-interior view's proportions."""
    b = (vehicle_geometry.panel_blocking(panel, scene, lookup, aspect)
         or (None if is_aerial(panel) else room_blocking.panel_blocking(panel, scene, lookup, aspect)))
    view = f'{b.location}-{b.suffix}' if isinstance(b, RoomBlocking) else b.view if b else None
    stored = (panel.get('location_references') or [None])[0]
    if isinstance(b, RoomBlocking) and stored and stored != view:
        logger.warning(f"    ⚠️  P{panel.get('panel_index')}: stored view {stored}, blocking computes {view}; "
                       f"re-run positions --write to store it")
    if png := (images or {}).get(view):
        with Image.open(png) as img:
            b = dataclasses.replace(b, view_aspect=img.width / img.height)
    return b


_EDGE_PX = 2  # half the frame band's edge line


def _mark_frame(path: Path, frame_px: int) -> None:
    """Dim the widened sketch outside its central frame band."""
    with Image.open(path) as src:
        img = src.convert('RGB')
    x0 = (img.width - frame_px) // 2
    x1 = x0 + frame_px
    out = Image.blend(img, Image.new('RGB', img.size, 'white'), 0.55)
    out.paste(img.crop((x0, 0, x1, img.height)), (x0, 0))
    draw = ImageDraw.Draw(out)
    for x in (x0, x1 - 1):
        draw.line([(x, 0), (x, img.height)], fill='black', width=2 * _EDGE_PX)
    out.save(path)


def layer_mode() -> bool:
    """AI_MANNEQUIN_LAYER=1 (A/B test): a room or outdoor panel renders from IMAGE 1 the location view, IMAGE 2 the
    blocking sketch, IMAGE 3 the mannequin layer (mannequin_layer), then the references."""
    return os.getenv('AI_MANNEQUIN_LAYER', '').strip() == '1'


@dataclasses.dataclass(frozen=True)
class Layer:
    """The mannequin layer of a room blocking: its mannequins alone, on the location view's projection."""
    blocking: RoomBlocking


LAYER_KEY = 4  # luminance difference (0-255) between the renders with and without mannequins that marks a mannequin
LAYER_SATURATION = 90  # of 255: mannequin colours are saturated (vehicle_geometry.MANNEQUIN_COLORS ≥ 0.67), lines grey
LAYER_REACH_PX = 5  # a mannequin's own outline lies this close to its colour


def _layer(staged: Path, bare: Path) -> None:
    """staged becomes the mannequins alone: opaque where the render with them differs from the one without and lies on
    or beside a mannequin colour, black and transparent elsewhere, so the furniture in front of a person hides them as
    in the view. Lines the engine redraws elsewhere are dropped (Blender's Freestyle re-chained the street curbs)."""
    with Image.open(staged) as a, Image.open(bare) as b:
        full, empty = a.convert('RGB'), b.convert('RGB')
    diff = ImageChops.difference(full, empty).convert('L').point(lambda v: 255 if v > LAYER_KEY else 0)
    coloured = ImageChops.multiply(full.convert('HSV').getchannel('S').point(lambda v: 255 if v > LAYER_SATURATION else 0),
                                   diff)
    mask = ImageChops.multiply(diff, coloured.filter(ImageFilter.MaxFilter(2 * LAYER_REACH_PX + 1)))
    out = Image.composite(full, Image.new('RGB', full.size), mask)
    out.putalpha(mask)
    out.save(staged)


def mannequin_layer(b, ref_dir: Path, blender_cmd: str = 'blender') -> Path | None:
    """The room blocking's cached mannequin layer, or None: a car, no engine, or nobody it shows on the view."""
    if not isinstance(b, RoomBlocking):
        return None
    path = panel_sketch(Layer(b), ref_dir, blender_cmd)
    if path is None:
        return None
    with Image.open(path) as img:
        return path if img.getchannel('A').getbbox() else None


def block_text(b, with_sketch: bool = False, image: int = 1, band: bool = True) -> str:
    """image: the sketch's place among the render's images; band: False when the sketch was cropped to its frame."""
    if isinstance(b, RoomBlocking):
        return room_blocking.blocking_block(b, with_sketch, b.colors(), image, band)
    return vehicle_geometry.blocking_block(b, with_sketch, band)


def frames_across(b) -> float:
    """Sketch width over frame width (1: the sketch is the frame)."""
    return room_blocking.sketch_width(b) if isinstance(b, RoomBlocking) else b.sketch_width


def crop_mode() -> bool:
    """AI_SKETCH_CROP=1 (A/B test): the render gets the sketch cropped to its frame band, not the whole widened
    sketch: close shots rendered a step or more loose (Billionaire S1: CU and ECU drawn as MS), as if the model drew
    the dimmed cabin around the frame too."""
    return os.getenv('AI_SKETCH_CROP', '').strip() == '1'


def frame_crop(img: Image.Image, across: float) -> Image.Image:
    """The sketch's central frame band (`_mark_frame`), inside its black edge lines."""
    if across <= 1:
        return img
    frame = round(img.width / across)
    x0 = (img.width - frame) // 2
    return img.crop((x0 + 2 * _EDGE_PX, 0, x0 + frame - 2 * _EDGE_PX, img.height))


def label(b) -> str:
    if isinstance(b, Layer):
        return f'{label(b.blocking)} layer'
    return f'{b.location} {b.suffix}' if isinstance(b, RoomBlocking) else f'{b.vehicle} {b.shot}'


def _spec(b) -> dict:
    if isinstance(b, Layer):
        return room_blocking.layer_spec(b.blocking)
    return room_blocking.sketch_spec(b) if isinstance(b, RoomBlocking) else vehicle_geometry.sketch_spec(b)


def sketch_dir(ref_dir: Path) -> Path:
    return Path(ref_dir) / '.blocking_sketches'


def sketch_path(ref_dir: Path, b) -> Path:
    engine = get_engine().name  # engines draw differently: never serve one engine's sketch to the other
    digest = hashlib.sha1(json.dumps([SKETCH_VERSION, engine, _spec(b)], sort_keys=True).encode()).hexdigest()[:12]
    room = b.blocking if isinstance(b, Layer) else b
    kind = (room.suffix + ('-layer' if room is not b else '') if isinstance(room, RoomBlocking)
            else b.shot.replace(':', '-').replace('>', '-to-'))
    name = room.location if isinstance(room, RoomBlocking) else b.vehicle
    return sketch_dir(ref_dir) / f'{safe_name(name)}--{kind}--{digest}.png'


def render_blockings(blockings: list, ref_dir: Path, blender_cmd: str = 'blender', force: bool = False) -> dict:
    """Render every missing sketch in one engine batch; PNGs land only when the batch succeeds. Returns blocking → path."""
    with _RENDER_LOCK:
        targets = {b: sketch_path(ref_dir, b) for b in blockings}
        todo = {path: b for b, path in targets.items() if force or not path.exists()}
        if not todo:
            return targets
        engine = get_engine(blender_cmd=blender_cmd)
        if not engine.available():
            raise RuntimeError(f'render engine {engine.name!r} is not available; blocking sketches need it')
        with tempfile.TemporaryDirectory(prefix='blocking-sketches-') as tmp:
            tmp_dir = Path(tmp)
            specs = {path: _spec(b) for path, b in todo.items()}
            layers = [path for path, b in todo.items() if isinstance(b, Layer)]
            engine.render([(room_scenes(spec)[0] if isinstance(todo[path], (RoomBlocking, Layer)) else car_scene(spec),
                            tmp_dir / path.name) for path, spec in specs.items()]
                          + [(room_scenes({**specs[path], 'views': [{**specs[path]['views'][0], 'mannequins': []}]})[0],
                              tmp_dir / f'bare-{path.name}') for path in layers])
            for path in layers:
                _layer(tmp_dir / path.name, tmp_dir / f'bare-{path.name}')
            sketch_dir(ref_dir).mkdir(parents=True, exist_ok=True)
            for path, spec in specs.items():
                staged = tmp_dir / path.name
                if band := (spec.get('views') or [spec])[0].get('frame_width_px'):
                    _mark_frame(staged, band)
                tmp_target = path.with_name(f'{path.name}.{os.getpid()}.tmp')
                shutil.copyfile(staged, tmp_target)
                tmp_target.replace(path)
                commit_sidecar(staged, path)
        logger.info(f'  🎭 Rendered {len(todo)} blocking sketch(es) into {sketch_dir(ref_dir)}')
        return targets


@functools.cache
def _warn_no_engine(name: str) -> None:
    logger.warning(f'  ⚠️  Render engine {name!r} unavailable: no blocking sketches (AI_RENDER3D=auto uses pyvista)')


def panel_sketch(b, ref_dir: Path, blender_cmd: str = 'blender') -> Path | None:
    """Cached sketch, rendered on demand; None without Blender or on failure (the text block still applies)."""
    if b is None:
        return None
    path = sketch_path(ref_dir, b)
    if path.exists():
        return path
    engine = get_engine(blender_cmd=blender_cmd)
    if not engine.available():
        _warn_no_engine(engine.name)
        return None
    try:
        return render_blockings([b], ref_dir, blender_cmd)[b]
    except RuntimeError as exc:
        logger.warning(f'  ⚠️  Blocking sketch failed ({label(b)}): {exc}')
        return None


def scene_blockings(scenes: list[dict], lookup, aspect: str, scene_filter: int | None = None,
                    images: dict | None = None) -> list[tuple]:
    out = []
    for scene in scenes:
        if scene_filter is not None and scene.get('scene_id') != scene_filter:
            continue
        for panel in scene.get('panels', []):
            b = panel_blocking(panel, scene, lookup, aspect, images)
            if b:
                out.append((scene['scene_id'], panel['panel_index'], b))
    return out


def write_index(path: Path, found: list[tuple], paths: dict, root: Path) -> None:
    """Panel → sketch map for viewers; derived, regenerated by blocking-sketches."""
    index = {f'S{sid:03d}_P{pid:02d}': os.path.relpath(paths[b], root) for sid, pid, b in found if b in paths}
    scenes = {f'S{sid:03d}_' for sid, _, _ in found}
    if path.exists():  # one scene's run keeps the other scenes' entries (blocking-sketches 1 dropped scenes 2-5)
        index = {**{k: v for k, v in json.loads(path.read_text(encoding='utf-8')).items() if k[:5] not in scenes},
                 **index}
    path.write_text(json.dumps(index, indent=2, sort_keys=True), encoding='utf-8')
