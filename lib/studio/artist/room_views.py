"""Split Room/Vehicle/Outdoor refs into per-view JSONs (room-views and refs render them)."""
import json
import logging

from pathlib import Path

from lib.core.project import Project
from lib.core.utils import atomic_write, safe_name
from lib.llm.base import BaseLLM
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.geometry.views.view_catalog import (
    ZOOM_FACTOR, ZOOM_SUFFIX, ZOOM_VIEWS, _ensure_view_metadata, _MULTIPANEL_MARKERS, _OUTDOOR_VIEWS, _ROOFTOP_VIEWS,
    _ROOM_VIEWS, _truth_ref_suffixes, _VEHICLE_VIEWS, _view_logline, outdoor_views,
)
from lib.studio.geometry.views.view_geometry import _parse_room_dims

logger = logging.getLogger(__name__)


def derived_desc(source_desc: str, view_instruction: str) -> str:
    """A new view's description from its source view's: the source names its own camera ("from the entrance
    looking toward the far wall"), so this view's camera leads and is marked as the one that counts."""
    return (f"CAMERA FOR THIS VIEW (overrides any camera position or direction in the description below): "
            f"{view_instruction}\n\n{source_desc}")


def remake_room_refs(llm: BaseLLM, project: Project):
    """Write the per-view JSONs of every place: no PNGs, no QA (room-views and refs render them).

    1. Monolithic Room/Vehicle/Outdoor refs (no view suffix) — split into all views.
    2. Rooms missing some of their views (one cast before Center-To-Left/Right) — derived from their View-From-Entrance.
    3. Outdoor places missing station views — derived from their View-Primary.

    All room views use View-From-Entrance as style_reference for material consistency.
    Original combined ref JSON/PNG are left untouched (not deleted).
    """
    load_character_refs(project)

    all_view_suffixes = {v[0] for v in _ROOM_VIEWS + _VEHICLE_VIEWS + _OUTDOOR_VIEWS + _ROOFTOP_VIEWS} | ZOOM_VIEWS.keys()

    # Case 1: monolithic refs — split into all views
    to_split = [
        (name, info)
        for name, info in project.character_info.items()
        if info.get('type') in ('Room', 'Vehicle', 'Outdoor')
        and not any(name.endswith(f'-{s}') for s in all_view_suffixes)
    ]

    # Case 2: rooms that have View-From-Entrance but are missing some of their views.
    # Identify base names from existing View-From-Entrance refs.
    _entrance_suffix = 'View-From-Entrance'
    to_upgrade: list[tuple[str, dict]] = []
    for name, info in project.character_info.items():
        if info.get('type') == 'Room' and name.endswith(f'-{_entrance_suffix}'):
            base = name[: -(len(_entrance_suffix) + 1)]
            missing = [
                (suffix, instr) for suffix, instr in _ROOM_VIEWS
                if suffix != _entrance_suffix
                and not (project.ref_dir / f"{safe_name(f'{base}-{suffix}')}.json").exists()
            ]
            if missing:
                to_upgrade.append((base, info, missing))  # type: ignore[arg-type]

    # Case 3: outdoor locations (older two-view casts) missing some of their views (a rooftop: its edge views).
    to_complete = [
        (name, info, [(s, i) for s, i in outdoor_views(name)[1:]
                      if not (project.ref_dir / f"{safe_name(name[:-len('View-Primary')] + s)}.json").exists()])
        for name, info in list(project.character_info.items())
        if info.get('type') == 'Outdoor' and name.endswith('-View-Primary')
    ]
    to_complete = [item for item in to_complete if item[2]]

    if not to_split and not to_upgrade and not to_complete:
        logger.info("  ✅ All room views are up to date.")
        return

    logger.info(f"  📋 {len(to_split)} ref(s) to split, {len(to_upgrade)} room(s) to upgrade.")

    for name, info in to_split:
        rtype = info['type']
        views = (_ROOM_VIEWS if rtype == 'Room' else _VEHICLE_VIEWS if rtype == 'Vehicle'
                 else outdoor_views(name))

        orig_desc = info['visual_desc']
        is_multipanel = any(m in orig_desc.lower() for m in _MULTIPANEL_MARKERS)
        if is_multipanel:
            logger.info(f"  🔍 Multi-panel visual_desc detected for {name} — will use LLM to extract per-view descriptions")

        # Parse room dimensions once for aspect ratio selection
        dims = _parse_room_dims(orig_desc) if rtype == 'Room' else None

        for view_suffix, view_instruction in views:
            view_name = f"{name}-{view_suffix}"
            view_json_path = project.ref_dir / f"{safe_name(view_name)}.json"

            if view_json_path.exists():
                logger.info(f"  ⏭  Skip JSON {view_name} (exists)")
                try:
                    existing = json.loads(view_json_path.read_text(encoding='utf-8'))
                    if _ensure_view_metadata(existing):
                        atomic_write(view_json_path, json.dumps(existing, indent=2, ensure_ascii=False))
                    project.character_info[view_name] = existing
                except Exception as e:
                    logger.warning(f"⚠️  Unreadable {view_json_path.name}: {e}")
            else:
                if is_multipanel:
                    view_desc = _extract_view_desc(orig_desc, view_suffix, view_instruction, llm)
                else:
                    view_desc = derived_desc(orig_desc, view_instruction)
                # every derived room or outdoor view takes its materials from the truth view
                style_ref = f"{name}-{views[0][0]}" if view_suffix != views[0][0] and rtype != 'Vehicle' else ''
                new_ref: dict = {
                    'name': view_name,
                    'logline_subject_info': _view_logline(info.get('logline_subject_info', ''), view_suffix),
                    'visual_desc': view_desc,
                    'video_visual_desc': info.get('video_visual_desc', ''),
                    'type': rtype,
                    'style_reference': style_ref,
                }
                if dims and rtype == 'Room':
                    new_ref['room_dims'] = list(dims)
                if rtype == 'Room':
                    new_ref['truth_refs'] = _truth_ref_suffixes(view_suffix)
                    new_ref['qa_corrections'] = []
                    if view_suffix != 'View-From-Entrance':
                        new_ref['qa'] = {'status': 'pending'}
                view_json_path.write_text(json.dumps(new_ref, indent=2, ensure_ascii=False), encoding='utf-8')
                project.character_info[view_name] = new_ref
                logger.info(f"  ✅ Created JSON: {view_name}")

        logger.info(f"  ✅ Split complete: {name} → {len(views)} views")
        # Clear any stale needs_regenerate from the monolithic ref — it's superseded by views.
        if info.get('needs_regenerate'):
            mono_json_path = project.ref_dir / f"{safe_name(name)}.json"
            info.pop('needs_regenerate')
            atomic_write(mono_json_path, json.dumps(info, indent=2, ensure_ascii=False))

    # Case 2: upgrade rooms that have View-From-Entrance but are missing new views.
    for base, entrance_info, missing_views in to_upgrade:
        entrance_ref_name = f"{base}-{_entrance_suffix}"
        logger.info(f"  🔄 Upgrading {base}: adding {len(missing_views)} missing view(s)")

        orig_desc = entrance_info['visual_desc']
        is_multipanel = any(m in orig_desc.lower() for m in _MULTIPANEL_MARKERS)
        dims = _parse_room_dims(orig_desc)

        for view_suffix, view_instruction in missing_views:
            view_name = f"{base}-{view_suffix}"
            view_json_path = project.ref_dir / f"{safe_name(view_name)}.json"

            if not view_json_path.exists():
                if is_multipanel:
                    view_desc = _extract_view_desc(orig_desc, view_suffix, view_instruction, llm)
                else:
                    view_desc = derived_desc(orig_desc, view_instruction)
                new_ref: dict = {
                    'name': view_name,
                    'logline_subject_info': _view_logline(entrance_info.get('logline_subject_info', ''), view_suffix),
                    'visual_desc': view_desc,
                    'video_visual_desc': entrance_info.get('video_visual_desc', ''),
                    'type': 'Room',
                    'style_reference': entrance_ref_name,
                }
                if dims:
                    new_ref['room_dims'] = list(dims)
                new_ref['truth_refs'] = _truth_ref_suffixes(view_suffix)
                new_ref['qa_corrections'] = []
                if view_suffix != 'View-From-Entrance':
                    new_ref['qa'] = {'status': 'pending'}
                view_json_path.write_text(json.dumps(new_ref, indent=2, ensure_ascii=False), encoding='utf-8')
                project.character_info[view_name] = new_ref
                logger.info(f"  ✅ Created JSON: {view_name}")
            else:
                try:
                    existing = json.loads(view_json_path.read_text(encoding='utf-8'))
                    if _ensure_view_metadata(existing):
                        atomic_write(view_json_path, json.dumps(existing, indent=2, ensure_ascii=False))
                    project.character_info[view_name] = existing
                except Exception as e:
                    logger.warning(f"⚠️  Unreadable {view_json_path.name}: {e}")

        logger.info(f"  ✅ Upgrade complete: {base}")

    for primary, info, missing in to_complete:
        base = primary[: -len('View-Primary')]
        logger.info(f"  🔄 Adding {len(missing)} station view(s) to {base[:-1]}")
        for view_suffix, view_instruction in missing:
            view_name = f"{base}{view_suffix}"
            new_ref = {
                'name': view_name,
                'logline_subject_info': _view_logline(info.get('logline_subject_info', ''), view_suffix),
                'visual_desc': derived_desc(info['visual_desc'], view_instruction),
                'video_visual_desc': info.get('video_visual_desc', ''),
                'type': 'Outdoor',
                'style_reference': primary,
            }
            atomic_write(project.ref_dir / f"{safe_name(view_name)}.json", json.dumps(new_ref, indent=2, ensure_ascii=False))
            project.character_info[view_name] = new_ref
            logger.info(f"  ✅ Created JSON: {view_name}")

    logger.info("  ✅ Room views split.")


