"""Spatial anchor points for room and outdoor refs."""
import json
import logging
from pathlib import Path

from PIL import Image

from lib.core.project import Project
from lib.core.schemas import ANCHOR_SCHEMA
from lib.core.utils import rooftop, safe_name
from lib.llm.base import BaseLLM
from lib.studio.geometry import vehicle_templates
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.artist.room_detail import street_line
from lib.core.prompts import RAKED_SEATING
from lib.studio.geometry.rooms.street_rules import LANDMARKS, OUTDOOR_MAX_M, landmark_issues
from lib.studio.geometry.rooms.room_geometry import fractional
from lib.studio.geometry.rooms.raised_stations import level_check
from lib.studio.geometry.rooms.shape_classifier import classify_anchor_shapes

logger = logging.getLogger(__name__)


def _generate_room_anchors(ref: dict, llm: BaseLLM, png_path=None, png_path_reverse=None, extra: str = '') -> dict:
    """Call LLM to derive anchor_points from a View-From-Entrance room ref.

    Uses rendered PNGs (multimodal) when available; falls back to visual_desc text only.
    png_path         — View-From-Entrance image (primary; shows room interior).
    png_path_reverse — View-To-Entrance image (shows entrance wall/door, invisible in primary).
    Returns anchor dict on success, empty dict on failure.
    """
    name = ref.get('name', '?')
    if fixed := vehicle_templates.anchors(ref):  # a carriage's plan is the template's, never a model's
        logger.info(f"  📐 {name}: anchors from template {ref['template']}")
        return fixed
    desc = ref.get('visual_desc', '').strip()
    images = [p for p in (png_path, png_path_reverse) if p and Path(p).exists()]
    has_image = bool(images)
    if not desc and not has_image:
        logger.warning(f"  ⚠️  {name}: no visual_desc or PNG — skipping anchor generation")
        return {}

    if has_image:
        n = len(images)
        if n == 2:
            image_note = (
                "\nTwo images are attached:\n"
                "  Image 1 — View-From-Entrance (camera at entrance looking INTO the room).\n"
                "  Image 2 — View-To-Entrance (camera at far end looking TOWARD the entrance wall).\n"
                "Use both as the primary source of truth. Image 2 reveals the entrance wall, door frame, "
                "and objects near the entry that are behind the camera in Image 1. "
                "The text description is supplementary — resolve conflicts in favour of the images.\n"
            )
        else:
            image_note = (
                "\nAn image of the room (View-From-Entrance) is attached. Use it as the primary source "
                "of truth for spatial layout, furniture placement, and proportions. The text description "
                "is supplementary — resolve conflicts in favour of the image.\n"
            )
    else:
        image_note = ""

    prompt = (
        f"You are a spatial layout analyst. Convert the room reference below into a precise "
        f"coordinate anchor system for use by a cinematography AI.\n\n"
        f"Room reference: {name}\n"
        f"Camera view: View-From-Entrance (camera stands at the entrance looking INTO the room)."
        f"{image_note}\n"
        f"VISUAL DESCRIPTION:\n{desc}\n\n"
        f"INSTRUCTIONS:\n"
        f"1. COORDINATE SYSTEM — all positions are normalized fractions in [0, 1]:\n"
        f"   X = fraction of room width. X=0 is the LEFT wall as it appears in the View-From-Entrance image.\n"
        f"   X=1 is the RIGHT wall as it appears in the View-From-Entrance image.\n"
        f"   X=0.5 is the center. Use the image as your ground truth for left vs right — ignore compass directions.\n"
        f"   Y = fraction of room depth. Y=0 is the entrance wall. Y=1 is the far wall (opposite the entrance).\n"
        f"   Z = fraction of room height. Z=0 is the floor. Z=1 is the ceiling.\n"
        f"   DO NOT use compass directions (North/South/East/West) anywhere in the output.\n"
        f"   Use only: 'image-left wall', 'image-right wall', 'entrance wall', 'far wall',\n"
        f"   'image-left side', 'image-right side', 'entrance-side', 'far-side'.\n"
        f"2. Estimate room_m = [width_m, depth_m] in meters (used for physical calculations only, not coordinates). "
        f"   Also estimate room_height_m: floor-to-ceiling height in meters.\n"
        f"3. Map every significant furniture item, fixture, wall feature as a named object anchor. "
        f"   Use kebab-case ids (e.g. 'bar-counter', 'marble-table-1'). x/y/z = CENTER of the object. "
        f"   height_m = physical height of the object in meters (not a fraction); omit when unknown. "
        f"   width_x = footprint width as fraction of room width (e.g. table spanning x=0.3–0.7 → width_x=0.4). "
        f"   depth_y = footprint depth as fraction of room depth. Use 0 for point features (lamps, photos, handles). "
        f"   facing_degrees_y = horizontal yaw 0–360: 0=toward entrance, 90=toward image-right, 180=toward far wall, 270=toward image-left. "
        f"   For objects with a natural facing direction (chairs, sofas, screens, desks). Use -1 for omnidirectional objects. "
        f"   In 'notes': describe position using X/Y values and image-left/image-right/entrance-side/far-side terms. "
        f"   Example: 'Against image-left wall (x≈0.05), mid-depth (y≈0.5). Faces image-right (toward center). width_x≈0.1, depth_y≈0.3, facing_degrees_y=90.'.\n"
        f"   DOORS, hatches and gates: set hinge_side (x0/x1/y0/y1 = the end of the door along its wall where the hinges are, "
        f"or where a sliding leaf moves to), opens (the mechanism: inward/outward/double-inward/double-outward/bifold/"
        f"sliding/pocket/roll-up/up-and-over/revolving, none for an open doorway) and leaf_state (closed/ajar/open/folded) "
        f"from the description and image, and repeat mechanism, hinge, handle and state in 'notes'. "
        f"Example: entrance-wall hatch hinged on the image-left side → hinge_side='x0', lever on the image-right side.\n"
        f"4. Define named zones (functional areas: seating clusters, bar, entrance area, etc.). "
        f"   Include x and y as the zone center in [0,1]. "
        f"   A person in a hint is named by role or name only, never by looks or clothes: the character refs own them. "
        f"   For each zone write TWO depth-stack hint strings:\n"
        f"   a) visual_disposition_hint — View-From-Entrance (camera at entrance, Y=0, looking toward far wall, Y=1). "
        f"      Y increases away from camera, so higher Y = deeper in frame. "
        f"      State the full depth chain. Use image-left/image-right for screen positions: "
        f"      x < 0.35 → image-left side (frame-left); x > 0.65 → image-right side (frame-right); else center. "
        f"      Include 'DEPTH: [nearest] → [mid] → [far background]'. "
        f"      Example: 'host at far side of desk (image-right, x≈0.7); desk surface in foreground lower-third "
        f"      between camera and host; host visible from mid-chest up above desk edge; far wall behind. "
        f"      DEPTH: entrance wall → desk foreground → host mid-ground → far wall background'.\n"
        f"   b) visual_disposition_hint_to_entrance — View-To-Entrance (camera at far wall, Y=1, looking toward entrance, Y=0). "
        f"      Depth is REVERSED: far-wall objects are now foreground, entrance is background. "
        f"      CRITICAL — image-left and image-right ARE SWAPPED: x_mirrored = 1 - x. "
        f"      x=0.1 (image-left entering) → x_mirrored=0.9 → frame-right in this view. "
        f"      x=0.9 (image-right entering) → x_mirrored=0.1 → frame-left in this view. "
        f"      NEVER copy screen directions from hint (a) — always recompute from mirrored X. "
        f"      Include 'DEPTH: [far-wall foreground] → [mid] → [entrance background]'. "
        f"      Example: sofa at x=0.05 (image-left entering, frame-left) → x_mirrored=0.95 → frame-RIGHT here. "
        f"      Write: 'Sofa in mid-ground frame-right; far-wall furniture in foreground; entrance door "
        f"      centered in background. DEPTH: far wall foreground → sofa mid-ground → entrance background'.\n"
        f"5. axes string: 'X=[0,1] image-left-to-right wall. Y=[0,1] entrance-to-far-wall. Z=[0,1] floor-to-ceiling. "
        f"   View-To-Entrance: x_mirrored = 1 - x (left↔right swap), Y depth reversed.'.\n"
        f"{extra}\n"
        f"Return compact JSON only."
    )
    try:
        if has_image:
            imgs = [Image.open(p) for p in images]
            try:
                result = llm.analyze_image(imgs if len(imgs) > 1 else imgs[0], prompt, schema=ANCHOR_SCHEMA)
            finally:
                for img in imgs:
                    img.close()
        else:
            result = llm.make_json(prompt, schema=ANCHOR_SCHEMA)
        if result and result.get('zones'):
            return fractional(result)
        logger.warning(f"  ⚠️  {name}: LLM returned empty anchor data")
        return {}
    except NotImplementedError:
        logger.warning(f"  ⚠️  {name}: backend does not support analyze_image — falling back to text-only")
        try:
            result = llm.make_json(prompt, schema=ANCHOR_SCHEMA)
            if result and result.get('zones'):
                return fractional(result)
            return {}
        except Exception as e2:
            logger.warning(f"  ⚠️  {name}: text-only fallback also failed: {e2}")
            return {}
    except Exception as e:
        logger.warning(f"  ⚠️  {name}: anchor generation failed: {e}")
        return {}


