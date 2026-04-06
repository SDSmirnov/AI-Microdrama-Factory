"""Enrich room view descriptions with named positions (detail-rooms)."""
import difflib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from lib.core.project import Project
from lib.core.prompts import DOOR_HANDEDNESS, HALL_SCALE, RAKED_SEATING
from lib.core.schemas import (
    ROOM_DETAIL_CRITIQUE_SCHEMA, ROOM_DETAIL_SCHEMA, ROOM_VOCABULARY_CRITIQUE_SCHEMA,
    ROOM_VOCABULARY_SCHEMA, STREET_VOCABULARY_SCHEMA,
)
from lib.core.utils import CYR_TO_LAT, atomic_write, rooftop, safe_name
from lib.llm.base import BaseLLM
from lib.studio.geometry import vehicle_templates
from lib.studio.bible.bible_query import find_entity, load_bible, place_block, place_design
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEWS, _ROOM_VIEWS
from lib.studio.geometry.views.view_geometry import _parse_room_dims
from lib.studio.geometry.rooms.furnishing_rules import (
    CABIN, DRESSED_SET, FUNCTIONAL_LAYOUT, OPEN_CENTER, SERVICE_COUNTER, center_issues, dressing_issues, scale_issues,
)
from lib.studio.geometry.rooms.street_rules import (
    CROSSROAD, CROSSROAD_ENTRY, LANDMARKS, OPEN_GROUND, OUTDOOR_MAX_M, STREET_FRONTAGE, STREET_GROUND,
    frontage_issues, open_ground, open_ground_issues, place_said, street_ground_issues,
)
from lib.studio.geometry.rooms.room_height import ceiling_stated_m
from lib.studio.geometry.rooms.stand_issues import row_fit_issues
from lib.studio.geometry.rooms.view_rules import view_rule
from lib.studio.geometry.rooms.room_models import _singular, classify_object, count_before, is_facade
from lib.studio.geometry.views.view_refs import used_views

logger = logging.getLogger(__name__)


# empty-room views would show a carried prop where the story has not put it yet
HAND_PROP_RULE = ("A hand prop that someone carries in, holds, throws or moves during the story (a bouquet, a phone, a "
                  "bag, a weapon) is no object entry: the panels draw it from its own reference. Where it lands or "
                  "waits may be a zone.")
# code places a person at an anchor's centre: a 3 m row of chairs or a full-width walkway put everyone on one point
# (Lincor S1: three people stacked along x = 0.5)
SPOT_RULE = ("Every seat people sit in apart (a pilot's and a co-pilot's seat, a row of operator chairs, the chairs "
             "around a table) is its own object entry (pilot-seat, center-operator-seat), never one entry for the row; "
             "a sofa or bench people share is one entry. A zone is one spot a person stands at, about 1 m across, not "
             "a strip: an aisle or walkway where people stand at different places gets one zone per spot "
             "(walkway-left-end, walkway-center); open floor people only cross may be one zone.")
# an airliner of 30 rows as one seat per entry floods the plan; as one entry, the story's seats have no spot
SEAT_ROWS_RULE = ("A cabin of many like rows (an airliner, a bus, a train carriage, a cinema): each seat the story "
                  "puts someone in is its own object entry by row and place (row-12-window-seat, row-12-aisle-seat); "
                  "every other row together is one object entry (economy-seat-block-aft), never one entry per "
                  "seat of every row. The aisle gets a zone at each spot people stand.")
_HANDLED = re.compile(r"\b(?:held|holds?|holding|carried|carries|carrying|thrown|throws?|tossed|dropped|handed"
                      r"|in (?:his|her|their|both|one|the \w+'s) hands?)\b", re.I)


def _drop_hand_props(base: str, vocabulary: list[dict], props: set[str]) -> list[dict]:
    """Without object entries for Object refs someone handles (HAND_PROP_RULE)."""
    dropped = [p['id'] for p in vocabulary if p.get('kind') == 'object' and p['id'] in props
               and _HANDLED.search(p.get('description') or '')]
    if dropped:
        logger.warning(f"  ⚠️  {base}: hand props are no set dressing, dropped: {', '.join(dropped)}")
    return [p for p in vocabulary if p['id'] not in dropped]


def _prop_keys(refs: dict) -> set[str]:
    """Kebab ids of the Object refs."""
    return {re.sub(r'[^a-z0-9]+', '-', (info.get('bible_key') or name).lower()).strip('-')
            for name, info in refs.items() if (info or {}).get('type') == 'Object'}


def _name_words(refs: dict) -> set[str]:
    return {w for name, info in refs.items() if (info or {}).get('type') == 'Character' and not info.get('character_ref')
            for w in re.split(r'[^a-z0-9]+', (info.get('bible_key') or name).lower()) if len(w) > 2 and w != 'the'}


def _names_person(word: str, names: set[str]) -> bool:
    return word in names or len(word) > 4 and any(difflib.SequenceMatcher(None, word, n).ratio() >= 0.8 for n in names)


