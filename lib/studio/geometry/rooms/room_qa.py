"""Truth-aware room-view QA and correction loop.

The room chain has three levels of truth:

* ``View-From-Entrance`` (VFE) is the base truth. It is QA'd against its own
  description and locked once passed; framing mismatches are only reported.
* ``View-To-Entrance`` (VTE) is the second truth. It is rendered from VFE
  alone, then QA'd; targeted image edits correct it. Nothing downstream may
  treat an unverified VTE as truth.
* Every other room view is derived from ``sketch + VFE + VTE`` and QA'd against
  both truth views (the sketch is geometry-only advice).

QA actions are banded by the minimum of the style, architecture and geometry
scores. See :func:`lib.studio.qa.critic.decide_room_view_action`.

Candidates are rendered/edited into a staging directory and only replace the
live PNG when they are valid and score better. An API error blocks the view and
leaves the live PNG untouched.
"""
from __future__ import annotations
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

from lib.core.utils import ROOM_QA_SUMMARY, atomic_write, rooftop, safe_name
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist.room_anchors import run_room_anchors
from lib.studio.artist.room_views import remake_room_refs
from lib.studio.geometry.blocking.view_choice import ACROSS_VIEWS, axial
from lib.studio.geometry.rooms.room_sketch import render_sketches
from lib.studio.geometry.rooms.shape_classifier import ensure_project_shapes
from lib.studio.geometry.rooms.view_judging import (
    DERIVED_SUFFIXES, VFE_SUFFIX, VTE_SUFFIX, aspect_report, expected_aspect_for,
)
from lib.studio.geometry.rooms.view_qa_loop import _gate_error, _model_name, _now, run_view_qa_loop
from lib.studio.geometry.views.view_catalog import ZOOM_VIEWS
from lib.studio.geometry.views.view_refs import (
    OUTDOOR_TRUTH, _png_sha256, base_name_of, style_anchor_png, used_views, view_suffix_of,
)
from lib.studio.qa import room_critic
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)

OUTDOOR_DERIVED = tuple(room_critic._OUTDOOR_TRUTH_SOURCES)
VIEW_SCOPES = ('all', 'truth', 'used')  # derived views to render; truth views always render
QA_SUMMARY_NAME = ROOM_QA_SUMMARY


# ---------------------------------------------------------------------------
# Invalidation
# ---------------------------------------------------------------------------
def invalidate_dependents(project, base: str, changed_suffix: str) -> list[str]:
    """Mark views that depend on a changed truth view for re-render.

    VFE → VTE and every derived view. VTE → every derived view. Outdoor View-Primary → its three station views.
    """
    if changed_suffix == VFE_SUFFIX:
        affected = [VTE_SUFFIX] + list(DERIVED_SUFFIXES)
    elif changed_suffix == VTE_SUFFIX:
        affected = list(DERIVED_SUFFIXES)
    elif changed_suffix == OUTDOOR_TRUTH:
        affected = list(OUTDOOR_DERIVED)
    elif changed_suffix in ZOOM_VIEWS.values():
        affected = [z for z, p in ZOOM_VIEWS.items() if p == changed_suffix]
    else:
        return []

    invalidated: list[str] = []
    for suffix in affected:
        path = project.ref_dir / f"{safe_name(base + '-' + suffix)}.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except Exception as e:
            logger.warning(f"⚠️  Unreadable {path.name}: {e}")
            continue
        data['needs_regenerate'] = True
        data['qa'] = {'status': 'pending'}
        data['qa_corrections'] = []
        atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))
        invalidated.append(f"{base}-{suffix}")
    if invalidated:
        logger.info(f"  ♻️  Invalidated {len(invalidated)} dependent view(s) of {changed_suffix}")
    return invalidated


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def _without_anchors(project, bases: Iterable[str], truth: str) -> list[str]:
    """Bases whose truth view still has no anchor_points: the screenplay cannot place actors there."""
    def has(base):
        path = project.ref_dir / f"{safe_name(base + '-' + truth)}.json"
        return path.exists() and json.loads(path.read_text(encoding='utf-8')).get('anchor_points')
    return [base for base in bases if not has(base)]


def _grounded(info: dict) -> bool:
    """A place people stand on (casting's `ground`, true unless set false): open space or open water has nothing to
    anchor, so no anchors, sketches or blocking; its views are a backdrop."""
    return info.get('ground') is not False