# A rooftop's View-Primary is an aerial (view_catalog._ROOFTOP_VIEWS), not shot from the station it asks for.
_AERIAL_NOTE = (
    "\nROOFTOP: View-Primary is a high oblique from behind and above the roof's rear edge, looking down across the "
    "roof toward the front edge, not a shot from the station. The station is still the spot on the roof deck a "
    "quarter in from its rear edge, facing the front edge (+Y); measure the roof deck, its parapets and fittings from "
    "the image, the street and facades around it from the description. Mark the roof as raised: station_level_m is "
    "its height over the street.\n")


def _street_positions(vocabulary: list[dict] | None) -> str:
    """The detail-rooms vocabulary as the outdoor anchors' named positions: facades back to back along their side."""
    if not vocabulary:
        return ''
    return ("NAMED POSITIONS (detail-rooms): every object entry is one object and every zone entry one zone, its id "
            "verbatim; nothing else is added. Sides are as View-Primary sees them. The facades of a side stand back to "
            "back in their listed order from y = 0 to y = 1, each depth_y = its frontage_m / room_m depth and its "
            "height_m as given; room_m depth is the longer side's frontages added up.\n"
            "STREET GROUND: the street runs along y (y = 0 near, y = 1 far) and across x. Each ground strip runs the "
            "whole length: y = 0.5, depth_y = 1.0, width_x = width_m / room_m width, its x at its centre, z on the "
            "ground and height_m as given. Place the strips listed edge to edge across the street in the order left facades, "
            "left sidewalk, left curb, roadway, right curb, right sidewalk, right facades; the roadway is centred at "
            "x = 0.5 and room_m width is the strips' width_m added up. A strip's id gives its category: roadway is "
            "patch, sidewalk is sidewalk, curb is curb.\n"
            + ("The crossroad lies across the far end (x = 0.5, width_x = 1.0, its far edge at y = 1), depth_y = its "
               "frontage_m / room_m depth; room_m depth is the longer side's frontages plus that. Facades, sidewalks "
               "and curbs run from y = 0 to its near edge only.\n"
               if any(p.get('id') == 'crossroad' for p in vocabulary) else '')
            + '\n'.join(map(street_line, vocabulary)) + '\n\n')