def zoom_crop_image(parent_png: Path, factor: float = ZOOM_FACTOR):
    """Return a centre crop of ``parent_png`` matching a ``factor``× optical zoom (1/factor of width and height)."""
    from PIL import Image
    with Image.open(parent_png) as img:
        img.load()
        w, h = img.size
        cw = max(1, round(w / factor))
        ch = max(1, round(h / factor))
        left = (w - cw) // 2
        top = (h - ch) // 2
        return img.crop((left, top, left + cw, top + ch)).convert('RGB')


def _copy_if_present(src: dict, dst: dict, keys: tuple[str, ...]) -> None:
    for key in keys:
        if key in src:
            dst[key] = src[key]


def create_zoom_view(project: Project, base: str, parent_suffix: str, *, force: bool = False) -> Path | None:
    """Create an optional on-demand 2× zoom ref JSON for an outdoor view ``{base}-{parent_suffix}``.

    Never called automatically by casting or remake_room_refs. Returns the written JSON path,
    or the existing path if it already exists and ``force`` is False, or None if invalid/missing parent.
    """
    zoom_suffix = f"{parent_suffix}-{ZOOM_SUFFIX}"
    if zoom_suffix not in ZOOM_VIEWS:
        valid = ', '.join(ZOOM_VIEWS.values())
        logger.error(f"  ❌ Unsupported zoom parent view {parent_suffix!r} (valid: {valid})")
        return None
    parent_name = f"{base}-{parent_suffix}"
    parent_path = project.ref_dir / f"{safe_name(parent_name)}.json"
    if not parent_path.exists():
        logger.error(f"  ❌ Parent view JSON not found: {parent_path}")
        return None
    try:
        parent = json.loads(parent_path.read_text(encoding='utf-8'))
    except Exception as exc:
        logger.error(f"  ❌ Unreadable {parent_path}: {exc}")
        return None
    if parent.get('type') != 'Outdoor':
        logger.error(f"  ❌ {parent_name} is type {parent.get('type')!r}, not 'Outdoor'")
        return None

    zoom_name = f"{base}-{zoom_suffix}"
    zoom_path = project.ref_dir / f"{safe_name(zoom_name)}.json"
    if zoom_path.exists() and not force:
        logger.info(f"  ⏭  Skip JSON {zoom_name} (exists)")
        try:
            project.character_info[zoom_name] = json.loads(zoom_path.read_text(encoding='utf-8'))
        except Exception as exc:
            logger.warning(f"  ⚠️  Unreadable {zoom_path.name}: {exc}")
        return zoom_path

    instruction = (
        f"2× telephoto zoom (centre 50%×50% crop) from the exact same camera position and heading as "
        f"{parent_suffix}. Keep every structure, seat row, bench, opening, material, colour, lighting fixture "
        f"and angle identical to {parent_suffix}; only resolve detail at twice the scale."
    )
    new_ref: dict = {
        'name': zoom_name,
        'logline_subject_info': _view_logline(parent.get('logline_subject_info', ''), zoom_suffix),
        'visual_desc': derived_desc(parent.get('visual_desc', ''), instruction),
        'video_visual_desc': parent.get('video_visual_desc', ''),
        'type': 'Outdoor',
        'style_reference': parent_name,
        'zoom_of': parent_name,
        'zoom_factor': ZOOM_FACTOR,
        'truth_refs': [parent_suffix],
        'qa_corrections': [],
        'qa': {'status': 'pending'},
    }
    _copy_if_present(
        parent,
        new_ref,
        ('room_vocabulary', 'ground', 'medium', 'complex', 'complex_design', 'style_anchor', 'setting', 'bible_key'),
    )
    atomic_write(zoom_path, json.dumps(new_ref, indent=2, ensure_ascii=False))
    project.character_info[zoom_name] = new_ref
    logger.info(f"  ✅ Created JSON: {zoom_name}")
    return zoom_path


