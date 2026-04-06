"""Batch LLM anchor classifier and compound 3D custom-shape generator for room/outdoor sketches.

Replaces brittle keyword regexes with a single batched structured LLM call per room, cached on disk
under `<ref_dir>/.shape_cache/shapes.json`. Standard furniture keeps its built-in procedural builder
(`operations: []`), while unmatched (`generic`) or setting-specific silhouettes (portals, arches,
Russian stoves, multi-CRT consoles, twin transformers, tripod plant stands) receive a 2–8 primitive
3D recipe rendered by `lib.studio.geometry.render3d.shapes._custom_shape`.
"""
import hashlib
import json
import logging
import math
import threading
from pathlib import Path

from lib.core.schemas import ANCHOR_SHAPE_OP_TYPES, ANCHOR_SHAPE_SCHEMA, ANCHOR_SHAPE_TONES
from lib.core.utils import atomic_write, safe_name
from lib.llm.base import BaseLLM
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import (
    ANCHOR_CATEGORIES,
    DEFAULT_CATEGORY,
    DEFAULT_FOOTPRINT_M,
    DEFAULT_HEIGHT_M,
    SKIP_CATEGORY,
    ZERO_FOOTPRINT,
    classify_object,
    door_opens,
    is_spot,
    keyword_dims_m,
)

logger = logging.getLogger(__name__)

SHAPE_CACHE_VERSION = 1
BATCH_LIMIT = 24
_CACHE_LOCK = threading.Lock()

_BUILT_IN_GUIDE = (
    "Built-in procedural 3D builders (leave `operations: []` and `shape: ''` ONLY when the built-in geometry "
    "already matches the object's silhouette well):\n"
    "- table: flat rectangular top on 4 legs (or pedestal if <0.72m square); NO monitors or hutches on top.\n"
    "- counter: solid rectangular plinth + carcass + countertop.\n"
    "- chair: 4-legged chair with backrest (or 5-star castor office chair if office/swivel/operator; padded block if stool/ottoman).\n"
    "- sofa: cushioned sofa or armchair with armrests and back pillows.\n"
    "- bed: bed frame with headboard, footboard, mattress, duvet and pillows.\n"
    "- bench: slatted bench with backrest and end frames.\n"
    "- shelf: open 5-tier shelving unit / bookcase.\n"
    "- cabinet: single rectangular box cabinet with 1–2 front doors.\n"
    "- monitor: single flat screen/TV on a desk stand.\n"
    "- door: rectangular door frame with animated hinged/sliding/roll-up leaf (KEEP `operations: []` for ALL movable hinged/sliding doors!).\n"
    "- window: framed window with mullions and semi-transparent glass pane (KEEP `operations: []` for standard rectangular windows).\n"
    "- batten: linear ceiling light strip / fluorescent tube.\n"
    "- lamp: floor or table lamp with round base, pole and conical shade.\n"
    "- lamppost: tall street lamp post with lantern head.\n"
    "- artwork: framed wall picture/mirror/poster.\n"
    "- panel: flat wall enclosure box or partition slab.\n"
    "- patch: thin flat ground or floor strip — rug, carpet, stripe, stain or roadway (asphalt, tarmac, cobblestone).\n"
    "- column: round shaft on square plinth with capital.\n"
    "- plant: floor pot (bottom 30%) + stem + foliage crown (NOT a tall tripod stand).\n"
    "- tree / hedge / parasol / pool / fence / gate / balustrade / parapet / balcony / pitched_roof / curb / sidewalk: standard outdoor/architectural shapes.\n"
    "- staircase / platform / ladder: straight stair flight with rails, flat landing/stage slab, two-rail ladder.\n"
    "- crate / extinguisher / spool / pipe / tray / vehicle / wheelchair / quadruped / crowd_cluster: standard silhouettes.\n"
    "- skip: small loose hand props <30 cm (mug, cup, pen, paper, dropped fuse, phone, remote, loose pillow) or virtual spots.\n"
    "- generic: anything else — ALWAYS provide custom `operations` (2–8 primitives) when `category` is `generic`!"
)