def places_without_anchors(project) -> list[str]:
    """Truth views (room VFE, grounded outdoor View-Primary) with no anchor_points: actors there cannot be placed."""
    return [f'{base}-{truth}' for kind, truth in (('Room', VFE_SUFFIX), ('Outdoor', OUTDOOR_TRUTH))
            for base in _without_anchors(project, [b for b, info in _room_targets(project, kind=kind, truth=truth)
                                                   if _grounded(info)], truth)]


def _matches_room(base: str, full_name: str, rooms: Iterable[str] | None) -> bool:
    if not rooms:
        return True
    wanted = {r.strip().lower() for r in rooms if r.strip()}
    return base.lower() in wanted or full_name.lower() in wanted


def _room_targets(project, rooms: Iterable[str] | None = None,
                  kind: str = 'Room', truth: str = VFE_SUFFIX) -> list[tuple[str, dict]]:
    targets: list[tuple[str, dict]] = []
    for name, info in project.character_info.items():
        if info.get('type') != kind or not name.endswith(f'-{truth}'):
            continue
        base = base_name_of(name, truth)
        if _matches_room(base, name, rooms):
            targets.append((base, info))
    return sorted(targets, key=lambda item: item[0])


def _render_truth_view(project, llm, view_name: str, config: dict) -> bool:

    json_path = project.ref_dir / f"{safe_name(view_name)}.json"
    png_path = project.ref_dir / f"{safe_name(view_name)}.png"
    if not json_path.exists():
        return False
    view_data = json.loads(json_path.read_text(encoding='utf-8'))
    before = png_path.exists()
    try:
        _render_single_ref(view_data, config, project, llm, force=True)
    except Exception as exc:
        logger.warning(f"  ⚠️  Failed to render {view_name}: {exc}")
        return False
    if not png_path.exists():
        return False
    view_data.pop('needs_regenerate', None)
    atomic_write(json_path, json.dumps(view_data, indent=2, ensure_ascii=False))
    project.character_images[view_name] = str(png_path)
    suffix = view_suffix_of(view_name)
    if before and suffix in (VFE_SUFFIX, VTE_SUFFIX, OUTDOOR_TRUTH):
        invalidate_dependents(project, base_name_of(view_name, suffix), suffix)
    return True


def _vfe_changed(project, base: str, vfe_json: Path, suffix: str = VFE_SUFFIX) -> None:
    """A new truth image: its anchors describe the old one, and every view built from it is stale."""
    data = json.loads(vfe_json.read_text(encoding='utf-8'))
    # a plan is the image's source, not read from it; so are an anchored rooftop's anchors, its aerial drawn from their
    # sketch (Sniper-Rooftop: each new aerial re-read them, the screenplay's ids went and every actor was unplaced)
    if not (data.get('floor_plan') or suffix == OUTDOOR_TRUTH and rooftop(base)):
        data.pop('anchor_points', None)
    atomic_write(vfe_json, json.dumps(data, indent=2, ensure_ascii=False))
    project.character_info[data['name']] = data
    invalidate_dependents(project, base, suffix)


def _view_is_stale(view_data: dict, png_path: Path, force: bool) -> bool:
    return force or not png_path.exists() or bool(view_data.get('needs_regenerate'))


def _parallel(fn, items: list, workers: int, what) -> list:
    """fn(item) for every item, ``workers`` at a time, results in item order; an item that raises is logged and
    gives None, so one room's crash leaves the others' renders and QA saved."""
    def safe(item):
        try:
            return fn(item)
        except Exception:
            logger.exception(f"  ❌ {what(item)}: crashed")
            return None
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as ex:
        return list(ex.map(safe, items))


def _styled_waves(project, targets: list[tuple[str, dict]], truth: str) -> tuple[list, list[list]]:
    """(targets, [wave 1, wave 2]) of truth-view targets: complex anchors and places in no complex first, then the
    members whose anchor is in the run, so they render and are judged with its passed image. A member whose anchor
    is outside the run and has no passed image pulls the anchor into the run, in wave 1."""
    names = {f'{base}-{truth}' for base, _ in targets}
    for base, info in list(targets):
        anchor = info.get('style_anchor') or ''
        if (anchor not in names and (a := project.character_info.get(anchor)) and anchor.endswith(f'-{truth}')
                and not style_anchor_png(project, info)):
            targets.append((base_name_of(anchor, truth), a))
            names.add(anchor)
            logger.info(f"  🏛️  {anchor}: style anchor of {base}, no passed image — joins the run")
    second = [t for t in targets if t[1].get('style_anchor') in names - {f'{t[0]}-{truth}'}]
    return targets, [[t for t in targets if t not in second], second]