def _impersonal_zones(base: str, vocabulary: list[dict], names: set[str]) -> list[dict]:
    """Zone ids without people's names: 'evelyn-mirror-zone' → 'mirror-zone' (people move, zones stay)."""
    ids = {p['id'] for p in vocabulary}
    renames = {}
    for p in vocabulary:
        if p.get('kind') != 'zone':
            continue
        kept = '-'.join(w for w in p['id'].split('-') if not _names_person(w, names))
        if kept != p['id'] and kept not in ids and kept not in ('', 'zone'):
            renames[p['id']] = kept
            ids.add(kept)
    if not renames:
        return vocabulary
    logger.warning(f"  ⚠️  {base}: zone ids name people, renamed: {renames}")
    pattern = re.compile(r'(?<![\w-])(' + '|'.join(map(re.escape, renames)) + r')(?![\w-])')
    return [{**p, 'id': renames.get(p['id'], p['id']),
             'description': pattern.sub(lambda m: renames[m[1]], p.get('description') or '')} for p in vocabulary]


_ROW_SIDES = {2: (('left', 'left-wall'), ('right', 'right-wall')),
              3: (('left', 'left-wall'), ('center', 'center'), ('right', 'right-wall'))}


def _split_seat_rows(base: str, vocabulary: list[dict]) -> list[dict]:
    """One object entry per seat (SPOT_RULE): the model still wrote 'operator-chairs' for three chairs, the plan gave it
    one 3.2 m box and the sketch drew a bench (Lincor control room). Sofas and benches stay shared; a row whose count
    the description does not say in words, or whose seat ids are taken, is kept."""
    ids = {p['id'] for p in vocabulary}
    splits: dict[str, list[str]] = {}
    out = []
    for p in vocabulary:
        *head, noun = p['id'].split('-')
        seat = '-'.join([*head, _singular(noun)])
        n = (p.get('kind') == 'object' and seat != p['id'] and classify_object({'id': seat}) == 'chair'
             and count_before(noun, p.get('description') or ''))
        sides = _ROW_SIDES.get(n) or [(str(i), f'#{i} from the left wall') for i in range(1, n + 1)] if n else []
        pieces = [f'{seat}-{suffix}' for suffix, _ in sides]
        if not pieces or ids & set(pieces):
            out.append(p)
            continue
        splits[p['id']] = pieces
        ids |= set(pieces)
        out += [{**p, 'id': piece, 'row': p['id'],
                 'description': f"The {where} one of the {n} {' '.join([*head, noun])}, a separate seat. {p.get('description') or ''}"}
                for piece, (_, where) in zip(pieces, sides)]
    if not splits:
        return vocabulary
    logger.warning(f"  ⚠️  {base}: one entry per seat, split: {splits}")
    pattern = re.compile(r'(?<![\w-])(' + '|'.join(map(re.escape, splits)) + r')(?![\w-])')
    return [p if 'row' in p else {**p, 'description': pattern.sub(lambda m: ', '.join(splits[m[1]]), p.get('description') or '')}
            for p in out]


def _section(block: str) -> str:
    return f"{block}\n\n" if block else ''


