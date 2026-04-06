"""Floor plan first: anchors written from the description before any image exists, checked in code.

The plan becomes the View-From-Entrance anchors; its sketch then guides the VFE render and QA,
so the image follows the layout instead of the layout being read back from the image.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from lib.core.prompts import HALL_SCALE, RAKED_SEATING
from lib.core.utils import atomic_write, safe_name, rooftop
from lib.studio.artist.room_anchors import _generate_room_anchors, _generate_outdoor_anchors
from lib.studio.artist.room_views import remake_room_refs
from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.plan_drawing import render_plan_png
from lib.studio.geometry.rooms.plan_issues import SEAT_REACH_M, placeable, validate_plan
from lib.studio.geometry.rooms.plan_wording import described, rows_described
from lib.studio.geometry.rooms.furnishing_rules import CABIN, FUNCTIONAL_LAYOUT, OPEN_CENTER, SERVICE_COUNTER
from lib.studio.geometry.rooms.raised_stations import ledge_issues
from lib.studio.geometry.rooms.view_rules import LEVEL_OPENING
from lib.studio.geometry.rooms.street_rules import landmark_issues, size_issues, station_issues
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.rooms.shape_classifier import classify_anchor_shapes
from lib.studio.geometry.rooms.stand_issues import stand_checks
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)

VFE = 'View-From-Entrance'
OUTDOOR_PRIMARY = 'View-Primary'

PLAN_RULES = (
    "\nPLAN MODE — no image of this room exists yet: this layout is the source of truth every view is rendered "
    "from.\n"
    "- Take every size and distance in metres literally: x = metres from the image-left wall / room width, "
    "y = metres from the entrance wall / room depth. Use the stated ROOM SIZE for room_m and room_height_m.\n"
    "- Every NAMED POSITION below appears exactly once with its id verbatim: furniture, fixtures and openings as "
    "objects, standing spots and open floor as zones.\n"
    "- Every piece of furniture gets its real footprint (width_x, depth_y) and height_m; no zero footprints.\n"
    "- Every door gets hinge_side, opens (its mechanism; none for an open doorway) and leaf_state, as described.\n"
    "- Doors and windows sit on a wall (x or y at 0 or 1). Keep the swing of every inward door free of furniture. Keep a walkable path at least 0.6 m wide from the "
    "entrance door to every zone and every other door.\n"
    f"- A chair facing a desk, console or terminal it is worked at stands with its front edge within {SEAT_REACH_M:g} m "
    "of it: people press its buttons from the seat.\n"
    "- If the description puts two objects in the same floor space, or one where it blocks another as below, shorten "
    "or shift the less important one (a side table or lamp to an open corner or a flank) and say so in its notes.\n"
    f"- {FUNCTIONAL_LAYOUT} facing_degrees_y agrees with what the description says each object faces.\n"
    f"- {OPEN_CENTER}\n"
    f"- {SERVICE_COUNTER}\n"
    f"- {CABIN}\n"
    "- An entrance above the floor (the head of a stair shaft, a gallery door): set its z so its sill stands at that "
    "height, and let a flight or landing reach the sill. A flight's facing_degrees_y points to its foot, so a flight "
    "running down from the entrance faces away from it (180 when it runs toward the far wall). Spots on the steps "
    "stand inside the flight's footprint.\n"
    "- Seats in rows (a lecture theatre, cinema, church, stand) are one object per seating block, with tiers (its "
    "rows) and tier_rise_m (each row's rise over the one in front; 0 for flat rows), facing what its seats watch; "
    "row 1 is the front; its height_m is one seat (about 0.9 m). The rows' steps, the stepped aisles and the "
    "landing behind the top row are drawn from it: plan no platform, pedestal or flight for them. A seat the "
    "description names stands inside its block, on its row, never in an aisle. "
    f"{RAKED_SEATING} room_height_m counts it; the entrance door's sill stands at the top row's floor.\n"    f"- {HALL_SCALE}\n"
    "- A bed's, gurney's or stretcher's facing_degrees_y points to its foot; its head end is opposite (head end "
    "toward the far wall: 0; headboard against the image-right wall: 270).\n"
    f"- {LEVEL_OPENING} A flight up to another level runs to the ceiling under that opening; no landing, spot or "
    f"object stands above {HEADROOM_M:g} m. A spot on a half landing or a stage stands on a landing object under it, "
    "its height_m the floor height there, and stairs reach it.\n"
)


def plan_path(ref_dir, vfe_name: str):
    return ref_dir / f"{safe_name(vfe_name)}.plan.png"


def _plan_room(project, llm, config: dict, name: str, info: dict, attempts: int):
    """One room's checked plan, saved into its VFE → its issues, or None when no usable plan came back."""

    base = name[: -len(VFE) - 1]
    vocabulary = info.get('room_vocabulary') or []
    places = placeable(vocabulary)
    named, context = (''.join(f"  [{p.get('id')}] {p.get('description', '')}\n" for p in vocabulary
                              if (p in places) == placed) for placed in (True, False))
    rules = (PLAN_RULES + (f"\nNAMED POSITIONS:\n{named}" if named else '')
             + (f"\nROOM-WIDE (size, light and atmosphere for the whole room; no object or zone):\n{context}"
                if context else ''))
    extra, best = rules, None
    for attempt in range(1, attempts + 1):
        anchors = _generate_room_anchors(info, llm, extra=extra)
        if anchors:
            anchors = classify_anchor_shapes(
                anchors, llm, ref_dir=project.ref_dir,
                room_vocabulary=vocabulary, visual_desc=info.get('visual_desc', ''),
            )
            anchors = rows_described(anchors, vocabulary)
        try:
            spec = build_sketch_spec(anchors, [name], config, info.get('visual_desc', '')) if anchors else None
        except ValueError as exc:
            anchors, spec, issues = None, None, [str(exc)]
        else:
            issues = validate_plan(anchors, spec, vocabulary) if spec else ['no layout returned']
        logger.info(f"  📐 {base}: plan attempt {attempt} — {len(issues)} issue(s)")
        if spec and (best is None or len(issues) < len(best[2])):
            best = (anchors, spec, issues)
        if not issues:
            break
        previous = f"\nYOUR PREVIOUS LAYOUT:\n{json.dumps(anchors, separators=(',', ':'), ensure_ascii=False)}\n" if anchors else '\n'
        extra = (rules + previous + "IT FAILED THESE CHECKS — return it corrected: fix every one, keep everything "
                 "else unchanged:\n" + ''.join(f"- {i}\n" for i in issues))
    if best is None:
        logger.warning(f"  ⚠️  {base}: no usable plan")
        return None
    anchors, spec, issues = best
    render_plan_png(spec, anchors, plan_path(project.ref_dir, name), base, issues)
    json_path = project.ref_dir / f"{safe_name(name)}.json"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    data['anchor_points'] = anchors
    data['floor_plan'] = {'issues': issues, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    if (project.ref_dir / f"{safe_name(name)}.png").exists():
        data['needs_regenerate'] = True  # the image predates its layout
    atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
    project.character_info[name] = data
    for issue in issues:
        logger.warning(f"  ⚠️  {base} plan: {issue}")
    return issues


def _unplaced(anchors: dict, vocabulary: list[dict] | None) -> list[str]:
    """detail-rooms positions the outdoor anchors left out."""
    ids = {a.get('id') for key in ('objects', 'zones') for a in anchors.get(key, [])}
    missing = [p['id'] for p in vocabulary or [] if p.get('kind') in ('object', 'zone') and p['id'] not in ids]
    return [f"named positions missing from objects and zones: {', '.join(missing)}"] if missing else []


def _plan_outdoor(project, llm, name: str, info: dict, attempts: int):
    """Text-first anchors for a grounded Outdoor View-Primary ref so screenplay can run before image QA."""

    base = name[: -len(OUTDOOR_PRIMARY) - 1]
    extra, best = '', None
    for attempt in range(1, attempts + 1):
        anchors = _generate_outdoor_anchors(info, llm, extra=extra)
        anchors = anchors and described(anchors, info.get('room_vocabulary'))
        issues = ([] if rooftop(name) else _unplaced(anchors, info.get('room_vocabulary')) + landmark_issues(anchors) + size_issues(anchors)
                  + ledge_issues(anchors) + station_issues(anchors) + stand_checks(anchors, info.get('room_vocabulary'))) if anchors else ['no layout returned']
        logger.info(f"  📐 {base} (outdoor): plan attempt {attempt} — {len(issues)} issue(s)")
        if anchors and (best is None or len(issues) < len(best[1])):
            best = (anchors, issues)
        if anchors and not issues:
            break
        prev = f"\nYOUR PREVIOUS ANCHORS:\n{json.dumps(anchors, separators=(',', ':'), ensure_ascii=False)}\n" if anchors else '\n'
        extra = prev + "THEY FAILED THESE CHECKS — return them corrected:\n" + ''.join(f"- {i}\n" for i in issues)
    if best is None:
        logger.warning(f"  ⚠️  {base}: no usable outdoor plan")
        return None
    anchors, issues = best
    json_path = project.ref_dir / f"{safe_name(name)}.json"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    data['anchor_points'] = anchors
    data['floor_plan'] = {'issues': issues, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    if (project.ref_dir / f"{safe_name(name)}.png").exists():
        data['needs_regenerate'] = True
    atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
    project.character_info[name] = data
    for issue in issues:
        logger.warning(f"  ⚠️  {base} outdoor plan: {issue}")
    return issues


def run_room_plans(project, llm, config: dict, rooms=None, force: bool = False, attempts: int = 2,
                   include_outdoor: bool = True) -> dict:
    """Write a checked text-first layout plan into Room VFE (and grounded Outdoor View-Primary) anchors,
    AI_CONCURRENCY places at a time, unblocking `screenplay` before any image rendering or vision QA.

    Rooms that already carry anchor_points (a plan, or anchors read from rendered views) are kept unless force.
    A plan that still fails its checks after `attempts` is saved with its issues and reported; a room whose
    calls raise is logged and counted failed, the others go on.
    """

    remake_room_refs(llm, project)
    load_character_refs(project)
    wanted = {r.lower() for r in rooms} if rooms else None
    summary = {'planned': [], 'with_issues': {}, 'failed': [], 'skipped': []}
    todo = []
    for name, info in sorted(project.character_info.items()):
        kind = info.get('type')
        suffix = VFE if kind == 'Room' else (OUTDOOR_PRIMARY if include_outdoor and kind == 'Outdoor' and info.get('ground') is not False else None)
        if not suffix or not name.endswith(f'-{suffix}'):
            continue
        base = name[: -len(suffix) - 1]
        if wanted and base.lower() not in wanted and name.lower() not in wanted:
            continue
        if info.get('anchor_points') and not force:
            summary['skipped'].append(base)
        else:
            todo.append((kind, base, name, info))

    def plan(item):
        kind, _base, name, info = item
        try:
            if kind == 'Outdoor':
                return _plan_outdoor(project, llm, name, info, attempts)
            return _plan_room(project, llm, config, name, info, attempts)
        except Exception:  # one room's failure leaves the others' plans saved
            logger.exception(f"  ❌ {name}: planning failed")
            return None

    with ThreadPoolExecutor(max_workers=max(1, min(len(todo), project.max_workers))) as ex:
        results = list(ex.map(plan, todo))
    for (_kind, base, _name, _), issues in zip(todo, results):
        if issues is None:
            summary['failed'].append(base)
            continue
        summary['planned'].append(base)
        if issues:
            summary['with_issues'][base] = issues
    return summary
