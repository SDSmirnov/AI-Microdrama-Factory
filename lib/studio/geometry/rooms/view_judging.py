"""Judges one room or outdoor view: its truth refs, aspect, scores."""
from __future__ import annotations
import json
from pathlib import Path

from PIL import Image

from lib.core.utils import rooftop, safe_name
from lib.studio.artist.room_views import zoom_crop_image
from lib.studio.geometry.blocking.view_choice import ACROSS_VIEWS, axial
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.views.anchor_prompt import _load_entrance_anchor_points, _anchor_visibility_block
from lib.studio.geometry.views.view_catalog import ZOOM_FACTOR, ZOOM_VIEWS
from lib.studio.geometry.views.view_geometry import _parse_room_dims, _view_aspect_ratio
from lib.studio.geometry.views.view_refs import OUTDOOR_TRUTH, base_name_of, style_anchor_png, with_design, with_sun
from lib.studio.qa import room_critic

VFE_SUFFIX = 'View-From-Entrance'
VTE_SUFFIX = 'View-To-Entrance'
DERIVED_SUFFIXES: tuple[str, ...] = tuple(
    suffix for suffix in room_critic._VIEW_TRUTH_SOURCES if suffix != VTE_SUFFIX
)


# ---------------------------------------------------------------------------
# Naming and view metadata
# ---------------------------------------------------------------------------
def truth_suffixes(view_suffix: str) -> list[str]:
    return list(room_critic._VIEW_TRUTH_SOURCES.get(view_suffix) or room_critic._OUTDOOR_TRUTH_SOURCES.get(view_suffix, []))


def truth_ref_paths(ref_dir: Path, view_name: str, view_suffix: str) -> list[tuple[str, Path]]:
    base = base_name_of(view_name, view_suffix)
    paths: list[tuple[str, Path]] = []
    for suffix in truth_suffixes(view_suffix):
        path = ref_dir / f"{safe_name(base + '-' + suffix)}.png"
        if path.exists():
            paths.append((suffix, path))
    return paths


# ---------------------------------------------------------------------------
# Geometry / aspect helpers
# ---------------------------------------------------------------------------
def expected_aspect_for(
    project,
    config: dict,
    view_name: str,
    view_suffix: str,
    view_data: dict,
) -> str | None:

    anchor_points = view_data.get('anchor_points') or _load_entrance_anchor_points(
        view_name, view_suffix, project
    )
    room_m = anchor_points.get('room_m') if isinstance(anchor_points, dict) else None
    if isinstance(room_m, (list, tuple)) and len(room_m) >= 2:
        dims = (float(room_m[0]), float(room_m[1]))
    else:
        dims = _parse_room_dims(view_data.get('visual_desc', ''))
    if not dims:
        return None
    room_h, _ = resolve_room_height_m(
        anchor_points if isinstance(anchor_points, dict) else {},
        view_data.get('visual_desc', ''),
    )
    return _view_aspect_ratio(view_suffix, dims, config, room_h)


def aspect_report(image_path: Path, expected_aspect: str | None) -> dict | None:
    """Return a mismatch report without changing anything on disk."""
    if not expected_aspect:
        return None
    try:
        exp_w, exp_h = (int(part) for part in expected_aspect.split(':'))
    except (ValueError, ZeroDivisionError):
        return None
    with Image.open(image_path) as img:
        actual = img.width / img.height
        size = (img.width, img.height)
    expected = exp_w / exp_h
    if abs(actual / expected - 1.0) <= 0.12:
        return None
    return {
        'expected': expected_aspect,
        'expected_ratio': round(expected, 3),
        'actual_size': list(size),
        'actual_ratio': round(actual, 3),
        'message': (
            f"{image_path.name} is {size[0]}x{size[1]} ({actual:.2f}:1); "
            f"physical room proportions require {expected_aspect} ({expected:.2f}:1)."
        ),
    }


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

# A view down a long space shows its wall fixtures past mid-depth small and foreshortened; the judge failed corridors
# attempt after attempt on where along a wall a far locker, intercom or handrail sat (Lincor home and battleship
# corridors: every issue an order along the wall), and each re-render moved other fixtures instead.
LONG_SPACE_RULE = ("\n\nLONG SPACE: this view looks down a space at least twice as deep as it is wide. Past the middle of "
                   "its depth, judge each wall fixture by its wall side, its order along that wall and that it is there "
                   "at all; a shift along the wall that keeps that order, or a size changed by foreshortening, is at "
                   "most a minor issue, never a geometry or architecture failure.")