def _build_vocabulary_prompt(base: str, text: str, views: dict, bible: str = '') -> str:
    entrance_desc = views.get('View-From-Entrance', {}).get('visual_desc', '').strip()
    return (
        "You are a set decorator and spatial design specialist.\n\n"
        "Your task: derive the definitive named-position vocabulary for this location. "
        "This vocabulary will be used to write consistent descriptions for EVERY camera view "
        "of the room, so it must be view-neutral — no image-left/right references, "
        "only room-relative terms (entrance side, far side, left wall, right wall).\n\n"
        "## NOVEL EXCERPT (who uses this space, what roles/jobs they have, "
        "what actions happen here, which props are mentioned):\n"
        f"<STORY>{text}</STORY>\n\n"
        f"## LOCATION: {base}\n\n"
        "## CURRENT BASE DESCRIPTION (View-From-Entrance):\n"
        f"{entrance_desc}\n\n"
        f"{_section(bible)}"
        "## PROCESS:\n\n"
        "### STEP 1 — ENVIRONMENT TYPE REASONING\n"
        "Identify the space type (office, cafe, kitchen, garage, hospital ward, prison cell, "
        "living room, etc.). List what items are TYPICALLY present in such a space: "
        "furniture, equipment, surfaces, fixtures, materials, lighting. "
        "What would a visitor notice first? What is on every desk/counter/shelf/wall "
        "in this kind of place?\n\n"
        "### STEP 2 — STORY-REQUIRED SPECIFICS\n"
        "Re-read the novel excerpt. For each character who uses this space:\n"
        "- What is their ROLE/JOB? Role determines what is on their station:\n"
        "  a bank clerk gets a phone unit and a paper tray; a manager gets a leather chair, "
        "  a nameplate, a document inbox; a sous chef gets a mise en place rack and sharpening "
        "  steel; a mechanic apprentice gets basic hand tools, the senior gets the diagnostic "
        "  scanner and lift remote.\n"
        "- Which actions happen at their spot? What props must be physically present?\n"
        "- Which props are explicitly named in the text? Place them exactly.\n"
        f"- {HAND_PROP_RULE}\n"
        "- Every STORY BIBLE feature is here from the start, even when this excerpt never uses it; "
        "give each one an entry with its bible id as the id.\n"
        "- Any recurring visits to the same spot? Give it a stable anchor label.\n\n"
        "### STEP 3 — BUILD NAMED POSITIONS\n"
        "For every named character position and every shared landmark, produce one entry:\n"
        "- id: kebab-case, character-prefixed for personal spots (amanda-desk, lena-workstation, "
        "  igors-office-chair) or object-prefixed for shared items (service-counter, repair-lift). "
        "  A zone id names the place, never a person or a moment (mirror-front, sofa-entrance-end; not "
        "  evelyn-mirror-zone, man-center-zone): people move, zones stay.\n"
        "- kind: object (furniture, fixture, opening, prop), zone (a standing spot or open floor, never on "
        "  furniture) or room-wide (the room as a whole, its size, light or atmosphere). A thing the text says "
        "  is absent is no entry: write it into the room-wide description.\n"
        f"- {SPOT_RULE}\n"
        f"- {SEAT_ROWS_RULE}\n"
        f"- {RAKED_SEATING}\n"
        f"- {HALL_SCALE} The room-wide entry states the size and ceiling height.\n"
        f"- {DRESSED_SET}\n"
        f"- {FUNCTIONAL_LAYOUT}\n"
        f"- {OPEN_CENTER}\n"
        f"- {SERVICE_COUNTER}\n"
        f"- {CABIN}\n"
        "- Separate distinct visual masses into their own `object` entries so 3D sketches draw them: wall art/posters "
        "  above a sofa, a TV/monitor on a credenza, and major floor stripes/rugs each get their own entry.\n"
        "- Baseline state only: NEVER add entries for future-state debris or damage (e.g. a dropped fuse, shattered "
        "  glass, a blown-off door) — baseline room views show only the initial intact state.\n"
        "- description: furniture type + exact room location (entrance-side / far-side / "
        "  left-wall / right-wall + distance estimate) + orientation + full item list on/near it.\n"
        "  Example: 'amanda-desk: 3rd glossy white plastic desk from the entrance on the "
        "  left-wall row. Ergonomic swivel chair behind it facing the right wall. "
        "  DELL 24\" monitor at center, Logitech keyboard in front, paper tray upper-right "
        "  corner, Panasonic desk phone lower-left, name holder at front edge.'\n"
        "- No vague phrases — 'standard equipment', 'various tools', 'usual items' are forbidden.\n"
        f"- Doors: {DOOR_HANDEDNESS}"
    )


def _design_section(design: str) -> str:
    return (f"## {design}\nKeep its materials, palette, fixtures and era in this view; where the current "
            "description departs from it, the shared design wins.\n\n") if design else ''


def _build_view_prompt(base: str, suffix: str, view_desc: str, vocabulary: list[dict], design: str = '') -> str:
    vocab_block = "\n".join(
        f"  [{item['id']}] {item['description']}" for item in vocabulary
    )
    return (
        "You are a set decorator writing a production-ready room description for a single "
        "camera view of a cinematic location.\n\n"
        f"## LOCATION: {base}\n"
        f"## VIEW: {suffix}\n{view_rule(suffix)}\n\n"
        "## SHARED NAMED-POSITION VOCABULARY (use these labels and descriptions verbatim):\n"
        f"{vocab_block}\n\n"
        f"{_design_section(design)}"
        "## CURRENT VIEW DESCRIPTION:\n"
        f"{view_desc}\n\n"
        "## YOUR TASK\n"
        "Rewrite the current view description using the shared vocabulary above. Rules:\n"
        "1. Every named position from the vocabulary must appear with its label in backticks, "
        "placed correctly for THIS camera angle. Items behind the camera MUST be listed ONLY at the very end as bare "
        "backticked IDs ('Behind the camera, not visible: `id-1`, `id-2`.') with ZERO visual details, colours or sub-items. "
        "Virtual floor `zone` entries describe only clear floor spacing without people or actions.\n"
        "2. Strict 1-point rectilinear perspective perpendicular (90°) to the opposite wall (never say 'wide shot' on "
        "side/reverse views). Use screen-space positions (image-left/center/right, foreground/midground/background) — "
        "do NOT write metric intervals measured from perpendicular walls. Describe objects on side walls near frame "
        "borders as foreshortened / partially cropped by the frame edge, and objects facing away by their rear/side faces.\n"
        "3. Add any equipment or props from the vocabulary that the current description omits.\n"
        "4. Preserve room dimensions, ceiling height, lighting, flooring, and architectural "
        "features from the current description.\n"
        f"   {DOOR_HANDEDNESS}\n"
        "5. End with: 'Empty room, no people, architectural photography.'\n"
        "6. CLOSED INVENTORY: include ONLY objects from the shared vocabulary above; drop any unanchored furniture, "
        "coat racks, side consoles, clipboards or extra openings from the current description, and state bare wall segments explicitly."
    )


