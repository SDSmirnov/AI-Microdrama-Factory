"""Buildings and vessels that group places under one design."""
import logging
from pathlib import Path

from lib.core.schemas import BIBLE_COMPLEX_SCHEMA, COMPLEX_KINDS
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import Progress, _ask, _cached, _hash
from lib.studio.bible.bible_query import find_entity
from lib.studio.bible.enrichment import _WORLD_DESCRIBE, _said
from lib.studio.bible.extraction import _world_block
from lib.studio.bible.ref_names import ref_key

logger = logging.getLogger(__name__)

# ── pass 4: complexes ───────────────────────────────────────────────────────────
COMPLEX_BATCH = 150        # place rows per complexes call; a longer book is windowed in story order, groups carried over
COMPLEX_LOOK_CHARS = 300   # of each place's visual_desc shown: enough for its materials, not its furniture
_COMPLEX_TYPES = ('Room', 'Outdoor', 'Vehicle')


def _story_pos(e: dict, rank: dict[str, int]) -> tuple:
    """(chapter rank, offset) of the entity's first reference in reading order."""
    return min(((rank.get(r['chapter'], len(rank)), r.get('offset') or 0) for r in e['refs']),
               default=(min((rank.get(c, len(rank)) for c in e['chapters']), default=len(rank)), 0))


def _place_row(e: dict) -> str:
    return (f"  {e['key']} | {e['type']} | {e['ref_name']} | {', '.join(e['aliases'][:4])} | {e['role']} | "
            f"{', '.join(e['chapters'][:4])} | {(e.get('visual_desc') or '')[:COMPLEX_LOOK_CHARS]}")


def _complexes_prompt(rows: list[str], known: list[dict], fixed: dict[str, dict], world: str = '') -> str:
    known_rows = "\n".join(f"  {c['name']} ({c['kind']}): {', '.join(c['members'])}" for c in known) or "  (none)"
    fixed_rows = "\n".join(f"  {name}: {', '.join(f['members'])}" for name, f in fixed.items())
    fixed_block = (f"\nFIXED GROUPS (set by hand: return each with exactly these members and write its design; "
                   f"no other key joins them):\n{fixed_rows}\n" if fixed else '')
    return f"""You are a production designer reading a novel's continuity bible before any set is built. Each place row: key | type | ref_name | aliases | role | chapters | look.

Group the places that are parts of ONE physical structure or vessel: the rooms of one apartment, house, office, building, ship, spaceship or station, the grounds of one estate, a vessel and its own compartments. Two places of different buildings never share a group, however alike they look; a place that is part of nothing bigger (a street, a forest, a lone shop) is in no group. A group has two or more members, listed by key.
design: the look every place of the group shares — era, architecture, materials of walls, floors and ceilings, palette, lighting fixtures, signage and markings, wear — from the members' looks, citing the member key in brackets after each detail ([battleship-corridor]), and from the story world's material culture. Never one room's furniture or function, and nothing the looks neither give nor imply.
When the group is one building seen from outside and from within, or from several sides, the design also gives its body once, in metres, a real one's where the looks are silent: outer width and length, eaves and ridge height, roof, colour of the walls outside, and each outside door — single or double leaf, its width and height, its shape and colour, the wall it is in, its hinge side as seen from outside and the way it opens (a hinge on the left from outside is on the right from inside). A room of it is no wider, longer or higher than that body.
seen_from: keys outside the group whose look shows this structure in the distance or beside them (the woods the church stands over); they are no members.
duplicates: two or more keys that are one and the same place under two names (a ship's corridor named once in English, once in the text's own language). Keep both in the group; only report them.
{_world_block(world, _WORLD_DESCRIBE)}
KNOWN GROUPS (from earlier rows: extend one under its exact name, never rename it):
{known_rows}
{fixed_block}
PLACES:
{chr(10).join(rows)}"""


def _fixed_complexes(overrides: dict | None, entities: dict[str, dict]) -> dict[str, dict]:
    """custom_prompts/config.json `complexes`: {name: [member, …]} or {name: {members: [...], anchor: member}};
    members by key, ref_name or alias. → {name: {members: [key], anchor: key | ''}}."""
    lookup, out = {'entities': entities}, {}
    for name, spec in (overrides or {}).items():
        spec = spec if isinstance(spec, dict) else {'members': spec}
        keys = []
        for m in spec.get('members') or []:
            if (e := find_entity(lookup, m)) and e['type'] in _COMPLEX_TYPES:
                keys.append(e['key'])
            else:
                logger.warning(f"  ⚠️  complexes override {name}: {m!r} is no place of the bible — ignored")
        anchor = (find_entity(lookup, spec['anchor']) or {}).get('key', '') if spec.get('anchor') else ''
        out[name] = {'members': list(dict.fromkeys(keys)), 'anchor': anchor if anchor in keys else ''}
        if spec.get('anchor') and not out[name]['anchor']:
            logger.warning(f"  ⚠️  complexes override {name}: anchor {spec['anchor']!r} is not a member — ignored")
    return out


