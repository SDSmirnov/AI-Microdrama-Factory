"""The previous chapter as the viewer saw it, for a film told in several chapters (config `film`): the `summary` of
the chapter before this one, named by `film.prev_summary_doc`, goes to the episode plan and the script critic, so
neither re-stages a setup the viewer has already seen nor invents one."""
import json
import logging
from pathlib import Path

from lib.core.prompts import film_mode

logger = logging.getLogger(__name__)

# The summary's cliffhanger advice asks for a hook; a film part has none (prompts.FILM_SHAPE)
_HOOKS = ('cliffhanger_chain',)


def previous_chapter(bible: dict | None, chapter: str | None) -> dict | None:
    """The bible chapter before `chapter` in book order; None for the first, or with no bible chapter to go by."""
    ids = [c['id'] for c in (bible or {}).get('chapters') or []]
    if chapter not in ids or not ids.index(chapter):
        return None
    return bible['chapters'][ids.index(chapter) - 1]


def load(config: dict, bible: dict | None, chapter: str | None, sha: str) -> str:
    """The PREVIOUS CHAPTER block, '' for a first chapter or with no `film.prev_summary_doc` in `single` mode.
    Raises ValueError when a chapter of a multi-episode film has no summary of the chapter before it."""
    film, mode = config.get('film') or {}, film_mode(config)
    doc, prev = film.get('prev_summary_doc'), previous_chapter(bible, chapter)
    if chapter and not prev and (bible or {}).get('chapters'):
        return ''                                           # the book's first chapter: nothing came before
    if not doc:
        if mode == 'multi-episode' and prev:
            raise ValueError(f"film.mode multi-episode: chapter {chapter} follows {prev['id']}; run "
                             f"`make summary NOVEL={prev['path']}` and set film.prev_summary_doc")
        return ''
    path = Path(doc)
    if not path.exists():
        raise ValueError(f"film.prev_summary_doc {doc} is missing; run `make summary` on the previous chapter")
    summary = json.loads(path.read_text(encoding='utf-8'))
    got = summary.get('source_sha256')
    if prev and got != prev.get('sha'):
        raise ValueError(f"{doc} summarises {summary.get('source', 'an unknown source')}, not the previous chapter "
                         f"{prev['id']}; run `make summary NOVEL={prev['path']}`")
    if got == sha:
        raise ValueError(f"{doc} summarises this chapter itself, not the one before it")
    if not prev:
        logger.warning(f"  ⚠️  The bible does not place {chapter or 'this source'}: {doc} is taken as its previous "
                       "chapter unchecked")
    skip = _HOOKS if mode == 'multi-episode' else ()
    body = '\n'.join(f"- {k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
                     for k, v in summary.items() if k not in ('source', 'source_sha256', *skip) and v)
    return (f"PREVIOUS CHAPTER ({summary.get('source', 'before this source')}) — what the viewer has already seen. "
            "Continue from it: its people, places, stakes and terms are known, so never re-stage them or restate "
            "them in lines the source text below lacks. The source text is this chapter only.\n" + body)