_ARCHITECTURE_RULE = (
    "Doors, hatches, windows, arches and other openings exist ONLY where the story or the "
    "current description puts them: their count, wall and position are fixed. A plausible "
    "extra opening is a defect, because every camera view is generated from this text."
)


def _build_vocabulary_critique_prompt(base: str, text: str, entrance_desc: str,
                                      vocabulary: list[dict], bible: str = '', note: str = '') -> str:
    vocab = json.dumps(vocabulary, indent=1, ensure_ascii=False)
    return (
        "You are a script supervisor auditing a set decorator's named-position vocabulary "
        "before it is used to describe every camera view of one room.\n\n"
        f"## LOCATION: {base}\n\n"
        f"## NOVEL EXCERPT\n<STORY>{text}</STORY>\n\n"
        f"## CURRENT BASE DESCRIPTION (View-From-Entrance)\n{entrance_desc}\n\n"
        f"{_section(bible)}"
        f"## DRAFT VOCABULARY\n{vocab}\n\n"
        "## CHECK EACH ENTRY\n"
        f"1. Openings: {_ARCHITECTURE_RULE}\n"
        "2. Contradictions: nothing may contradict the story or the base description "
        "(materials, which wall, who sits where, what is on a desk).\n"
        "3. Physics: entries must fit the room dimensions without overlapping, block no "
        f"door, and face a direction the story allows. {FUNCTIONAL_LAYOUT} {OPEN_CENTER} {SERVICE_COUNTER} {CABIN}\n"
        "4. Duplicates: one id per physical object; no two ids for the same thing.\n"
        "5. Coverage: every prop or station the story uses in this room has an entry, and so does "
        "every STORY BIBLE feature (a later chapter uses it; it must exist from the first frame).\n"
        "6. View-neutral wording: no image-left/right; only entrance side, far side, left "
        "wall, right wall, with a distance estimate.\n"
        "7. Ids are kebab-case; keep existing ids unless the entry is removed.\n"
        f"8. Doors: {DOOR_HANDEDNESS} A door entry missing any of the three is a defect.\n"
        "9. Kind: an object has a footprint, a zone is free floor beside furniture, a room-wide entry is the "
        "room itself, its size, light or atmosphere. An entry for something absent is removed.\n"
        f"10. Spots: {SPOT_RULE} {SEAT_ROWS_RULE}\n"
        "11. Separate wall art, tabletop monitors and floor stripes into distinct object entries; remove any "
        "future-state debris/damage entry that is not present at scene baseline.\n"
        f"12. Dressing: {DRESSED_SET} A missing typical piece is a defect: add it.\n"
        f"13. Scale: {HALL_SCALE} A hall lower or smaller than its kind is a defect: correct the size and ceiling "
        "height in its room-wide entry.\n"
        f"{note}\n"
        "Return every defect in issues and the corrected named_positions. Typical set "
        "dressing the story does not contradict may stay; invented openings may not."
    )


def _build_view_critique_prompt(base: str, suffix: str, camera: str, original_desc: str,
                                draft: str, vocabulary: list[dict], missing: list[str], design: str = '') -> str:
    vocab_block = "\n".join(f"  [{item['id']}] {item['description']}" for item in vocabulary)
    missing_note = (
        f"\nDETERMINISTIC CHECK: these ids are missing from the draft: {', '.join(missing)}\n"
        if missing else ''
    )
    return (
        "You are a script supervisor auditing one camera view's room description.\n\n"
        f"## LOCATION: {base}\n## VIEW: {suffix}\n## CAMERA: {camera}\n{view_rule(suffix)}\n\n"
        f"## NAMED-POSITION VOCABULARY\n{vocab_block}\n\n"
        f"{_design_section(design)}"
        f"## ORIGINAL VIEW DESCRIPTION\n{original_desc}\n\n"
        f"## DRAFT TO AUDIT\n{draft}\n{missing_note}\n"
        "## CHECK\n"
        "1. Every vocabulary id appears in backticks. One behind the camera is stated as "
        "a bare backticked id only at the end ('Behind the camera, not visible: `id`.') — describing its look, colour "
        "or sub-items is a defect because image models draw described hidden objects.\n"
        "2. image-left / image-right / depth order are correct for THIS camera; derive them "
        "from the room-relative wording, do not copy another view's sides, and describe side-wall edge objects as "
        "foreshortened / partially cropped rather than full frontal.\n"
        f"3. {_ARCHITECTURE_RULE}\n"
        "4. CLOSED INVENTORY: no furniture, rack, console table, wall item or opening outside the NAMED-POSITION VOCABULARY (drop any unanchored item left over from the original description).\n"
        "5. Dimensions, ceiling height, materials, flooring and lighting from the original "
        "description are preserved.\n"
        "6. It ends with 'Empty room, no people, architectural photography.'\n"
        f"7. Doors: {DOOR_HANDEDNESS} A door whose hinge, handle or swing differs from the "
        "vocabulary is a defect.\n"
        + ("8. A material, colour, fixture or era that departs from the SHARED DESIGN is a defect.\n" if design else '')
        + "\n"
        "List every defect in issues and return the corrected description."
    )