def check_complexes(raw: list[dict], entities: dict[str, dict], order: list[str],
                    fixed: dict[str, dict] | None = None) -> dict[str, dict]:
    """The model's groups held to the bible: hand-fixed groups first and whole; members must exist and be places;
    each key lands in one complex (first wins); 2+ members; the first Vehicle member is the complex's vehicle; the
    anchor is the Room member with the most references (ties: first in story order), else such an Outdoor member,
    unless fixed. → {key: {name, kind, members, vehicle, design, anchor, seen_from}}."""
    rank = {ch: i for i, ch in enumerate(order)}
    fixed = fixed or {}
    by_key = {ref_key(c.get('name') or ''): c for c in raw if isinstance(c, dict)}

    def design_for(name: str, members: list[str]) -> dict:
        """A fixed group's text: the model's group of its name, else the one sharing most of its members."""
        shared = {k: len(set(c.get('members') or []) & set(members)) for k, c in by_key.items()}
        best = max(shared, key=shared.get, default='')
        return by_key.get(ref_key(name)) or (by_key[best] if shared.get(best) else {})

    groups = [{**design_for(n, f['members']), 'name': n, 'members': f['members'], 'anchor': f['anchor']}
              for n, f in fixed.items()]
    groups += [c for k, c in by_key.items() if k and k not in {ref_key(n) for n in fixed}]
    taken = {m for f in fixed.values() for m in f['members']}
    out: dict[str, dict] = {}
    for g in groups:
        key, is_fixed = ref_key(g['name']), g['name'] in fixed
        members = []
        for m in dict.fromkeys(str(m).strip() for m in g.get('members') or []):
            if (e := entities.get(m)) is None or e['type'] not in _COMPLEX_TYPES:
                logger.warning(f"  ⚠️  complex {g['name']}: {m!r} is no place of the bible — dropped")
            elif m in taken and not is_fixed:
                logger.warning(f"  ⚠️  complex {g['name']}: {m} already in another complex — the first keeps it")
            else:
                members.append(m)
        taken.update(members)
        if len(members) < 2:
            logger.info(f"  ⏭️  complex {g['name']}: {len(members)} member(s) — no sibling to match, dropped")
            continue
        vehicles = [m for m in members if entities[m]['type'] == 'Vehicle']
        if len(vehicles) > 1:
            logger.warning(f"  ⚠️  complex {g['name']}: vehicles {', '.join(vehicles)} — {vehicles[0]} is its hull")
        anchor = g.get('anchor') or next((
            min(ms, key=lambda m: (-len(entities[m]['refs']), _story_pos(entities[m], rank)))
            for t in ('Room', 'Outdoor') if (ms := [m for m in members if entities[m]['type'] == t])), '')
        out[key] = {'name': g['name'].strip(), 'kind': g.get('kind') if g.get('kind') in COMPLEX_KINDS else 'other',
                    'members': members, 'vehicle': vehicles[0] if vehicles else '',
                    'design': _said(g.get('design') or ''), 'anchor': anchor,
                    'seen_from': [m for m in g.get('seen_from') or [] if m not in members
                                  and (entities.get(m) or {}).get('type') == 'Outdoor']}
    return out


def _complexes(entities: dict[str, dict], order: list[str], llm: BaseLLM, cache: Path, force: bool,
               world: str = '', overrides: dict | None = None) -> tuple[dict[str, dict], list[dict]]:
    """Pass 4: places grouped into the structures they are parts of, each with one design text.
    → (complexes, duplicates). One call per COMPLEX_BATCH places in story order, cached."""
    rank = {ch: i for i, ch in enumerate(order)}
    places = sorted((e for e in entities.values() if e['type'] in _COMPLEX_TYPES), key=lambda e: _story_pos(e, rank))
    fixed = _fixed_complexes(overrides, entities)
    if len(places) < 2:
        return {}, []
    raw: dict[str, dict] = {}
    duplicates: list[dict] = []
    progress = Progress('complexes', -(-len(places) // COMPLEX_BATCH))
    for w in range(0, len(places), COMPLEX_BATCH):
        rows, known = [_place_row(e) for e in places[w:w + COMPLEX_BATCH]], list(raw.values())
        result = progress.run(lambda: _cached(
            cache / 'complexes' / f'{w // COMPLEX_BATCH:03d}.json',
            _hash(rows, known, fixed, world, _complexes_prompt([], [], {})),
            lambda: _ask(llm, _complexes_prompt(rows, known, fixed, world), BIBLE_COMPLEX_SCHEMA), force),
            lambda r: "❌ failed" if r is None else f"{len(r.get('complexes') or [])} complex(es), "
                                                    f"{len(r.get('duplicates') or [])} duplicate(s)")
        if result is None:
            logger.error(f"  ❌ complexes window {w // COMPLEX_BATCH}: failed — its places share no design")
            continue
        for c in result.get('complexes') or []:
            if isinstance(c, dict) and (k := ref_key(c.get('name') or '')):
                cur = raw.setdefault(k, {'name': c['name'], 'kind': c.get('kind', ''), 'members': [], 'design': '', 'seen_from': []})
                cur['members'] = list(dict.fromkeys(cur['members'] + [m for m in c.get('members') or []
                                                                      if isinstance(m, str)]))
                cur['design'] = c.get('design') or cur['design']  # the later window saw more of it
                cur['seen_from'] = list(dict.fromkeys(cur['seen_from'] + [m for m in c.get('seen_from') or []
                                                                          if isinstance(m, str)]))
        duplicates += [{'keys': keys, 'reason': d.get('reason', '')} for d in result.get('duplicates') or []
                       if isinstance(d, dict) and len(keys := [k for k in dict.fromkeys(d.get('keys') or [])
                                                               if k in entities]) > 1]
    complexes = check_complexes(list(raw.values()), entities, order, fixed)
    for k, c in complexes.items():
        logger.info(f"  🏛️  {c['name']} ({c['kind']}): {', '.join(c['members'])} · anchor {c['anchor'] or '—'}")
    for d in duplicates:
        logger.warning(f"  ⚠️  one place under two names? {' = '.join(d['keys'])}: {d['reason']}")
    return complexes, duplicates