def crop_zoom_view(project: Project, base: str, parent_suffix: str, *, force: bool = False) -> Path | None:
    """Write a deterministic 2× centre-crop PNG for ``{base}-{parent_suffix}-Zoom-2x`` from its parent PNG."""
    zoom_suffix = f"{parent_suffix}-{ZOOM_SUFFIX}"
    if zoom_suffix not in ZOOM_VIEWS:
        return None
    parent_name = f"{base}-{parent_suffix}"
    parent_png = project.ref_dir / f"{safe_name(parent_name)}.png"
    if not parent_png.exists():
        logger.error(f"  ❌ Parent view PNG not found: {parent_png}")
        return None
    zoom_name = f"{base}-{zoom_suffix}"
    zoom_png = project.ref_dir / f"{safe_name(zoom_name)}.png"
    if zoom_png.exists() and not force:
        logger.info(f"  ⏭  Skip PNG {zoom_name} (exists)")
        return zoom_png
    cropped = zoom_crop_image(parent_png, ZOOM_FACTOR)
    try:
        cropped.save(zoom_png)
    finally:
        cropped.close()
    project.character_images[zoom_name] = str(zoom_png)
    zoom_json = project.ref_dir / f"{safe_name(zoom_name)}.json"
    if zoom_json.exists():
        try:
            data = json.loads(zoom_json.read_text(encoding='utf-8'))
            data.pop('needs_regenerate', None)
            atomic_write(zoom_json, json.dumps(data, indent=2, ensure_ascii=False))
            project.character_info[zoom_name] = data
        except Exception as exc:
            logger.warning(f"  ⚠️  Could not clear needs_regenerate on {zoom_json.name}: {exc}")
    logger.info(f"  ✅ Cropped 2× PNG: {zoom_png}")
    return zoom_png