def _critique_vocabulary(llm: BaseLLM, base: str, text: str, entrance_desc: str,
                         vocabulary: list[dict], bible: str = '', note: str = '') -> list[dict]:
    """One self-critique round on the vocabulary; keeps the draft if the critic fails."""
    result = llm.make_json(
        _build_vocabulary_critique_prompt(base, text, entrance_desc, vocabulary, bible, note),
        ROOM_VOCABULARY_CRITIQUE_SCHEMA,
    ) or {}
    for issue in result.get('issues') or []:
        logger.info(f"  🔎 {base} vocabulary: {issue}")
    revised = [p for p in result.get('named_positions') or [] if p.get('id')]
    if not revised:
        logger.warning(f"  ⚠️  {base}: vocabulary critique returned nothing — keeping draft")
        return vocabulary
    return revised


def _ascii_ids(base: str, vocabulary: list[dict]) -> list[dict]:
    """Ids are matched verbatim downstream: a stray Cyrillic letter ("birbanте-spot") must not survive."""
    fixed = []
    for p in vocabulary:
        kebab = re.sub(r'[^a-z0-9]+', '-', p['id'].lower().translate(CYR_TO_LAT)).strip('-')
        if kebab != p['id']:
            logger.warning(f"  ⚠️  {base}: id {p['id']!r} → {kebab!r}")
        fixed.append({**p, 'id': kebab})
    return fixed


def _missing_ids(desc: str, vocabulary: list[dict]) -> list[str]:
    return [item['id'] for item in vocabulary if item['id'] not in desc]


def _critique_view(llm: BaseLLM, base: str, suffix: str, original_desc: str, draft: str,
                   vocabulary: list[dict], design: str = '') -> str:
    """One self-critique round on a view description; keeps the draft if the critic fails."""
    camera = dict(_ROOM_VIEWS).get(suffix, '')
    result = llm.make_json(
        _build_view_critique_prompt(base, suffix, camera, original_desc, draft, vocabulary,
                                    _missing_ids(draft, vocabulary), design),
        ROOM_DETAIL_CRITIQUE_SCHEMA,
    ) or {}
    for issue in result.get('issues') or []:
        logger.info(f"  🔎 {base}-{suffix}: {issue}")
    return (result.get('revised_visual_desc') or '').strip() or draft


def _build_vocabulary(llm: BaseLLM, base: str, text: str, views: dict, story_bible, props: set[str],
                      names: set[str]) -> list[dict]:
    """Phase 1: the room's named positions, self-critiqued; [] when the model returns none."""
    logger.info(f"  📋 {base}: Phase 1 — building named-position vocabulary...")
    bible = place_block(story_bible, base)
    vocab_result = llm.make_json(_build_vocabulary_prompt(base, text, views, bible), ROOM_VOCABULARY_SCHEMA)
    if not vocab_result or not vocab_result.get('named_positions'):
        logger.warning(f"  ⚠️  {base}: vocabulary pass returned nothing — skipping")
        return []
    entrance_desc = views.get('View-From-Entrance', {}).get('visual_desc', '').strip()
    vocabulary = _critique_vocabulary(llm, base, text, entrance_desc, vocab_result['named_positions'], bible)
    room_m = (views.get('View-From-Entrance', {}).get('anchor_points') or {}).get('room_m') or _parse_room_dims(entrance_desc)
    room = ' '.join(p.get('description') or '' for p in vocabulary if p.get('kind') == 'room-wide') or entrance_desc
    if issues := (dressing_issues(vocabulary, room_m)  # one more round, told what is short
                  + center_issues(vocabulary, f'{base} {room}'.replace('-', ' '))
                  + scale_issues(room, room_m or _parse_room_dims(room), ceiling_stated_m(room))
                  + row_fit_issues(vocabulary, room_m or _parse_room_dims(room))):
        logger.warning(f"  ⚠️  {base}: {'; '.join(issues)}")
        vocabulary = _critique_vocabulary(llm, base, text, entrance_desc, vocabulary, bible,
                                          "DETERMINISTIC CHECK: " + '; '.join(issues) + '.')
    vocabulary = _split_seat_rows(base, _impersonal_zones(base, _drop_hand_props(base, _ascii_ids(base, vocabulary),
                                                                                   props), names))
    logger.info(f"  📐 {base}: {len(vocabulary)} named positions established")
    ids = {p['id'] for p in vocabulary} | {p['row'] for p in vocabulary if 'row' in p}
    if lost := [ft['id'] for ft in (find_entity(story_bible, base) or {}).get('features') or []
                if ft['id'] not in ids]:
        logger.warning(f"  ⚠️  {base}: story-bible features without a named position: {', '.join(lost)}")
    return vocabulary


OUTDOOR_TRUTH = 'View-Primary'


