"""
Reference assembler: panel metadata -> ordered <IMAGE_N> reference bites.

Item 2 of GROK-VIDEO-PLAN. One decision lives here: which refs enter a video
call, in what order, with what descriptor, and what gets dropped from the
budget. Consumers (prompt builder Item 3, animators Item 4) read the returned
RefBite list and never re-derive refs from metadata themselves.

Tag order: <IMAGE_0> = first frame (a frame_images entry, not an
input_reference), <IMAGE_1..N> = refs in this list's order. The prompt builder
consumes the same list, so descriptor text stays bound to the right slot by
construction. (OpenRouter's numbering of a combined frame_images +
input_references payload is unverified — probe 3 falsifies; a change to the
numbering is a one-line edit here.)
"""
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from lib.animation.prompt_builder import off_screen
from lib.core.utils import canonical_ref_name
from lib.llm.openrouter import VIDEO_MAX_REFS
from lib.studio.continuity.ledger import end_look
from lib.studio.geometry.blocking.turn_views import panel_video_turn_refs, video_extra_turn_refs_enabled
from lib.studio.refs.ref_resolver import location_variant

logger = logging.getLogger(__name__)

# VIDEO_MAX_REFS counts every input image; the first frame takes one of them.
MAX_REFS_CAP = VIDEO_MAX_REFS - 1

# Ref types that mark a slug as a location view (character names never carry them).
_LOCATION_TYPES = {'room', 'vehicle', 'outdoor'}


@dataclass
class RefBite:
    tag: str          # "<IMAGE_0>", "<IMAGE_1>", ...
    png: Path | None  # None = ref exists in catalog but has no PNG yet
    role: str         # "first_frame" | "location" | "character" | "prop" | "end_look" (what a character turns into)
    name: str         # ref slug as referenced (may be a variant slug)
    descriptor: str   # one-line anchors for the ACTIVE REFERENCES block
    reveal_direction: str = ""  # spatial/turn reveal direction relative to <IMAGE_0> for extra turn views

    @property
    def is_location(self) -> bool:
        return self.role == "location"


def default_max_refs() -> int:
    """AI_VIDEO_MAX_REFS decides the per-clip reference budget (default 8)."""
    try:
        return max(1, min(int(os.getenv('AI_VIDEO_MAX_REFS', '8')), MAX_REFS_CAP))
    except ValueError:
        return 8


def _norm(slug: str) -> str:
    """Tolerant lookup key: case- and underscore-insensitive (veo.py's
    stem.replace('_',' ').title() generates slugs that drift both ways)."""
    return slug.strip().lower().replace('_', '-')


class _RefCatalog:
    """Slug -> (ref JSON, png path) resolution over project caches + ref_dir."""

    def __init__(self, project):
        self.info = {  # normalized slug -> ref JSON
            _norm(name): info for name, info in (project.character_info or {}).items()
        }
        self.images = {  # normalized slug -> png path (preloaded by load_character_refs)
            _norm(name): Path(v) for name, v in (project.character_images or {}).items()
        }
        # PNGs present in ref_dir but not (yet) in character_images.
        for p in (project.ref_dir or Path()).glob("*.png"):
            self.images.setdefault(_norm(p.stem), p)

    def lookup(self, slug: str, *, fallback_canonical: bool = True):
        """Return (ref_json | None, png_path | None). Tries the slug, then (when
        `fallback_canonical` is True) its canonical derivation (View-To-Entrance ->
        View-From-Entrance). Extra turn views disable canonical fallback so an
        unrendered reverse/threshold view never attaches View-From-Entrance.png."""
        names = dict.fromkeys((slug, canonical_ref_name(slug)) if fallback_canonical else (slug,))
        candidates = [(self.info.get(k := _norm(name)), self.images.get(k))
                      for name in names]
        for info, png in candidates:  # complete entry wins outright
            if info is not None and png is not None:
                return info, png
        for info, png in candidates:  # PNG-bearing entry defines what is sent
            if png is not None:
                return info, png
        for info, png in candidates:  # catalog-known but PNG-less
            if info is not None:
                return info, None
        return None, None


def _png_only(catalog: _RefCatalog, slug: str) -> Path | None:
    _, png = catalog.lookup(slug)
    return png