_VIEW_DESC_SCHEMA = {
    'type': 'object',
    'properties': {'visual_desc': {'type': 'string'}},
    'required': ['visual_desc'],
}


def _extract_view_desc(original_desc: str, view_suffix: str, view_instruction: str,
                       llm: BaseLLM) -> str:
    """Use LLM to extract a clean single-panel visual description for one view.

    Called only when original_desc contains multi-panel layout markers.
    Returns the rewritten description, or original_desc on failure.
    """
    prompt = (
        f"The following room reference has a multi-panel visual_desc that describes "
        f"multiple camera angles (e.g. TOP/BOTTOM or left/right panels) in one block.\n\n"
        f"original visual_desc:\n{original_desc}\n\n"
        f"Extract and rewrite ONLY the part relevant to this single view:\n"
        f"View: {view_suffix}\nView instruction: {view_instruction}\n\n"
        f"Rules:\n"
        f"- Return a single coherent paragraph describing only this one camera angle.\n"
        f"- Remove all multi-panel layout language (TOP, BOTTOM, panels, etc.).\n"
        f"- Keep all specific details: furniture, materials, colours, lighting, props.\n"
        f"- Do NOT add new details not present in the original.\n"
        f"Return JSON: {{\"visual_desc\": \"...\"}}"
    )
    try:
        result = llm.make_json(prompt, schema=_VIEW_DESC_SCHEMA)
        desc = result.get('visual_desc', '').strip()
        if desc:
            return desc
    except Exception as e:
        logger.warning(f"  ⚠️  LLM view-desc extraction failed: {e}")
    return original_desc