def _truth_waves(project, targets: list[tuple[str, dict]], truth: str, step) -> tuple[list, list]:
    """step(target) for every truth view, AI_IMAGE_CONCURRENCY at a time, in the waves of `_styled_waves`.
    → (targets, entries in target order; None for a crash)."""
    targets, waves = _styled_waves(project, targets, truth)
    entries: dict[str, Any] = {}
    for wave in filter(None, waves):
        entries |= dict(zip((base for base, _ in wave),
                            _parallel(step, wave, project.image_workers, lambda t: f'{t[0]}-{truth}')))
    return targets, [entries[base] for base, _ in targets]


def style_drift(project, bases: Iterable[str], truth: str) -> list[str]:
    """Places whose passed truth view was judged against another style-anchor image than the anchor's current one,
    or none: an anchor re-rendered later does not restyle its members by itself (one new anchor would re-render a
    whole ship); FORCE=1 ROOMS=<members> does."""
    drift = []
    for base in bases:
        path = project.ref_dir / f"{safe_name(f'{base}-{truth}')}.json"
        try:
            info = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        qa = info.get('qa') or {}
        if qa.get('status') == 'passed' and (anchor := style_anchor_png(project, info)) \
                and qa.get('style_anchor_sha256') != _png_sha256(anchor):
            drift.append(base)
    if drift:
        logger.warning(f"  ⚠️  styled against another (or no) image of their complex's anchor: {', '.join(drift)} — "
                       f"restyle with `make room-views ROOMS={','.join(drift)} FORCE=1`")
    return drift


def _truth_step(project, llm, config: dict, base: str, info: dict, suffix: str, *, force: bool, qa: dict,
                label: str, aspect: bool = False, changed: bool = True,
                strict_truth: bool = False) -> dict:
    """One place's truth view: render when stale, then the QA loop.
    → {'views': {suffix: result}, 'gate': 'render' | 'qa' | None, ...}; 'render' = no image, 'qa' = not passed."""
    name = f'{base}-{suffix}'
    png = project.ref_dir / f"{safe_name(name)}.png"
    json_path = project.ref_dir / f"{safe_name(name)}.json"
    entry: dict[str, Any] = {'views': {}, 'gate': None}
    if _view_is_stale(info, png, force):
        logger.info(f"  🎬 {label}: rendering {name}")
        if not _render_truth_view(project, llm, name, config):
            return {**entry, 'gate': 'render'}
        if changed:
            _vfe_changed(project, base, json_path, suffix)
            info = json.loads(json_path.read_text(encoding='utf-8'))
    else:
        project.character_images[name] = str(png)
    if aspect and (report := aspect_report(png, expected_aspect_for(project, config, name, suffix, info))):
        entry['vfe_aspect'] = report
        logger.warning(f"  ⚠️  VFE framing: {report['message']} (reported, not re-rendered)")
    before = png.read_bytes()
    result = run_view_qa_loop(project, llm, name, config=config, **qa)
    entry['views'][suffix] = result
    if changed and png.read_bytes() != before:
        _vfe_changed(project, base, json_path, suffix)
    overall = (result.get('scores') or {}).get('overall') or 0
    usable = (result['status'] == 'passed'
              or (not strict_truth and result['status'] == 'accepted'
                  and overall >= room_critic.ROOM_QA_FULL_REGEN_BELOW))
    if result['status'] == 'accepted' and usable:
        entry['unverified_truth'] = suffix
        logger.warning(f"  ⚠️  {name}: accepted at {overall}/10 — proceeding without blocking downstream chain")
    entry['gate'] = None if usable else 'qa'
    return entry