def _num(val, default: float = 0.0) -> float:
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def local_object_dims_m(obj: dict, room_m: tuple[float, float], room_h: float) -> tuple[float, float, float]:
    """Compute (W, D, H) in object-local metres matching `room_sketch.build_sketch_spec` orientation."""
    width_m, depth_m = float(room_m[0]), float(room_m[1])
    wx = max(0.0, min(1.0, _num(obj.get('width_x'))))
    dy = max(0.0, min(1.0, _num(obj.get('depth_y'))))
    fallback_cat = classify_object({k: v for k, v in obj.items() if k != 'category'})
    cat = fallback_cat if fallback_cat != SKIP_CATEGORY else DEFAULT_CATEGORY
    kw_h, kw_span, kw_depth = keyword_dims_m(obj)
    eh = _num(obj.get('height_m'))
    h_m = eh if eh > 0 else (kw_h or DEFAULT_HEIGHT_M.get(cat, 0.6))
    if wx < ZERO_FOOTPRINT and dy < ZERO_FOOTPRINT:
        d_span, d_depth = DEFAULT_FOOTPRINT_M.get(cat, (0.4, 0.4))
        return round(kw_span or d_span, 3), round(kw_depth or d_depth, 3), round(h_m, 3)
    sx, sy = max(0.05, wx * width_m), max(0.05, dy * depth_m)
    facing = _num(obj.get('facing_degrees_y'), -1.0)
    if cat == 'door':
        return round(max(sx, sy), 3), round(min(sx, sy), 3), round(h_m, 3)
    if facing >= 0:
        ang = math.radians(facing)
        if abs(math.sin(ang)) > abs(math.cos(ang)):
            sx, sy = sy, sx
    return round(sx, 3), round(sy, 3), round(h_m, 3)


def _object_key(obj: dict, dims_m: tuple[float, float, float], vocab_desc: str) -> str:
    payload = [
        SHAPE_CACHE_VERSION,
        str(obj.get('id') or ''),
        str(obj.get('label') or ''),
        (vocab_desc or str(obj.get('notes') or ''))[:280],
        [round(v, 2) for v in dims_m],
        round(_num(obj.get('z')), 2),
        str(obj.get('opens') or ''),
    ]
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _cache_file(ref_dir: Path | None) -> Path | None:
    return (Path(ref_dir) / '.shape_cache' / 'shapes.json') if ref_dir else None


def _load_cache(path: Path | None) -> dict:
    if not path or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(path: Path | None, updates: dict) -> None:
    if not path or not updates:
        return
    with _CACHE_LOCK:
        merged = _load_cache(path) | updates
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(merged, indent=2, ensure_ascii=False))


def _sanitize_ops(raw_ops: list) -> list[dict]:
    cleaned = []
    for op in (raw_ops or [])[:10]:
        if not isinstance(op, dict):
            continue
        kind = str(op.get('type') or op.get('op') or '').lower().strip()
        if kind not in ANCHOR_SHAPE_OP_TYPES:
            continue
        entry: dict = {
            'type': kind,
            'x': round(_num(op.get('x')), 3),
            'y': round(_num(op.get('y')), 3),
            'z': round(max(0.0, _num(op.get('z'))), 3),
            'h': round(max(0.02, _num(op.get('h'), 0.1)), 3),
        }
        for num_key in ('w', 'd', 'r', 'r_top', 'w_top', 'd_top', 'shift_y', 'border', 'pitch', 'roll', 'dx', 'dy', 'dz'):
            if op.get(num_key) is not None:
                val = _num(op.get(num_key))
                if num_key in ('w', 'd', 'r', 'w_top', 'd_top', 'border'):
                    val = max(0.01, val)
                elif num_key == 'r_top':
                    val = max(0.0, val)
                entry[num_key] = round(val, 3)
        if (axis := str(op.get('axis') or '').upper()) in ('X', 'Y', 'Z') and axis != 'Z':
            entry['axis'] = axis
        if (tone := str(op.get('tone') or '').lower()) in ANCHOR_SHAPE_TONES and tone != 'base':
            entry['tone'] = tone
        if (cnt := int(_num(op.get('count'), 1))) > 1:
            entry['count'] = min(12, cnt)
        cleaned.append(entry)
    return cleaned