def _long_space_rule(project, view_name: str, suffix: str) -> str:
    """LONG_SPACE_RULE for a view along an `axial` room (its side-wall views are never rendered), else ''."""
    if suffix in ACROSS_VIEWS or suffix not in (VFE_SUFFIX, VTE_SUFFIX, *DERIVED_SUFFIXES):
        return ''
    base = view_name[:-len(suffix)].rstrip('-')
    return LONG_SPACE_RULE if axial(base, lambda name: _ref_json(project, name)) else ''


def _ref_json(project, name: str) -> dict:
    """A ref's JSON from disk ({} when missing or unreadable): another process step may have just written it."""
    try:
        return json.loads((project.ref_dir / f"{safe_name(name)}.json").read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _has_floor_plan(project, view_name: str, view_suffix: str) -> bool:
    base = base_name_of(view_name, view_suffix)
    vfe = _ref_json(project, f"{base}-{VFE_SUFFIX}")
    return bool(vfe.get('floor_plan'))


def evaluate_view(
    project,
    llm,
    view_name: str,
    view_data: dict,
    view_suffix: str,
    image_path: Path,
    config: dict,
    threshold: int = room_critic.ROOM_QA_PASS_THRESHOLD,
) -> dict:
    """Run the vision judge on one image, with the view's truth refs attached."""

    desc = with_design(view_data, view_data.get('visual_desc', '')) + _long_space_rule(project, view_name, view_suffix)
    if view_suffix in (VFE_SUFFIX, OUTDOOR_TRUTH):
        style = {'complex_name': view_data.get('complex', '')}
        if anchor := style_anchor_png(project, view_data):
            with Image.open(anchor) as a:
                style['style_img'] = a.copy()
    if view_suffix == VFE_SUFFIX:
        sketch, sketch_img = project.ref_dir / f"{safe_name(view_name)}.sketch.png", None
        if view_data.get('floor_plan') and sketch.exists():
            with Image.open(sketch) as s:
                sketch_img = s.copy()
        with Image.open(image_path) as img:
            return room_critic.analyze_room_description(
                llm, img.copy(), desc, view_data.get('room_vocabulary'), threshold, sketch_img=sketch_img, **style)
    if view_suffix == OUTDOOR_TRUTH:
        anchors = view_data.get('anchor_points')
        desc = with_sun(project, view_name, desc, anchors, view_suffix)
        frame = '' if rooftop(view_name) or not anchors else _anchor_visibility_block(  # the render's own block
            anchors, view_suffix, camera_inset_m=0.0, room_height_m=resolve_room_height_m(anchors, desc)[0])
        with Image.open(image_path) as img:
            return room_critic.analyze_outdoor_description(llm, img.copy(), desc, threshold, rooftop=rooftop(view_name),
                                                      frame_block=frame, **style)

    truth_paths = truth_ref_paths(project.ref_dir, view_name, view_suffix)
    if not truth_paths:
        return room_critic.normalize_room_view_qa({
            'api_error': True,
            'error': f'no truth PNGs for {view_name}',
            'issues': [{
                'category': 'architecture',
                'severity': 'high',
                'object': 'truth views',
                'expected': ', '.join(truth_suffixes(view_suffix)),
                'observed': 'missing PNGs',
            }],
        }, pass_threshold=threshold, api_error=True)

    is_zoom = view_suffix in ZOOM_VIEWS
    source_views: list[tuple[str, Image.Image]] = []
    opened: list[Image.Image] = []
    try:
        for suffix, path in truth_paths:
            if is_zoom:
                crop = zoom_crop_image(path, float(view_data.get('zoom_factor') or ZOOM_FACTOR))
                opened.append(crop)
                source_views.append((f"{suffix} (2× centre crop)", crop))
            else:
                img = Image.open(path)
                opened.append(img)
                source_views.append((suffix, img.copy()))

        with Image.open(image_path) as img:
            view_img = img.copy()

        sketch_img = None
        if view_suffix != VTE_SUFFIX or _has_floor_plan(project, view_name, view_suffix):
            sketch_path = project.ref_dir / f"{safe_name(view_name)}.sketch.png"
            if sketch_path.exists():
                sketch_img = Image.open(sketch_path)
                opened.append(sketch_img)

        anchor_points = view_data.get('anchor_points') or _load_entrance_anchor_points(
            view_name, view_suffix, project
        )
        result = room_critic.analyze_room_view(
            llm=llm,
            view_img=view_img,
            source_views=source_views,
            view_suffix=view_suffix,
            visual_desc=with_sun(project, view_name, desc, anchor_points, view_suffix),
            threshold=threshold,
            anchor_points=anchor_points or None,
            expected_aspect=expected_aspect_for(
                project, config, view_name, view_suffix, view_data
            ),
            sketch_img=sketch_img,
        )
        return result
    finally:
        for img in opened:
            img.close()