def _descriptor_for(info: dict | None, slug: str) -> str:
    """video_visual_desc; a location without one: the first sentence of its (4–5k) visual_desc."""
    if not info:
        return ""
    if (info.get('type', '') or '').lower() in _LOCATION_TYPES:
        return info.get('video_visual_desc') or re.split(r'(?<=[.!?])\s', (info.get('visual_desc') or '').strip())[0]
    return info.get('video_visual_desc', '')


def _location_bites(
    catalog: _RefCatalog,
    panel: dict,
    next_tag,
    *,
    scene: dict | None = None,
    project=None,
    max_turn_refs: int = 2,
    aspect: str = '',
) -> list[RefBite]:
    """Primary `location_references` plus (under VIDEO_EXTRA_TURN_REFS=1) adjacent turn views, judged in the
    clip's `aspect` (a 16:9 film's turn views judged in 9:16 missed its frame edges). A panel's location variation
    swaps the PNG as in its render; its turn views stay out: they would reveal the base state."""
    bites: list[RefBite] = []
    seen_norms: set[str] = set()
    seen_pngs: set[Path] = set()
    for slug in panel.get('location_references') or []:
        info, png = catalog.lookup(slug)
        descriptor = _descriptor_for(info, slug)
        if project and (variant := location_variant(panel, slug, project)):
            png = variant.png_path
            state = (variant.variation or variant.fallback_variation).replace('+', ', ')
            descriptor = f"In {state}, as <IMAGE_0> shows it, over any other state said here: {descriptor}"
        if not info and not png:
            logger.warning("    📍 Location ref not found in catalog, dropped: %s", slug)
            continue
        if png is None:
            logger.warning("    📍 Location ref has JSON but no PNG, dropped: %s", slug)
            continue
        seen_norms.add(_norm(slug))
        seen_pngs.add(png)
        bites.append(RefBite(tag=next_tag(), png=png, role="location", name=slug, descriptor=descriptor))

    if max_turn_refs > 0 and not panel.get('location_variations'):
        if video_extra_turn_refs_enabled():
            lookup = (getattr(project, 'character_info', None) or {}).get
            aspect = aspect or os.getenv('AI_VIDEO_ASPECT', '').strip() or '9:16'
            turn_slugs, turn_dirs = panel_video_turn_refs(panel, scene, lookup, aspect=aspect)
            added = 0
            for slug in turn_slugs:
                if added >= max_turn_refs or _norm(slug) in seen_norms:
                    continue
                info, png = catalog.lookup(slug, fallback_canonical=False)
                if png is None:
                    logger.warning("    📍 Turn location ref '%s' has no rendered PNG yet "
                                   "(run `room-views --views used`), dropped.", slug)
                    continue
                if png in seen_pngs:
                    continue
                seen_norms.add(_norm(slug))
                seen_pngs.add(png)
                bites.append(RefBite(
                    tag=next_tag(), png=png, role="location", name=slug,
                    descriptor=_descriptor_for(info, slug),
                    reveal_direction=turn_dirs.get(slug, ''),
                ))
                added += 1
    return bites


def _character_region_slugs(state: dict | None, panel: dict,
                            known_locations: set) -> list:
    """Ordered (slug, actor_entry | None, role) candidates for the character
    region. With state: state.actors in_frame, then the out-of-frame ones the
    prompt lets enter (not off_screen), respecting visual_ref variants; never
    the far figures (`far_refs`), whom the first frame alone shows; then the look the action turns one into
    (`ledger.end_look`).
    Without state: panel.references (chars + props, minus location slugs)."""
    if state and state.get('actors') is not None:
        away, far = set(off_screen(panel)), {f['name'] for f in panel.get('far_refs') or []}
        shown = [
            (a.get('visual_ref') or a.get('name', ''), a, "character")
            for a in sorted(state['actors'], key=lambda a: not a.get('in_frame'))
            if (a.get('in_frame') or a.get('in_frame') is False and a.get('name') not in away)
            and a.get('name') not in far
            and (a.get('visual_ref') or a.get('name'))
        ]
        # last, so a full budget drops them first; no actor: a look without a PNG never falls back to the base's
        return shown + [(look, None, "end_look") for _, a, _ in shown if (look := end_look(panel, a))]
    out = []
    for slug in panel.get('references') or []:
        if slug in known_locations:
            continue
        out.append((slug, None, None))  # role decided after catalog type lookup
    return out