def _build_street_vocabulary_prompt(base: str, text: str, primary_desc: str, bible: str = '') -> str:
    ground = (f"- {OPEN_GROUND}\n" if open_ground(place_said(base, primary_desc)) else
              f"- {STREET_FRONTAGE}\n- {STREET_GROUND}\n- {CROSSROAD} {CROSSROAD_ENTRY}\n")
    return (
        "You are a production designer laying out an outdoor location before any image of it exists.\n\n"
        "Your task: the named-position vocabulary of this place: every building along it, every landmark and every "
        "spot people stand at. Its anchors are placed from it and every camera view is written from it, so it is "
        "view-neutral: a side is named as the View-Primary camera sees the place (left side, right side, far end, "
        "near end behind the camera, middle), a distance as metres from the near end.\n\n"
        f"## NOVEL EXCERPT (what happens here, which buildings and things the story names):\n<STORY>{text}</STORY>\n\n"
        f"## LOCATION: {base}\n\n"
        f"## CURRENT BASE DESCRIPTION (View-Primary):\n{primary_desc}\n\n"
        f"{_section(bible)}"
        "## RULES\n"
        "- length_m: how far the place runs from its near end to its far end; keep the description's figure, never over "
        f"{OUTDOOR_MAX_M} m: then the stretch where the action happens.\n"
        f"{ground}"
        f"- {RAKED_SEATING}\n"
        f"- {LANDMARKS}\n"
        "- Every other landmark, fixture and thing the story uses is an object entry with its side and height_m: "
        "a lamppost, a newsstand, a traffic light, a terrace's railing and tables. A door is told in its facade's "
        "description unless the story uses it; then it is an entry of its own.\n"
        f"- {SPOT_RULE} A zone lies by a landmark and is named after it, never after a person.\n"
        f"- {HAND_PROP_RULE}\n"
        "- One room-wide entry only for the place as a whole: its light and its era, never its ground, "
        "which is the separate entries above.\n"
        "- Every STORY BIBLE feature is here from the start: give each one an entry with its bible id as the id.\n"
        "- Baseline state only: no damage, debris, people or vehicles that arrive later.\n"
        "- description: what it is, how far from the near end, and its look (material, colour, storeys, signage "
        "without lettering). No vague phrases ('various shops', 'typical buildings').\n"
        f"- Doors: {DOOR_HANDEDNESS}"
    )


def _build_street_vocabulary(llm: BaseLLM, base: str, text: str, views: dict, story_bible, props: set[str],
                             names: set[str]) -> list[dict]:
    """An outdoor place's named positions, its facades covering each built side; one more round when they do not."""
    logger.info(f"  📋 {base}: building the street vocabulary...")
    primary = views.get(OUTDOOR_TRUTH, {})
    prompt = _build_street_vocabulary_prompt(base, text, primary.get('visual_desc', '').strip(),
                                             place_block(story_bible, base))
    place, result, issues = place_said(base, primary.get('visual_desc', '')), {}, []
    for _ in range(2):
        result = llm.make_json(prompt, STREET_VOCABULARY_SCHEMA) or {}
        vocabulary = [p for p in result.get('named_positions') or [] if p.get('id')]
        if not vocabulary:
            logger.warning(f"  ⚠️  {base}: street vocabulary returned nothing — skipping")
            return []
        length = float(result.get('length_m') or 0) or float(((primary.get('anchor_points') or {}).get('room_m')
                                                               or [0, 0])[1])
        issues = ((frontage_issues(vocabulary, length, place) if length else ['give length_m'])
                  + street_ground_issues(vocabulary, place) + open_ground_issues(vocabulary, place))
        if not issues:
            break
        logger.warning(f"  ⚠️  {base}: {'; '.join(issues)}")
        prompt += (f"\n\nYOUR PREVIOUS VOCABULARY:\n{json.dumps(result, ensure_ascii=False)}\nIT FAILED THESE "
                   "CHECKS — return it corrected, everything else unchanged:\n" + ''.join(f"- {i}\n" for i in issues))
    vocabulary = _impersonal_zones(base, _drop_hand_props(base, _ascii_ids(base, vocabulary), props), names)
    logger.info(f"  📐 {base}: {len(vocabulary)} named positions, {sum(map(is_facade, vocabulary))} facades"
                + (f" ({len(issues)} issue(s) left)" if issues else ''))
    return vocabulary


def street_line(p: dict) -> str:
    sizes = [f"{p['frontage_m']:g} m frontage" if p.get('frontage_m') else '',
             f"{p['width_m']:g} m wide" if p.get('width_m') else '',
             f"{p['height_m']:g} m tall" if p.get('height_m') else '']
    return f"  [{p['id']}] ({', '.join(filter(None, [p.get('side', 'none'), *sizes]))}) {p['description']}"


