"""Gangs: a group that acts together is cast as people told apart (prompts.GANG)."""
import logging
from pathlib import Path

from lib.core.prompts import GANG, GANG_LEADS, GANG_MAX
from lib.core.schemas import BIBLE_GANG_SCHEMA
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import _ask, _cached, _hash
from lib.studio.bible.enrichment import _WORLD_DESCRIBE
from lib.studio.bible.extraction import _world_block
from lib.studio.bible.ref_names import latin_name, ref_key

logger = logging.getLogger(__name__)

_ROW_FACTS, _ROW_CHARS = 6, 300


def _row(e: dict) -> str:
    facts = '; '.join(r['fact'] for r in e['refs'][:_ROW_FACTS])[:_ROW_CHARS]
    return (f"  {e['key']} | {e['ref_name']} | {', '.join(e['aliases'][:4])} | {e['role']} | {', '.join(e['chapters'][:4])} | "
            f"{(e.get('visual_desc') or '')[:_ROW_CHARS]} | {facts}")


def _gangs_prompt(rows: list[str], known: list[str], world: str) -> str:
    return f"""You are a casting director reading a novel's continuity bible before anyone is cast. Each row of PEOPLE: key | ref_name | aliases | role | chapters | look | facts.

{GANG}

List each group of the rows that acts in the story as one side: it hunts, fights, guards, robs or works together. No gang: people who only watch, pass by or serve in one shot (an audience, doctors, passers-by); nor a team, troupe or crew the hero is in for one scene (a matador and the men of his bullfight).
keys: the rows that are this group as a whole or an unnamed part of it (The-Gang, Two-Gang-Men), its main row first. Never a row of one person.
size: how many the story says it has; unsaid, as many as its scenes need at once.
members: its people, the leader first, up to {GANG_MAX}, or {GANG_LEADS} of a bigger group.
- One who has a row (its spokesman, a lone gunman of it): key is that row's, nickname ''; look only what the row leaves open, else ''.
- Anyone else: key '', nickname one word (Lefty, Mugsy, Boz), never a name the story gives someone, nor a word a description or a camera note uses (Scar, Red, Slim, Dutch): it is the only name they are found by.
- role: what they do in the group. look: age, build, hair, clothes and one mark, of the story's world and within its facts about the group; no two members alike.
{_world_block(world, _WORLD_DESCRIBE)}
KNOWN GANGS (from the last build: keep each nickname and look):
{chr(10).join(known) or '  (none)'}

PEOPLE:
{chr(10).join(rows)}"""


def cast_gangs(raw: list[dict], entities: dict[str, dict], order: list[str]) -> None:
    """The model's gangs held to the bible, in place: the rows that are one group become one entity with its `members`
    (keys, leader first), each member an entity with its `gang`, the ones without a row added under their nickname
    alone: code finds people in a text by any word of their name. A member with a row keeps the chapters they are in, an
    added one is where the group is. Up to GANG_MAX people are all of the group; of a
    bigger one (`crowd`) those with a row and GANG_LEADS in all, the group's card the rest."""
    free = {k for k, e in entities.items() if e['type'] == 'Character'}
    for g in raw:
        people = [m for m in g.get('members') or [] if isinstance(m, dict)]
        own = {m.get('key') for m in people} & free
        keys = [k for k in dict.fromkeys(g.get('keys') or []) if k in free and k not in own]
        if not keys:
            continue
        crowd = isinstance(size := g.get('size'), int) and size > GANG_MAX
        room, cast = (GANG_LEADS if crowd else GANG_MAX) - len(own), {}
        for m in people:
            name = latin_name(str(m.get('nickname') or ''))
            if m.get('key') in own:
                cast.setdefault(m['key'], (name, m))
            elif (key := ref_key(name)) and key not in entities and key not in cast and room > 0:
                cast[key], room = (name, m), room - 1
        group = entities[keys[0]]
        if len(cast) < 2:
            logger.info(f"  ⏭️  {group['ref_name']}: {len(cast)} member(s) told apart — stays a group")
            continue
        for k in keys[1:]:  # the same group under another name
            e = entities.pop(k)
            logger.info(f"  👥 {e['ref_name']} is {group['ref_name']}: merged")
            group |= {f: list(dict.fromkeys(group[f] + e[f])) for f in ('aliases', 'chapters', 'periods')}
            group['refs'] = group['refs'] + e['refs']
        group['chapters'] = [c for c in order if c in group['chapters']]
        for key, (name, m) in cast.items():
            look = str(m.get('look') or '').strip()
            if key not in own:
                entities[key] = {**group, 'key': key, 'ref_name': name, 'aliases': [], 'role': str(m.get('role') or ''),
                                 'origin': 'gang', 'visual_desc': look, 'features': [], 'variants': [], 'conflicts': []}
            elif look and (periods := entities[key]['periods']):
                entities[key]['features'] = [*entities[key]['features'], {
                    'id': 'gang-look', 'description': look, 'applies_from': periods[0], 'until': '', 'source': 'inferred',
                    'reason': f"told apart from the rest of {group['ref_name']}", 'refs': [], 'first_stated': periods[0]}]
            e = entities[key]
            e |= {'gang': group['key'], 'role': f"{e['role'].rstrip('.')}; one of {group['ref_name']}".lstrip('; ')}
        names = ', '.join(entities[k]['ref_name'] for k in cast)
        group |= {'members': list(cast), 'crowd': crowd}
        if crowd:
            group['role'] = f"{group['role'].rstrip('.')}; here the faceless crowd behind {names}".lstrip('; ')
        free -= {*keys, *cast}
        logger.info(f"  👥 {group['ref_name']}{' (+ crowd)' if crowd else ''}: {names}")


def known_gangs(entities: dict[str, dict]) -> list[str]:
    """The last build's nicknames, a prompt line each, as hints that keep them across rebuilds."""
    return [f"  {entities[e['gang']]['ref_name']}: {e['ref_name']} — {e['visual_desc']}" for e in entities.values()
            if e.get('origin') == 'gang' and e.get('gang') in entities]


def _gangs(entities: dict[str, dict], order: list[str], llm: BaseLLM, cache: Path, force: bool, world: str = '',
           known: list[str] = ()) -> None:
    """One cached call over every character, after the names are merged: chunks would each invent other nicknames."""
    rows = [_row(e) for e in entities.values() if e['type'] == 'Character']
    if not rows:
        return
    rows.sort()  # the order entities finish in changes
    result = _cached(cache / 'gangs.json', _hash(rows, _gangs_prompt([], [], world)),
                     lambda: _ask(llm, _gangs_prompt(rows, list(known), world), BIBLE_GANG_SCHEMA), force)
    if result is None:
        logger.error("  ❌ gangs: failed — groups stay one card each")
        return
    cast_gangs([g for g in result.get('gangs') or [] if isinstance(g, dict)], entities, order)