def _region_bites(catalog: _RefCatalog, candidates: list, next_tag,
                  budget_left: list) -> list:
    """Character/prop bites with variant PNG fallback to the primary ref.
    budget_left is a one-element list so exhaustion propagates to the caller."""
    bites = []
    for slug, actor, forced_role in candidates:
        if budget_left[0] <= 0:
            logger.warning("    🎒 Ref budget exhausted, dropped '%s': "
                           "over AI_VIDEO_MAX_REFS budget.", slug)
            continue
        info, png = catalog.lookup(slug)
        display_name = slug
        # Variant without its own PNG: fall back to the primary ref PNG
        # (same character, base costume) with a log line — plan-specified
        # fail mode until visual_ref->PNG mapping is pilot-verified.
        if png is None and actor and actor.get('name') and actor['name'] != slug:
            px = _png_only(catalog, actor['name'])
            if px is not None:
                logger.warning("    🎭 Variant PNG missing for '%s' — "
                               "falling back to primary ref '%s'.", slug, actor['name'])
                png = px
                info = info or catalog.lookup(actor['name'])[0]
        if png is None:
            logger.warning("    🎭 Ref has no resolvable PNG, dropped: %s", slug)
            continue
        budget_left[0] -= 1
        role = forced_role
        if role is None:
            t = (info or {}).get('type', '')
            role = "location" if str(t).lower() in _LOCATION_TYPES else (
                "character" if str(t).lower() in {'character', 'person'} or not t else "prop")
            if role == "location":
                # A room view inside references: not a character slot, but a
                # location bite; it still came from a slug someone listed.
                role = "location"
            elif not t:
                role = "prop"
        descriptor = _descriptor_for(info, slug)
        bites.append(RefBite(tag=next_tag(), png=png, role=role,
                             name=display_name, descriptor=descriptor))
    return bites


def assemble_refs(panel: dict, scene: dict, panels_dir: Path, project,
                  max_refs: int = None, aspect: str = '') -> list[RefBite]:
    """Ordered <IMAGE_N> ref bites for one panel (plan Item 2).

    Resolution order: first frame (uncapped) -> location refs -> in-frame
    characters (state) or panel.references (no state). Budget `max_refs`
    counts refs only — never the first frame; drops are logged with reasons.
    """
    if max_refs is None:
        max_refs = default_max_refs()
    catalog = _RefCatalog(project)
    bites: list[RefBite] = []
    counter = [0]

    def next_tag() -> str:
        counter[0] += 1
        return f"<IMAGE_{counter[0]}>"

    # 1. First frame: {scene:03d}_{panel:02d}_static.png (uncapped, = <IMAGE_0>).
    scene_id = int(scene.get('scene_id', 0) or 0)
    panel_index = int(panel.get('panel_index', 0) or 0)
    static = panels_dir / f"{scene_id:03d}_{panel_index:02d}_static.png"
    if static.exists():
        bites.append(RefBite(tag="<IMAGE_0>", png=static, role="first_frame",
                             name=static.stem, descriptor=""))
    else:
        logger.warning("    🖼️  First frame missing: %s", static)

    # 2. Locations (primary view + up to 2 adjacent turn views without starving primary characters).
    prelim_locs = set(panel.get('location_references') or [])
    prelim_chars = _character_region_slugs(panel.get('state'), panel, prelim_locs)
    primary_count = max(1, len(panel.get('location_references') or []))
    turn_cap = min(2, max(0, max_refs - primary_count - min(len(prelim_chars), 4)))
    budget_left = [max_refs]
    loc_bites = _location_bites(
        catalog, panel, next_tag, scene=scene, project=project, max_turn_refs=turn_cap, aspect=aspect
    )
    for b in loc_bites:
        if budget_left[0] <= 0:
            logger.warning("    🎒 Ref budget exhausted, dropped location '%s': "
                           "over AI_VIDEO_MAX_REFS budget.", b.name)
            break
        budget_left[0] -= 1
        bites.append(b)
    known_locations = {b.name for b in bites}

    # 3. Character/prop region.
    candidates = _character_region_slugs(panel.get('state'), panel, known_locations)
    bites.extend(_region_bites(catalog, candidates, next_tag, budget_left))
    return bites