def _build_batch_prompt(items: list[dict], visual_desc: str) -> str:
    cats = ', '.join(ANCHOR_CATEGORIES)
    rows = '\n'.join(
        f"- id={it['id']!r} | label={it['label']!r} | local_dims_m=[W={it['dims'][0]:.2f}, D={it['dims'][1]:.2f}, H={it['dims'][2]:.2f}] "
        f"| z_center_frac={it['z']:.2f} | opens={it['opens']!r} | detail={it['detail']!r}"
        for it in items
    )
    return (
        "You are a 3D technical art director classifying room/location anchor objects for a procedural 3D sketch renderer.\n\n"
        f"SETTING / LOCATION CONTEXT:\n{(visual_desc or '(none)')[:650]}\n\n"
        f"ALLOWED `category` VALUES:\n{cats}\n\n"
        f"{_BUILT_IN_GUIDE}\n\n"
        "RULES:\n"
        "1. Pick the exact `category` for physical behaviour (walkability, seating, door opening, colour). "
        "A woven basket of blankets (~0.5 m tall) is `crate` (NOT `skip`); a wall siren or industrial transformer is `cabinet` or `generic`.\n"
        "2. Set `placement`: 'floor' (stands on floor/ground/landing), 'wall' (mounted on or recessed into a wall above the floor), or 'ceiling' (hung from ceiling).\n"
        "3. WHEN TO LEAVE `operations: []` and `shape: ''`:\n"
        "   - Standard chairs, sofas, beds, simple tables, bookshelves, standard rectangular windows, rugs (`patch`), wall paintings (`artwork`), and ALL movable hinged/sliding doors (`opens` != '' and `opens` != 'none').\n"
        "4. WHEN TO GENERATE `shape` + `operations` (2–8 coarse 3D primitives):\n"
        "   - ALWAYS when `category` is `generic`.\n"
        "   - Whenever the object's silhouette in this era/setting differs markedly from the generic built-in model: "
        "e.g. an antique columned portal or arched doorway (`category: 'door'`, `opens: 'none'`), a Russian brick stove with chimney, "
        "an altar, a sloped control console topped with 3 CRT monitors (`category: 'table'`), twin finned power transformers on plinths, "
        "a tripod corner plant stand (`category: 'plant'`), a cylindrical woven basket, a wall siren horn, a medieval well or sci-fi reactor.\n"
        "5. LOCAL METRIC COORDINATE SYSTEM for `operations` (fits inside `[W, D, H]` metres of that object):\n"
        "   - `x` in `[-W/2, +W/2]`: horizontal left-to-right centre (`0` = centre).\n"
        "   - `y` in `[-D/2, +D/2]`: horizontal front-to-back centre (`-D/2` = front face toward room, `+D/2` = back against wall).\n"
        "   - `z` in `[0, H]`: BOTTOM elevation of the primitive (`z=0` rests on the object's bottom; stack parts cleanly so `z_next = z_prev + h_prev`).\n"
        "   - Primitives: `box` (w,d,h), `prism` (w,d,w_top,d_top,h,shift_y), `cyl` (r,h,axis), `cone` (r,r_top,h,axis), `sphere` (r,h=2*r), `frame` (w,d,h,border), `arch` (w,d,h,border).\n"
        "   - Use `count` + `dx`/`dy`/`dz` to repeat rows of columns, monitors, fins, or insulators cleanly.\n\n"
        f"OBJECTS TO CLASSIFY:\n{rows}\n"
    )