def _generate_outdoor_anchors(ref: dict, llm: BaseLLM, png_path=None, png_path_reverse=None, extra: str = '') -> dict:
    """Call LLM to derive anchor_points from a View-Primary outdoor ref.

    Uses rendered PNGs (multimodal) when available; falls back to visual_desc text only.
    png_path         — View-Primary image (primary; camera facing primary direction).
    png_path_reverse — View-Opposite image (shows landmarks behind the camera in View-Primary).
    Returns anchor dict on success, empty dict on failure.
    """
    name = ref.get('name', '?')
    desc = ref.get('visual_desc', '').strip()
    images = [p for p in (png_path, png_path_reverse) if p and Path(p).exists()]
    has_image = bool(images)
    if not desc and not has_image:
        logger.warning(f"  ⚠️  {name}: no visual_desc or PNG — skipping anchor generation")
        return {}

    if has_image:
        if len(images) == 2:
            image_note = (
                "\nTwo images are attached:\n"
                "  Image 1 — View-Primary (camera facing the primary direction).\n"
                "  Image 2 — View-Opposite (camera turned 180°, shows landmarks behind camera in Image 1).\n"
                "Use both as the primary source of truth. Image 2 reveals landmarks invisible in Image 1. "
                "The text description is supplementary — resolve conflicts in favour of the images.\n"
            )
        else:
            image_note = (
                "\nAn image of the location (View-Primary) is attached. Use it as the primary source of truth "
                "for spatial layout, landmark positions, and proportions. The text description is "
                "supplementary — resolve conflicts in favour of the image.\n"
            )
    else:
        image_note = ""

    prompt = (
        f"You are a spatial layout analyst. Convert the outdoor location reference below into a precise "
        f"coordinate anchor system for use by a cinematography AI.\n\n"
        f"Location reference: {name}\n"
        f"Camera view: View-Primary (camera faces the primary direction as defined in the layout)."
        f"{image_note}{_AERIAL_NOTE if rooftop(name) else ''}\n"
        f"VISUAL DESCRIPTION:\n{desc}\n\n"
        f"INSTRUCTIONS:\n"
        f"1. COORDINATE SYSTEM — View-Primary is shot from the camera STATION facing +Y (ahead); View-Opposite "
        f"faces -Y from three quarters of the way along, View-Ortho-Primary +X from the left side and "
        f"View-Ortho-Opposite -X from the right side, both at mid-depth. Positions are normalized fractions in "
        f"[0, 1] of a box around the station:\n"
        f"   X=0 is the LEFT boundary as seen in View-Primary, X=1 the RIGHT boundary.\n"
        f"   Y=0 is the boundary BEHIND the View-Primary camera, Y=1 the far boundary it faces.\n"
        f"   Z=0 is the ground the station stands on, Z=1 the top of the tallest landmark (room_height_m).\n"
        f"   The box spans the whole cross-section the story uses — for a street: facade, sidewalk, roadway, "
        f"far sidewalk, far facade — with the station inside it.\n"
        f"   DO NOT use compass directions (North/South/East/West) anywhere in the output.\n"
        f"2. Estimate room_m = [width, depth] in meters (at most {OUTDOOR_MAX_M} each: the stretch the action uses) and station = [x, y], the camera spot "
        f"(about [0.5, 0.25]: the box reaches as far behind it as the image and description show, most of it ahead; "
        f"in a street, the roadway lane short of the main facade). When the description "
        f"gives the station's distance to a landmark (a STATION line), station × room_m must reproduce it. "
        f"Building facades are objects with 'facade' in the id, spanning their full frontage.\n"
        f"   RAISED STATION: if the station stands above the surrounding ground (a rooftop, balcony, gallery, bridge "
        f"deck, cliff edge, a ledge up a wall or hillside, ship's deck over water), give station_level_m: the height in metres of the station's floor "
        f"above that ground (about 3 m a storey); Z=0 is then the station's floor. Set each object's and zone's level: "
        f"\"station\" for what stands on the station's floor, \"ground\" for what stands below. A ground object's z and "
        f"height_m are measured from the ground: a facade across the street starts at z = 0 and is as tall as the "
        f"building. room_height_m spans from the ground to the top. Otherwise omit all three.\n"
        f"   ALL FOUR HEADINGS: the other views are drawn from 3D sketches of these anchors, so map what each "
        f"heading faces — the RIGHT and LEFT sections (side wings, hedges, walls, balustrades) and the BEHIND "
        f"section (driveway, lawn, gates) — at their real distance from the station, not only what View-Primary shows.\n"
        f"3. Map every significant landmark (benches, lampposts, gates, trees, walls, paths, corners) "
        f"   as a named object anchor. Use kebab-case ids (e.g. 'right-lamppost', 'iron-gate'). "
        f"   Include 'notes' for landmarks with a clear left/right orientation. Give every object its height_m. "
        f"   A row of facades is one object per building, each labelled with its own trait. {LANDMARKS}\n"
        f"   {RAKED_SEATING} A block in rows is category bench with tiers and tier_rise_m, never a facade.\n"
        f"   height_m is in metres; width_x and depth_y are the footprint as fractions of room_m, never metres "
        f"(a 12 m arch in a 45 m wide box: width_x 0.27).\n"
        f"4. Define named zones (functional areas: entrance zone, path center, far background, etc.), each by the "
        f"   landmark it lies at, its id naming that landmark (e.g. 'red-pillar-box-corner'). "
        f"   A person in a hint is named by role or name only, never by looks or clothes: the character refs own them. "
        f"   For each zone write TWO hint strings:\n"
        f"   a) visual_disposition_hint — View-Primary (canonical axis, camera facing primary direction). "
        f"      Self-contained phrase referencing visible landmarks. "
        f"      Example: 'standing at the LEFT edge of the iron gate, facing camera, stone wall behind'.\n"
        f"   b) visual_disposition_hint_to_entrance — View-Opposite (camera turned 180°, facing the opposite direction). "
        f"      Depth stack is REVERSED: far-end objects are now foreground, origin-end is background. "
        f"      CRITICAL — LEFT/RIGHT ARE SWAPPED: x_mirrored = 1 - x; items with x < 0.35 (frame-left in View-Primary) are now frame-RIGHT. "
        f"      NEVER copy screen directions from visual_disposition_hint — always derive from mirrored X. "
        f"      State screen directions explicitly: 'frame-left', 'frame-right', 'left-of-center', 'right-of-center'. "
        f"      Example: if iron gate is at x=0.1 (frame-left in View-Primary), it is frame-RIGHT in View-Opposite.\n"
        f"5. Add an axes string that a downstream LLM can paste into a scene prompt.\n"
        f"6. NOTE for downstream use: in View-Opposite perspective x_mirrored = 1 - x "
        f"   (180° turn — left and right swap). State this in the axes string.\n\n"
        f"{_street_positions(ref.get('room_vocabulary'))}"
        f"{extra}"
        f"Return compact JSON only."
    )
    try:
        if has_image:
            imgs = [Image.open(p) for p in images]
            try:
                result = llm.analyze_image(imgs if len(imgs) > 1 else imgs[0], prompt, schema=ANCHOR_SCHEMA)
            finally:
                for img in imgs:
                    img.close()
        else:
            result = llm.make_json(prompt, schema=ANCHOR_SCHEMA)
        if result and result.get('zones'):
            if warning := level_check(name, result, desc):
                logger.warning(f"  ⚠️  {warning}")
            return fractional(result)
        logger.warning(f"  ⚠️  {name}: LLM returned empty anchor data")
        return {}
    except NotImplementedError:
        logger.warning(f"  ⚠️  {name}: backend does not support analyze_image — falling back to text-only")
        try:
            result = llm.make_json(prompt, schema=ANCHOR_SCHEMA)
            if result and result.get('zones'):
                return fractional(result)
            return {}
        except Exception as e2:
            logger.warning(f"  ⚠️  {name}: text-only fallback also failed: {e2}")
            return {}
    except Exception as e:
        logger.warning(f"  ⚠️  {name}: anchor generation failed: {e}")
        return {}


