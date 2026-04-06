"""Shared render task runner and scene loading."""
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor

from lib.core.project import Project
from lib.studio.bible.ref_names import match_ref

logger = logging.getLogger(__name__)


def _run_render_tasks(render, tasks: list, describe, workers: int) -> None:
    """Run render(task) for every task in a thread pool and report the ones that raised.

    A bare executor.map() whose result is never read drops worker exceptions: the
    image is simply missing and nothing is logged.
    """
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [(task, executor.submit(render, task)) for task in tasks]
    failed = 0
    for task, future in futures:
        if future.exception() is not None:
            failed += 1
            logger.error(f"  ❌ Render crashed for {describe(task)}", exc_info=future.exception())
    if failed:
        logger.error(f"  ❌ {failed}/{len(tasks)} render task(s) crashed — see tracebacks above")


def _load_scenes(project: Project) -> list:
    """
    Load scenes from animation_metadata.json (single source of truth).
    Falls back to per-episode *_refined.json files if metadata doesn't exist yet.
    """
    meta_path = project.output_dir / "animation_metadata.json"
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding='utf-8'))
            scenes = data.get('scenes', [])
            logger.info(f"  📋 Loaded {len(scenes)} scene(s) from animation_metadata.json")
            return scenes
        except Exception as e:
            logger.warning(f"  ⚠️  Could not read animation_metadata.json: {e}")

    # Fallback: collect from per-episode refined files
    logger.warning("  ⚠️  animation_metadata.json not found, falling back to per-episode refined JSONs")
    scenes = []
    for json_path in sorted(project.output_dir.glob("animation_episode_scenes_*_refined.json")):
        try:
            data = json.loads(json_path.read_text(encoding='utf-8'))
            scenes.extend(data.get('scenes', []))
        except Exception as e:
            logger.warning(f"  ⚠️  Could not read {json_path}: {e}")
    return scenes


def unrendered_views(scenes: list, project: Project) -> list[str]:
    """location_references (and composite inner refs) with a JSON but no PNG: known_refs would drop them silently."""
    names = list(dict.fromkeys(
        r for s in scenes for p in s.get('panels', [])
        for r in [
            *(p.get('location_references') or []),
            *([(p.get('composite') or {}).get('inner_ref')]
              if isinstance(p.get('composite'), dict) else []),
        ]
        if isinstance(r, str) and r.strip()
    ))
    return [n for n in names if (ref := match_ref(n, project.character_info)) and ref not in project.character_images]


def require_rendered_views(scenes: list, project: Project) -> None:
    if missing := unrendered_views(scenes, project):
        logger.error(f"❌ Location views without a PNG: {', '.join(missing)}. Run `make room-views VIEWS=used` first.")
        sys.exit(2)


def known_refs(names: list[str], images: dict) -> list[str]:
    """Ref names for `names` in order, deduped, spelling variants resolved by match_ref ('Kennō' → 'Kenno');
    names with no ref (props never cast) are logged and dropped."""
    found = {n: match_ref(n, images) for n in dict.fromkeys(names)}
    if missing := [n for n, ref in found.items() if not ref]:
        logger.warning(f"  ⚠️  No ref for {missing}")
    return list(dict.fromkeys(ref for ref in found.values() if ref))


def _inset_label(ref, info: str) -> str:
    """What the inset is to the panel and where: a screen's picture, a window's far side, a scope's field of view."""
    at = f" ({ref.device_anchor.strip('[] ').replace('-', ' ')})" if ref.device_anchor else ''  # an id may be lettered
    if ref.composite_kind == 'screen':
        place = f"the picture shown on the screen{at}: flat in the screen's plane, cut by its edges, lit by its own glow"
    elif ref.composite_kind == 'optical':
        place = f"what the lens of the optical device{at} shows: it fills the device's field of view, nothing outside it"
    else:
        seen, side = ('what is', 'indoors') if ref.composite_mode == 'inside_out' else ('the interior', 'outside')
        place = f"{seen} seen through the window{at} from {side}: beyond the glass, cut by the window's frame"
    return (f"↑ INSET REFERENCE: \"{ref.name}\" — this is {place}. Match its content, layout and appearance exactly, "
            f"and draw it nowhere else; nobody in the panel stands in it.\n{info}\n")