def classify_anchor_shapes(
    anchor_points: dict,
    llm: BaseLLM | None,
    *,
    ref_dir: Path | None = None,
    room_vocabulary: list[dict] | None = None,
    visual_desc: str = '',
    force: bool = False,
) -> dict:
    """Classify `anchor_points['objects']` in batches and synthesize `custom_shape` recipes where needed."""
    if not anchor_points or not isinstance(anchor_points.get('objects'), list) or not anchor_points['objects']:
        return anchor_points
    room_m = anchor_points.get('room_m')
    if not isinstance(room_m, (list, tuple)) or len(room_m) < 2 or min(_num(room_m[0]), _num(room_m[1])) <= 0:
        return anchor_points
    dims_room = (float(room_m[0]), float(room_m[1]))
    room_h, _ = resolve_room_height_m(anchor_points, visual_desc)
    vocab_map = {p['id']: p.get('description', '') for p in (room_vocabulary or []) if isinstance(p, dict) and p.get('id')}

    cache_path = _cache_file(ref_dir)
    cache = {} if force else _load_cache(cache_path)
    pending: list[dict] = []
    keys_by_index: dict[int, tuple[str, tuple[float, float, float]]] = {}

    objects = [dict(o) for o in anchor_points['objects']]
    for idx, obj in enumerate(objects):
        oid = str(obj.get('id') or f'object-{idx}')
        if is_spot(obj):
            obj['category'] = SKIP_CATEGORY
            continue
        dims_m = local_object_dims_m(obj, dims_room, room_h)
        detail = vocab_map.get(oid) or str(obj.get('notes') or '')
        key = _object_key(obj, dims_m, detail)
        keys_by_index[idx] = (key, dims_m)
        if not force and obj.get('shape_key') == key and obj.get('category') in ANCHOR_CATEGORIES:
            continue
        if not force and key in cache:
            hit = cache[key]
            obj['category'] = hit['category']
            if hit.get('placement'):
                obj['placement'] = hit['placement']
            if hit.get('custom_shape'):
                obj['custom_shape'] = hit['custom_shape']
            else:
                obj.pop('custom_shape', None)
            obj['shape_key'] = key
            continue
        pending.append({
            'idx': idx, 'id': oid, 'key': key, 'dims': dims_m,
            'label': str(obj.get('label') or oid),
            'z': _num(obj.get('z')),
            'opens': door_opens(obj),
            'detail': detail[:240],
        })

    if not pending or llm is None:
        return {**anchor_points, 'objects': objects}

    new_cache: dict = {}
    for start in range(0, len(pending), BATCH_LIMIT):
        batch = pending[start:start + BATCH_LIMIT]
        try:
            reply = llm.make_json(_build_batch_prompt(batch, visual_desc), schema=ANCHOR_SHAPE_SCHEMA)
        except Exception as exc:
            logger.warning(f"  ⚠️  LLM shape classifier failed ({exc}); keeping fallback categories")
            break
        returned = {
            str(item.get('id') or ''): item
            for item in ((reply or {}).get('objects') or [])
            if isinstance(item, dict) and item.get('id')
        }
        if not returned:
            continue
        for it in batch:
            got = returned.get(it['id'])
            if not got:
                continue
            obj = objects[it['idx']]
            cat = str(got.get('category') or '').strip().lower()
            if cat not in ANCHOR_CATEGORIES:
                cat = classify_object({k: v for k, v in obj.items() if k != 'category'})
            placement = str(got.get('placement') or '').strip().lower()
            placement = placement if placement in ('floor', 'wall', 'ceiling') else ''
            ops = _sanitize_ops(got.get('operations') or [])
            # Keep movable hinged/sliding doors on the procedural `_door` builder so `leaf_state` works.
            if cat == 'door' and it['opens'] not in ('', 'none'):
                ops = []
            custom = (
                {'shape': str(got.get('shape') or it['label']).strip() or it['id'],
                 'dims_m': list(it['dims']),
                 'operations': ops}
                if ops else None
            )
            obj['category'] = cat
            if placement:
                obj['placement'] = placement
            if custom:
                obj['custom_shape'] = custom
            else:
                obj.pop('custom_shape', None)
            obj['shape_key'] = it['key']
            new_cache[it['key']] = {
                'category': cat,
                **({'placement': placement} if placement else {}),
                **({'custom_shape': custom} if custom else {}),
            }

    _save_cache(cache_path, new_cache)
    custom_count = sum(1 for o in objects if (o.get('custom_shape') or {}).get('operations'))
    if new_cache:
        logger.info(f"  🧩 Classified {len(new_cache)} anchor shape(s) ({custom_count} custom 3D recipe(s) in place)")
    return {**anchor_points, 'objects': objects}


def ensure_project_shapes(
    project,
    llm: BaseLLM | None,
    *,
    room_filter: set[str] | None = None,
    force: bool = False,
) -> int:
    """Backfill LLM categories and custom 3D shapes on anchored Room/Outdoor truth JSONs."""
    if llm is None:
        return 0
    wanted = {r.lower() for r in room_filter} if room_filter else None
    updated = 0
    for name, info in sorted((project.character_info or {}).items()):
        kind = info.get('type')
        suffix = 'View-From-Entrance' if kind == 'Room' else ('View-Primary' if kind == 'Outdoor' else None)
        if not suffix or not name.endswith(f'-{suffix}') or info.get('template'):
            continue
        base = name[: -(len(suffix) + 1)]
        if wanted and base.lower() not in wanted and name.lower() not in wanted:
            continue
        anchors = info.get('anchor_points')
        if not isinstance(anchors, dict) or not anchors.get('objects'):
            continue
        needs = force or any(
            not is_spot(o) and (o.get('category') not in ANCHOR_CATEGORIES or not o.get('shape_key'))
            for o in anchors['objects']
        )
        if not needs:
            continue
        new_anchors = classify_anchor_shapes(
            anchors, llm, ref_dir=project.ref_dir,
            room_vocabulary=info.get('room_vocabulary'),
            visual_desc=info.get('visual_desc', ''),
            force=force,
        )
        json_path = project.ref_dir / f"{safe_name(name)}.json"
        if json_path.exists():
            data = json.loads(json_path.read_text(encoding='utf-8'))
            data['anchor_points'] = new_anchors
            atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
            project.character_info[name] = data
            updated += 1
    return updated
