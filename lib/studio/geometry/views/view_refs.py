"""What a view ref's JSON says: its base name, the description it renders from, its QA state, whether a panel uses it."""
import hashlib
import json
import logging
from pathlib import Path

from lib.core.utils import safe_name
from lib.studio.geometry.blocking.place_lines import view_sun_line
from lib.studio.geometry.blocking.turn_views import scene_video_turn_refs, video_extra_turn_refs_enabled
from lib.studio.geometry.views.view_catalog import (
    ZOOM_VIEWS, _OUTDOOR_VIEWS, _ROOFTOP_VIEWS, _ROOM_VIEWS, _VIEW_CAMERA_PHRASES,
)
from lib.studio.qa import room_critic
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)


OUTDOOR_TRUTH = room_critic.OUTDOOR_TRUTH


def view_suffix_of(name: str) -> str | None:
    """Return the canonical room-view suffix for a ref name, if any."""
    for suffix, _ in _room_views():
        if name.endswith(f'-{suffix}'):
            return suffix
    return None


def base_name_of(name: str, suffix: str | None = None) -> str:
    suffix = suffix or view_suffix_of(name)
    if suffix and name.endswith(f'-{suffix}'):
        return name[: -(len(suffix) + 1)]
    return name


def _room_views() -> list[tuple[str, str]]:
    zoom_views = [(z, _VIEW_CAMERA_PHRASES[z]) for z in sorted(ZOOM_VIEWS, key=len, reverse=True)]
    return zoom_views + list(_ROOM_VIEWS) + list(_OUTDOOR_VIEWS) + _ROOFTOP_VIEWS[1:]


def with_design(view_data: dict, desc: str) -> str:
    """A complex member's description under its SHARED DESIGN (linked by casting, read at render time: never baked
    into visual_desc), so every member view's render and QA read the same text."""
    return '\n\n'.join(filter(None, [view_data.get('complex_design') or '', desc]))


def _qa_block(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8')).get('qa') or {}
    except (OSError, ValueError):
        return {}


def style_anchor_png(project, view_data: dict) -> Path | None:
    """The complex anchor's truth image that styles this truth view: only one that passed QA and is unchanged since
    (read from disk: wave 1 writes it while this process runs). None for the anchor itself and for non-members."""
    anchor = view_data.get('style_anchor') or ''
    if not anchor or anchor == view_data.get('name'):
        return None
    png = project.ref_dir / f"{safe_name(anchor)}.png"
    qa = _qa_block(project.ref_dir / f"{safe_name(anchor)}.json")
    score = (qa.get('scores') or {}).get('overall', room_critic.ROOM_QA_PASS_THRESHOLD)
    if png.exists() and qa.get('status') in DONE and score >= room_critic.ROOM_QA_FULL_REGEN_BELOW and qa.get('png_sha256') == _png_sha256(png):
        return png
    return None


def compose_render_desc(view_data: dict) -> str:
    """Compose the immutable description with its complex's shared design and persisted QA corrections."""
    desc = with_design(view_data, (view_data.get('visual_desc') or '').strip())
    corrections = [
        str(c).strip() for c in (view_data.get('qa_corrections') or []) if str(c).strip()
    ]
    if not corrections:
        return desc
    bullets = '\n'.join(f"- {correction}" for correction in corrections)
    return (
        f"{desc}\n\n"
        f"PERSISTED QA CORRECTIONS — these override the description where they conflict:\n"
        f"{bullets}"
    )


def with_sun(project, view_name: str, desc: str, anchor_points: dict | None, view_suffix: str) -> str:
    """An outdoor view's description plus its SUN line; every view takes the light from View-Primary's description."""
    primary = project.character_info.get(f"{base_name_of(view_name, view_suffix)}-{OUTDOOR_TRUTH}") or {}
    light = primary.get('visual_desc') or desc
    medium = primary.get('medium') or 'air'
    return '\n'.join(filter(None, [desc, view_sun_line(anchor_points, view_suffix, light, medium)]))


def _png_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


DONE = ('passed', 'accepted')  # QA is over for the PNG it hashed: `accepted` spent every attempt without passing


def used_views(project) -> set[str]:
    """Safe names of the views panels name in location_references (plus video turn refs when VIDEO_EXTRA_TURN_REFS=1)."""
    path = project.output_dir / 'animation_metadata.json'
    if not path.exists():
        logger.warning(f"  ⚠️  {path} not found: no screenplay, so no derived view is used yet")
        return set()
    meta = json.loads(path.read_text(encoding='utf-8'))
    scenes = meta.get('scenes', [])
    used = set()
    for s in scenes:
        for p in s.get('panels', []):
            used.update(safe_name(r) for r in p.get('location_references') or [] if r)
            comp = p.get('composite')
            if isinstance(comp, dict):
                inner = comp.get('inner_ref')
                if isinstance(inner, str) and inner.strip():
                    used.add(safe_name(inner.strip()))
    if video_extra_turn_refs_enabled():
        for s in scenes:
            for p in s.get('panels', []):
                for entry in p.get('video_location_references') or []:
                    slug = entry.get('ref') if isinstance(entry, dict) else entry
                    if slug:
                        used.add(safe_name(slug))
        if not getattr(project, 'character_info', None):
            load_character_refs(project)
        aspect = ((meta.get('config') or {}).get('image_generation') or {}).get('aspect_ratio', '9:16')
        for slug in scene_video_turn_refs(scenes, (project.character_info or {}).get, aspect=aspect):
            used.add(safe_name(slug))
    return used