OPTICAL_FRAME = ("The WHOLE panel is this place and its people seen through the optical device the panel names: its black mask "
                 "frames the picture, opaque to the panel's edges, with only the thin reticle the panel describes over it and "
                 "no digits or lettering. The device itself, hands and the viewer are not shown.\n")


def resolved_label(ref, info: str) -> str:
    """The label of a ref_resolver.ResolvedRef."""
    if ref.inset:
        return _inset_label(ref, info)
    label = _ref_label(ref.name, ref.ref_type, info, variation=ref.variation, variation_axes=ref.variation_axes,
                       fallback_variation=ref.fallback_variation, prior_shot=ref.prior_shot)
    return label + OPTICAL_FRAME if ref.composite_kind == 'optical' else label


def _ref_label(name: str, ref_type: str, info: str, *, variation: str | None = None,
               variation_axes: dict | None = None, fallback_variation: str | None = None,
               prior_shot: bool = False) -> str:
    """Return a type-aware annotation label that follows its reference image."""
    if prior_shot:
        return (f"↑ PRIOR SHOT — DETAILS REFERENCE: \"{name}\" — match set dressing, props, surfaces, "
                "lighting, and background details only from this earlier panel; do not copy people, "
                "poses, framing, or action. Canonical references above stay primary.\n"
                f"{info}\n")
    if variation:
        axes = ", ".join(f"{axis}={value}" for axis, value in (variation_axes or {}).items())
        detail = f" ({axes})" if axes else ""
        return (f"↑ SCENE ENVIRONMENT — VARIANT (VARIATION \"{variation}\"{detail}): \"{name}\" — match this "
                "location's architecture, geometry, landmarks and surface materials ONLY, and apply the "
                f"requested variation {variation}{detail} for season/weather/time/density/damage. Do NOT copy "
                "its camera distance, room-depth tunnel or apparent door/wall scale when a BLOCKING SKETCH is "
                "attached — camera distance and object scale in frame come strictly from the BLOCKING SKETCH "
                "and BLOCKING block. The description below names the place's ordinary light, weather and ground: where "
                "they differ, the variation wins.\n"
                f"{info}\n")
    if ref_type in ('Location', 'Room', 'Outdoor'):
        # the view was rendered once, in one light: copied, a midnight panel on the post came out in blue dusk and
        # with the village lamps lit after its blackout (CRAB S3P3/P8)
        label = (f"↑ SCENE ENVIRONMENT: \"{name}\" — match this location's architecture, wall/door design and surface "
                 "materials ONLY. Do NOT copy its camera distance, room-depth tunnel or apparent door/wall scale when "
                 "a BLOCKING SKETCH is attached — camera distance and object scale in frame come strictly from the "
                 "BLOCKING SKETCH and BLOCKING block. Its time of day, sky, light sources and exposure are not the "
                 "panel's: relight it by the panel's lighting (LIGHT line, lighting_master); a lamp, window or screen the "
                 "panel does not light stays dark.\n"
                 f"{info}\n")
    elif ref_type == 'Vehicle' and '-Interior-' in name:
        # An interior view has its own camera; copying it would override the panel's shot.
        label = (f"↑ VEHICLE INTERIOR: \"{name}\" — match materials, trim, colours and tint only; "
                 f"camera position and seat layout come from the panel description.\n{info}\n")
    elif ref_type in ('Object', 'Vehicle', 'Interface'):
        label = f"↑ PROP: \"{name}\" — match this object's appearance exactly.\n{info}\n"
    else:
        label = f"↑ CHARACTER: \"{name}\" — match face, hair, clothing exactly.\n{info}\n"
    if fallback_variation:
        label = label.rstrip() + (
            f"\nNOTE: requested variation {fallback_variation} is missing; using the base view as fallback.\n"
        )
    return label