def run_room_views(
    project,
    llm,
    config: dict,
    *,
    rooms: Iterable[str] | None = None,
    use_sketches: bool = True,
    pass_threshold: int = room_critic.ROOM_QA_PASS_THRESHOLD,
    max_attempts: int = 3,
    edit_attempts: int = 1,
    allow_unverified_vte: bool = False,
    allow_unverified_vfe: bool = False,
    strict_truth: bool = False,
    force: bool = False,
    model: str = '',
    anchor_llm=None,
    views: str = 'all',
) -> dict:
    """Run the full VFE → VTE → anchors/sketch → derived chain.

    VTE is gated on a passed VFE and derived views on a passed VTE. The
    ``allow_unverified_*`` flags render past a failed gate (the summary records
    the views as unverified). ``views``: VIEW_SCOPES.
    """

    wanted = None if views == 'all' else set() if views == 'truth' else used_views(project)
    # 1. Make sure every room has its per-view JSONs.
    remake_room_refs(llm, project)
    load_character_refs(project)

    targets, _ = _styled_waves(project, _room_targets(project, rooms), VFE_SUFFIX)  # anchors pulled in get plan sketches
    if not targets:
        logger.info("  No room View-From-Entrance refs found.")

    summary: dict[str, Any] = {
        'generated_at': _now(),
        'threshold': pass_threshold,
        'model': _model_name(llm, project, model),
        'rooms': {},
        'failed_vfe': [],
        'passed_vte': [],
        'failed_vte': [],
    }
    passed_bases: list[str] = []
    failed_bases: list[str] = []
    qa = dict(threshold=pass_threshold, max_attempts=max_attempts, edit_attempts=edit_attempts, model=model)
    workers = project.image_workers  # places in parallel; each place's chain stays in order

    planned = {base for base, info in targets if info.get('floor_plan')}
    if planned and use_sketches:
        try:
            ensure_project_shapes(project, anchor_llm or llm, room_filter=planned)
            render_sketches(project, config, room_filter=planned)
        except Exception as exc:
            logger.warning(f"  ⚠️  Plan sketch rendering failed ({exc}); VFE renders from text and anchors")
        targets = [(base, project.character_info.get(f'{base}-{VFE_SUFFIX}', info)) for base, info in targets]

    # 2. Base truth: render VFE when missing/stale, then QA; complex anchors first, their members after.
    targets, entries = _truth_waves(project, targets, VFE_SUFFIX, lambda t: _truth_step(
        project, llm, config, *t, VFE_SUFFIX, force=force, qa=qa, label='Base truth', aspect=True,
        strict_truth=strict_truth))
    summary['style_drift'] = style_drift(project, [base for base, _ in targets], VFE_SUFFIX)
    for (base, _info), entry in zip(targets, entries):
        entry = entry or {'views': {}, 'gate': 'render', 'error': 'crashed'}
        gate = entry.pop('gate')
        summary['rooms'][base] = entry
        if gate == 'render':
            entry.setdefault('error', 'VFE render failed')
            failed_bases.append(base)
        elif gate == 'qa':
            if allow_unverified_vfe:
                logger.warning(f"  ⚠️  {base}-{VFE_SUFFIX} unverified; continuing (--allow-unverified-vfe)")
            else:
                entry['error'] = _gate_error('VFE', entry['views'][VFE_SUFFIX])
                summary['failed_vfe'].append(base)

    # 3. Second truth: VTE from a verified VFE alone, then QA/edit loop.
    second = []
    for base, _info in targets:
        if base in failed_bases or base in summary['failed_vfe']:
            continue
        vte_json = project.ref_dir / f"{safe_name(f'{base}-{VTE_SUFFIX}')}.json"
        if not vte_json.exists():
            logger.warning(f"  ⚠️  Missing VTE JSON for {base}")
            failed_bases.append(base)
            summary['rooms'][base]['error'] = 'VTE JSON missing'
            continue
        second.append((base, json.loads(vte_json.read_text(encoding='utf-8'))))
    entries = _parallel(lambda t: _truth_step(project, llm, config, *t, VTE_SUFFIX, force=force, qa=qa,
                                              label='Second truth', changed=False, strict_truth=strict_truth),
                        second, workers, lambda t: f'{t[0]}-{VTE_SUFFIX}')
    for (base, _), entry in zip(second, entries):
        entry = entry or {'views': {}, 'gate': 'render', 'error': 'crashed'}
        summary['rooms'][base]['views'].update(entry['views'])
        if entry['gate'] == 'render':
            failed_bases.append(base)
            summary['rooms'][base]['error'] = 'VTE ' + entry.get('error', 'render failed')
        elif entry['gate'] == 'qa':
            failed_bases.append(base)
            summary['failed_vte'].append(base)
        else:
            passed_bases.append(base)
            summary['passed_vte'].append(base)

    # 4. Anchors and sketches only for rooms with verified VTE truth, or a rendered VTE that failed QA when allowed;
    # a room whose VFE or VTE failed to render has no truth to derive from.
    anchor_bases = list(passed_bases)
    if summary['failed_vte'] and allow_unverified_vte:
        anchor_bases.extend(summary['failed_vte'])
        logger.warning(
            "  ⚠️  Rendering derived views for unverified VTE rooms: "
            + ', '.join(summary['failed_vte'])
        )

    if anchor_bases:
        try:
            run_room_anchors(project, anchor_llm or llm, room_filter=set(anchor_bases))
        except Exception as exc:
            logger.warning(f"  ⚠️  Anchor generation failed: {exc}")
        for base in _without_anchors(project, anchor_bases, VFE_SUFFIX):
            summary['rooms'][base]['error'] = 'anchors missing'

        if use_sketches:
            try:
                ensure_project_shapes(project, anchor_llm or llm, room_filter=set(anchor_bases))
                render_sketches(project, config,
                                room_filter=set(anchor_bases))
            except Exception as exc:
                logger.warning(f"  ⚠️  Sketch rendering failed ({exc}); "
                               "derived views will use VFE + VTE only")

    # 5. Derived views from sketch + VFE + VTE, then QA/edit loop: every view of every room in one pool.
    for base, views in _derived_views(project, llm, config, anchor_bases, DERIVED_SUFFIXES, force=force,
                                      qa=qa, wanted=wanted).items():
        summary['rooms'][base]['views'].update(views)

    summary['outdoor'] = run_outdoor_views(
        project, llm, config, locations=rooms, use_sketches=use_sketches, pass_threshold=pass_threshold,
        max_attempts=max_attempts, edit_attempts=edit_attempts, allow_unverified=allow_unverified_vfe,
        strict_truth=strict_truth, force=force, model=model,
        anchor_llm=anchor_llm, wanted=wanted)

    summary_path = project.ref_dir / QA_SUMMARY_NAME
    atomic_write(summary_path, json.dumps(summary, indent=2, ensure_ascii=False))
    logger.info(f"  📄 Room-view QA summary: {summary_path}")
    return summary