def _build_outdoor_view_prompt(base: str, suffix: str, view_desc: str, vocabulary: list[dict], design: str = '') -> str:
    vocab_block = "\n".join(map(street_line, vocabulary))
    return (
        "You are a production designer writing one camera view's description of an outdoor location.\n\n"
        f"## LOCATION: {base}\n## VIEW: {suffix}\n## CAMERA: {dict(_OUTDOOR_VIEWS).get(suffix, '')}\n"
        f"{view_rule(suffix)}\n\n"
        "## SHARED NAMED-POSITION VOCABULARY (sides as the View-Primary camera sees them; use the ids verbatim):\n"
        f"{vocab_block}\n\n"
        f"{_design_section(design)}"
        f"## CURRENT VIEW DESCRIPTION:\n{view_desc}\n\n"
        "## YOUR TASK\n"
        "Rewrite the current view description from the shared vocabulary. Rules:\n"
        "1. Keep its LOCATION TYPE, STATION, lens, ground, sky, light and closing line.\n"
        "2. Name every facade this camera sees, side by side in the order it sees them, its id in backticks with its "
        "storeys, colour, ground floor and trait; then every other vocabulary object it sees, in backticks, at its "
        "place. Left and right are this camera's: turn the vocabulary's sides as the CAMERA line says.\n"
        "3. What is behind the camera is listed only at the very end as bare backticked ids ('Behind the camera, "
        "not visible: `id-1`, `id-2`.'), with no look.\n"
        "4. CLOSED INVENTORY: no building, opening or landmark outside the vocabulary.\n"
        f"5. {DOOR_HANDEDNESS}"
    )


def _save_view(project: Project, name: str, **fields) -> bool:
    """Write fields into a view's JSON; an existing PNG predates them and re-renders."""
    sname = safe_name(name)
    json_path = project.ref_dir / f"{sname}.json"
    try:
        char = json.loads(json_path.read_text(encoding='utf-8')) | fields
        if 'visual_desc' in fields and (project.ref_dir / f"{sname}.png").exists():
            char['needs_regenerate'] = True
        atomic_write(json_path, json.dumps(char, indent=2, ensure_ascii=False))
    except (OSError, ValueError) as e:
        logger.warning(f"  ⚠️  Failed to save {name}: {e}")
        return False
    project.character_info[name] = char
    return True


# detailed in every scope: room-plan, the VFE QA and the outdoor anchors read them
TRUTH_SUFFIXES = ('View-From-Entrance', 'View-To-Entrance', OUTDOOR_TRUTH)


def _detail_room(llm: BaseLLM, project: Project, text: str, story_bible, base: str, views: dict, vocabulary,
                 suffixes: list[str], workers: int, outdoor: bool = False) -> None:
    """One room: its vocabulary (from its template, saved, or built), then each view's description from it.
    A new vocabulary unmarks the room's detailed views outside ``suffixes``: their ids are the old one's."""
    if fixed := next(filter(None, map(vehicle_templates.vocabulary, views.values())), None):
        # a template's layout is fixed and its views were cast against it: its vocabulary, no rewrite
        saved = sum(_save_view(project, f"{base}-{s}", room_vocabulary=fixed, details_applied=True) for s in suffixes)
        logger.info(f"  📋 {base}: vocabulary from template {views[suffixes[0]].get('template')} ({saved} views)")
        return
    if vocabulary:
        logger.info(f"  📋 {base}: {len(suffixes)} view(s) added after detailing — "
                    f"writing them from the saved vocabulary")
    else:
        vocabulary = (_build_street_vocabulary if outdoor else _build_vocabulary)(
            llm, base, text, views, story_bible, _prop_keys(project.character_info), _name_words(project.character_info))
        if not vocabulary:
            return
        for s in views.keys() - set(suffixes):
            if views[s].get('details_applied'):
                _save_view(project, f"{base}-{s}", details_applied=False)

    present_views = [(suffix, views[suffix]) for suffix in suffixes]
    design = place_design(story_bible, find_entity(story_bible, base))

    logger.info(f"  📋 {base}: Phase 2 — enriching {len(present_views)} views, {workers} at a time...")

    def _enrich_view(args: tuple) -> tuple[str, str]:
        suffix, info = args
        full_name = f"{base}-{suffix}"
        view_desc = info.get('visual_desc', '').strip()
        prompt = (_build_outdoor_view_prompt if outdoor else _build_view_prompt)(base, suffix, view_desc, vocabulary, design)
        enriched = (llm.make_json(prompt, ROOM_DETAIL_SCHEMA) or {}).get('enriched_visual_desc', '').strip()
        if enriched and outdoor:  # the room critique audits a room's walls and closing line
            if missing := _missing_ids(enriched, vocabulary):
                logger.warning(f"  ⚠️  {full_name}: ids missing: {', '.join(missing)}")
        elif enriched:
            enriched = _critique_view(llm, base, suffix, view_desc, enriched, vocabulary, design)
            if missing := _missing_ids(enriched, vocabulary):
                logger.warning(f"  ⚠️  {full_name}: ids still missing after critique: "
                               f"{', '.join(missing)}")
        return full_name, enriched

    with ThreadPoolExecutor(max_workers=workers) as executor:
        view_results = list(executor.map(_enrich_view, present_views))

    updated = 0
    for name, enriched in view_results:
        if not enriched:
            logger.warning(f"  ⚠️  {name}: empty result — skipping")
            continue
        if name not in project.character_info:
            logger.warning(f"  ⚠️  Unknown ref '{name}' — skipping")
            continue

        if _save_view(project, name, visual_desc=enriched, room_vocabulary=vocabulary, details_applied=True):
            logger.info(f"  ✏️  {name}: visual_desc enriched ({len(enriched)} chars)")
            updated += 1

    logger.info(f"  ✅ {base}: {updated} views updated")