def _current_image(project: Project, name: str):
    """The view's PNG unless its JSON is marked stale: an image of the old truth would skew the anchors."""
    try:
        stale = json.loads((project.ref_dir / f"{safe_name(name)}.json").read_text(encoding='utf-8')).get('needs_regenerate')
    except (OSError, ValueError):
        stale = False
    return None if stale else project.character_images.get(name)


def run_room_anchors(project: Project, llm: BaseLLM, room_filter: set[str] | None = None):
    """Generate anchor_points for all primary-view room and outdoor refs that lack them.

    Covers:
      - type=Room  with suffix -View-From-Entrance
      - type=Outdoor with suffix -View-Primary

    room_filter limits the run to the given room base names (case-insensitive),
    so an unverified VTE cannot unlock anchors for a room that is not ready.

    Writes anchor_points field back into each ref's JSON file.
    Idempotent: skips refs that already have anchor_points.
    """
    load_character_refs(project)

    wanted = {name.lower() for name in room_filter} if room_filter else None

    def _allowed(name: str, suffix: str) -> bool:
        if not wanted:
            return True
        base = name[: -(len(suffix) + 1)]
        return base.lower() in wanted or name.lower() in wanted

    targets = [
        (name, info)
        for name, info in project.character_info.items()
        if (
            (info.get('type') == 'Room' and name.endswith('-View-From-Entrance'))
            or (info.get('type') == 'Outdoor' and name.endswith('-View-Primary'))
        )
        and not info.get('anchor_points')
        and _allowed(
            name,
            'View-From-Entrance' if info.get('type') == 'Room' else 'View-Primary',
        )
    ]

    if not targets:
        logger.info("  ✅ All primary-view room/outdoor refs already have anchor_points.")
        return

    logger.info(f"  📐 Generating anchor_points for {len(targets)} ref(s).")

    for name, info in targets:
        logger.info(f"  🔍 {name} ...")
        png_path = project.character_images.get(name)
        landmarks = []
        if info.get('type') == 'Outdoor':
            png_reverse = _current_image(project, name.replace('-View-Primary', '-View-Opposite'))
            anchors = _generate_outdoor_anchors(info, llm, png_path=png_path, png_path_reverse=png_reverse)
            if anchors and not rooftop(name) and (landmarks := landmark_issues(anchors)):
                retry = _generate_outdoor_anchors(info, llm, png_path=png_path, png_path_reverse=png_reverse, extra=(
                    f"\nYOUR PREVIOUS ANCHORS:\n{json.dumps(anchors, separators=(',', ':'), ensure_ascii=False)}\n"
                    "THEY FAILED THESE CHECKS — return them corrected from the images: fix every one, keep everything "
                    "else unchanged:\n" + ''.join(f"- {i}\n" for i in landmarks)))
                if retry and len(again := landmark_issues(retry)) < len(landmarks):
                    anchors, landmarks = retry, again
        else:
            png_reverse = _current_image(project, name.replace('-View-From-Entrance', '-View-To-Entrance'))
            anchors = _generate_room_anchors(info, llm, png_path=png_path, png_path_reverse=png_reverse)
        if not anchors:
            continue
        anchors = classify_anchor_shapes(
            anchors, llm, ref_dir=project.ref_dir,
            room_vocabulary=info.get('room_vocabulary'),
            visual_desc=info.get('visual_desc', ''),
        )

        sname = safe_name(name)
        json_path = project.ref_dir / f"{sname}.json"
        try:
            current = json.loads(json_path.read_text(encoding='utf-8'))
            current['anchor_points'] = anchors
            if landmarks:  # the image lacks them: re-render View-Primary (its QA checks LANDMARKS), then re-read
                current['landmark_issues'] = landmarks
                for issue in landmarks:
                    logger.warning(f"  ⚠️  {name} landmarks: {issue}")
            else:
                current.pop('landmark_issues', None)
            json_path.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding='utf-8')
            project.character_info[name]['anchor_points'] = anchors
            n_zones = len(anchors.get('zones', []))
            n_obj = len(anchors.get('objects', []))
            logger.info(f"  ✅ {name}: {n_zones} zones, {n_obj} objects")
        except Exception as e:
            logger.warning(f"  ⚠️  Failed to save anchors for {name}: {e}")

    logger.info("  ✅ Room anchors done.")