def _derived_view(project, llm, config: dict, base: str, suffix: str, *, force: bool, qa: dict) -> dict:
    """Render one stale view built from verified truth, then QA it."""

    view_name = f'{base}-{suffix}'
    json_path = project.ref_dir / f"{safe_name(view_name)}.json"
    png_path = project.ref_dir / f"{safe_name(view_name)}.png"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    if _view_is_stale(data, png_path, force):
        had_png = png_path.exists()
        logger.info(f"  🎬 Derived view: rendering {view_name}")
        try:
            rendered = _render_single_ref(data, config, project, llm, force=True)
        except Exception as exc:
            logger.warning(f"  ⚠️  Render failed for {view_name}: {exc}")
            rendered = None
        if not rendered:
            return {'view': view_name, 'status': 'render_failed', 'action': 'blocked', 'attempts': 0}
        data.pop('needs_regenerate', None)
        atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
        if had_png and suffix in ZOOM_VIEWS.values():
            invalidate_dependents(project, base, suffix)
    project.character_images[view_name] = str(png_path)
    return run_view_qa_loop(project, llm, view_name, config=config, **qa)


def _derived_views(project, llm, config: dict, bases, suffixes, *, force: bool, qa: dict,
                   wanted: set[str] | None = None) -> dict[str, dict]:
    """Every stale derived view of every base (only ``wanted`` safe names, if given), AI_IMAGE_CONCURRENCY at a time:
    they depend on the truth views alone, not on each other. → {base: {suffix: result}}."""

    jobs = []
    for base in bases:
        side = ACROSS_VIEWS if axial(base, project.character_info.get) else ()  # no panel camera stands there
        jobs += [(base, suffix) for suffix in suffixes
                 if (project.ref_dir / f"{safe_name(f'{base}-{suffix}')}.json").exists() and suffix not in side
                 and (wanted is None or safe_name(f'{base}-{suffix}') in wanted)]
    if raw := [f'{b}-{s}' for b, s in jobs if (info := project.character_info.get(f'{b}-{s}') or {})
               .get('type') == 'Room' and not info.get('details_applied')]:
        logger.warning(f"  ⚠️  {len(raw)} view(s) render from casting's text, not detailed: {', '.join(raw)}. "
                       "Run detail-rooms with the same VIEWS first.")
    results = _parallel(lambda j: _derived_view(project, llm, config, *j, force=force, qa=qa),
                        jobs, project.image_workers, lambda j: f'{j[0]}-{j[1]}')
    out: dict[str, dict] = {base: {} for base in bases}
    for (base, suffix), result in zip(jobs, results):
        out[base][suffix] = result or {'view': f'{base}-{suffix}', 'status': 'crashed', 'action': 'blocked',
                                       'attempts': 0}
    return out