def _in_scope(project: Project, views: str):
    """(base, suffix) → whether ``views`` (room_qa.VIEW_SCOPES) details it: the truth views always; 'used' adds
    those a panel's location_references names."""
    if views == 'all':
        return lambda base, suffix: True
    used = used_views(project) if views == 'used' else set()
    return lambda base, suffix: suffix in TRUTH_SUFFIXES or safe_name(f'{base}-{suffix}') in used


def detail_room_refs(text: str, llm: BaseLLM, project: Project, force: bool = False,
                     views: str = 'all') -> list[str]:
    """Enrich Room ref visual_desc with named furniture, equipment, and per-character anchor labels; a grounded
    Outdoor place (not a rooftop) gets a street vocabulary instead: its buildings side by side (STREET_FRONTAGE),
    landmarks and spots, which its anchors place, and its views rewritten from it with no critique round.

    Two-phase per room, each phase followed by one self-critique round:
      Phase 1 — one LLM call derives a view-neutral named-position vocabulary (roles, equipment,
                 anchor labels). Short focused output, not view-specific.
      Phase 2 — one LLM call per view (parallel) writes the enriched visual_desc for that angle,
                 injecting the Phase 1 vocabulary verbatim.

    The vocabulary is saved as room_vocabulary: the VFE QA inventory.

    Runs AFTER casting, BEFORE refs. Sets needs_regenerate=True on views with existing PNGs.
    Idempotent: a detailed room is skipped unless force=True, except for views added after it was
    detailed (no details_applied): those are written from the room's saved vocabulary.
    ``views`` ('all' | 'truth' | 'used') limits the views written; a template room writes all (no calls).
    Rooms run in parallel; a room that raises is logged and the others go on. → the rooms that failed.
    """
    load_character_refs(project)

    room_suffixes = [s for s, _ in _ROOM_VIEWS]
    street_suffixes = sorted((s for s, _ in _OUTDOOR_VIEWS), key=len, reverse=True)  # longest first: -Wide ones

    rooms: dict[str, dict[str, dict]] = {}
    outdoor = set()
    for name, info in project.character_info.items():
        if info.get('type') == 'Room':
            suffixes = room_suffixes
        elif info.get('type') == 'Outdoor' and info.get('ground') is not False and not rooftop(name):
            suffixes = street_suffixes  # a rooftop is laid out on its roof box, open water has no sides
        else:
            continue
        if suffix := next((s for s in suffixes if name.endswith(f'-{s}')), None):
            base = name[:-(len(suffix) + 1)]
            rooms.setdefault(base, {})[suffix] = info
            if suffixes is street_suffixes:
                outdoor.add(base)

    if not rooms:
        logger.info("  ℹ️  No Room or Outdoor refs found.")
        return []

    in_scope = _in_scope(project, views)
    targets = []  # (base, views, saved vocabulary or None, suffixes to write)
    left = 0
    for base, room in rooms.items():
        saved = next((v['room_vocabulary'] for v in room.values()
                      if v.get('details_applied') and v.get('room_vocabulary')), None)
        template = any(map(vehicle_templates.vocabulary, room.values()))
        scoped = [s for s in (street_suffixes if base in outdoor else room_suffixes)
                  if s in room and (template or in_scope(base, s))]
        left += sum(force or not v.get('details_applied') for s, v in room.items() if s not in scoped)
        pending = [s for s in scoped if not room[s].get('details_applied')]
        if force or not saved:
            targets.append((base, room, None, scoped))
        elif pending:
            targets.append((base, room, saved, pending))
    if left:
        logger.info(f"  ℹ️  {left} view(s) outside VIEWS={views} left as they are: "
                    "a later detail-rooms run writes them from the saved vocabulary")

    if not targets:
        logger.info("  ✅ All room refs already have details applied (use --force to redo).")
        return []

    story_bible = load_bible(project.bible_dir)
    # rooms in parallel, each room's views in parallel: AI_CONCURRENCY calls in flight in all
    rooms_at_once = min(len(targets), project.max_workers)
    views_at_once = max(1, project.max_workers // rooms_at_once)
    logger.info(f"  🏢 Detailing {len(targets)} room(s), {rooms_at_once} at a time...")

    def detail(target: tuple) -> bool:
        base = target[0]
        try:
            _detail_room(llm, project, text, story_bible, *target, workers=views_at_once, outdoor=base in outdoor)
            return True
        except Exception:  # one room's failure leaves the others' work saved
            logger.exception(f"  ❌ {base}: detailing failed")
            return False

    with ThreadPoolExecutor(max_workers=rooms_at_once) as ex:
        done = list(ex.map(detail, targets))
    if failed := [t[0] for t, ok in zip(targets, done) if not ok]:
        logger.error(f"  ❌ detail-rooms: {len(failed)} room(s) failed: {', '.join(failed)}")
    else:
        logger.info("  ✅ detail-rooms done.")
    return failed