def run_outdoor_views(
    project,
    llm,
    config: dict,
    *,
    locations: Iterable[str] | None = None,
    use_sketches: bool = True,
    pass_threshold: int = room_critic.ROOM_QA_PASS_THRESHOLD,
    max_attempts: int = 3,
    edit_attempts: int = 1,
    allow_unverified: bool = False,
    strict_truth: bool = False,
    force: bool = False,
    model: str = '',
    anchor_llm=None,
    wanted: set[str] | None = None,
) -> dict:
    """Outdoor chain: View-Primary (description QA) → anchors + station sketches → the three station views; a
    rooftop's View-Primary is an aerial rendered from its sketch when it has anchors, and its eight edge views follow.

    A Primary that fails QA blocks its other views unless ``allow_unverified``. Returns
    ``{'locations': {base: {'views': {...}, 'error'?}}, 'failed': [base, ...]}``.
    """

    out: dict[str, Any] = {'locations': {}, 'failed': []}
    verified: list[str] = []
    qa = dict(threshold=pass_threshold, max_attempts=max_attempts, edit_attempts=edit_attempts, model=model)
    candidates = _room_targets(project, locations, kind='Outdoor', truth=OUTDOOR_TRUTH)
    if use_sketches and (planned := {b for b, info in candidates
                                     if info.get('anchor_points') and (rooftop(b) or info.get('floor_plan'))}):
        try:  # an anchored rooftop's aerial or a planned street's View-Primary renders from its sketch, as a VFE does
            ensure_project_shapes(project, anchor_llm or llm, room_filter=planned)
            render_sketches(project, config, room_filter=planned)
        except Exception as exc:
            logger.warning(f"  ⚠️  Outdoor plan sketch rendering failed ({exc}); View-Primary renders from its description")
        candidates = [(b, project.character_info.get(f'{b}-{OUTDOOR_TRUTH}', info)) for b, info in candidates]
    targets, entries = _truth_waves(project, candidates,
                                    OUTDOOR_TRUTH, lambda t: _truth_step(
                                        project, llm, config, *t, OUTDOOR_TRUTH, force=force, qa=qa,
                                        label='Outdoor truth', strict_truth=strict_truth))
    out['style_drift'] = style_drift(project, [base for base, _ in targets], OUTDOOR_TRUTH)
    for (base, _info), entry in zip(targets, entries):
        entry = entry or {'views': {}, 'gate': 'render', 'error': 'crashed'}
        gate = entry.pop('gate')
        out['locations'][base] = entry
        if gate == 'render':
            entry.setdefault('error', 'View-Primary render failed')
            out['failed'].append(base)
        elif gate == 'qa' and not allow_unverified:
            entry['error'] = _gate_error('View-Primary', entry['views'][OUTDOOR_TRUTH])
            out['failed'].append(base)
        else:
            verified.append(base)

    if not verified:
        return out
    infos = dict(targets)
    if backdrops := [b for b in verified if not _grounded(infos[b])]:
        logger.info(f"  🌌 No ground, so no anchors or sketches; station views from View-Primary alone: "
                    f"{', '.join(backdrops)}")
    grounded = [b for b in verified if b not in backdrops]
    try:
        if grounded:
            run_room_anchors(project, anchor_llm or llm, room_filter=set(grounded))
    except Exception as exc:
        logger.warning(f"  ⚠️  Outdoor anchor generation failed: {exc}")
    for base in _without_anchors(project, grounded, OUTDOOR_TRUTH):
        out['locations'][base]['error'] = 'anchors missing'
        out['failed'].append(base)
    if use_sketches and grounded:
        try:
            ensure_project_shapes(project, anchor_llm or llm, room_filter=set(grounded))
            render_sketches(project, config, room_filter=set(grounded))
        except Exception as exc:
            logger.warning(f"  ⚠️  Outdoor sketch rendering failed ({exc}); station views render from View-Primary only")
    base_derived = tuple(s for s in OUTDOOR_DERIVED if s not in ZOOM_VIEWS)
    zoom_derived = tuple(s for s in OUTDOOR_DERIVED if s in ZOOM_VIEWS)
    for base, views in _derived_views(project, llm, config, verified, base_derived, force=force, qa=qa,
                                      wanted=wanted).items():
        out['locations'][base]['views'].update(views)
    # Render optional zoom-2x views after their parent views so the parent PNG exists to crop from.
    for base, views in _derived_views(project, llm, config, verified, zoom_derived, force=force, qa=qa,
                                      wanted=wanted).items():
        out['locations'][base]['views'].update(views)
    return out
