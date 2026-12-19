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
scores. See :func:`lib.studio.critic.decide_room_view_action`.

Candidates are rendered/edited into a staging directory and only replace the
live PNG when they are valid and score better. An API error blocks the view and
leaves the live PNG untouched.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from PIL import Image

from lib.core.prompts import NO_LABEL_TEXT
from lib.core.utils import ROOM_QA_SUMMARY, atomic_write, rooftop, safe_name
from lib.llm.base import BaseLLM
from lib.studio import critic

logger = logging.getLogger(__name__)

VFE_SUFFIX = 'View-From-Entrance'
VTE_SUFFIX = 'View-To-Entrance'
DERIVED_SUFFIXES: tuple[str, ...] = tuple(
    suffix for suffix in critic._VIEW_TRUTH_SOURCES if suffix != VTE_SUFFIX
)
OUTDOOR_TRUTH = critic.OUTDOOR_TRUTH
OUTDOOR_DERIVED = tuple(critic._OUTDOOR_TRUTH_SOURCES)
VIEW_SCOPES = ('all', 'truth', 'used')  # derived views to render; truth views always render
QA_DIRNAME = '.room_qa'
QA_SUMMARY_NAME = ROOM_QA_SUMMARY


# ---------------------------------------------------------------------------
# Naming and view metadata
# ---------------------------------------------------------------------------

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
    # Imported lazily: artist imports room_qa only inside functions.
    from lib.studio.artist.view_catalog import _OUTDOOR_VIEWS, _ROOFTOP_VIEWS, _ROOM_VIEWS
    return list(_ROOM_VIEWS) + list(_OUTDOOR_VIEWS) + _ROOFTOP_VIEWS[1:]


def truth_suffixes(view_suffix: str) -> list[str]:
    return list(critic._VIEW_TRUTH_SOURCES.get(view_suffix) or critic._OUTDOOR_TRUTH_SOURCES.get(view_suffix, []))


def truth_ref_paths(ref_dir: Path, view_name: str, view_suffix: str) -> list[tuple[str, Path]]:
    base = base_name_of(view_name, view_suffix)
    paths: list[tuple[str, Path]] = []
    for suffix in truth_suffixes(view_suffix):
        path = ref_dir / f"{safe_name(base + '-' + suffix)}.png"
        if path.exists():
            paths.append((suffix, path))
    return paths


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
    score = (qa.get('scores') or {}).get('overall', critic.ROOM_QA_PASS_THRESHOLD)
    if png.exists() and qa.get('status') in DONE and score >= critic.ROOM_QA_FULL_REGEN_BELOW and qa.get('png_sha256') == _png_sha256(png):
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
    from lib.studio.room_blocking import view_sun_line
    primary = project.character_info.get(f"{base_name_of(view_name, view_suffix)}-{OUTDOOR_TRUTH}") or {}
    light = primary.get('visual_desc') or desc
    medium = primary.get('medium') or 'air'
    return '\n'.join(filter(None, [desc, view_sun_line(anchor_points, view_suffix, light, medium)]))


def _set_correction(view_data: dict, correction: str) -> None:
    """Keep only the latest fix: accumulated corrections go stale and contradict each other."""
    correction = (correction or '').strip()
    if correction:
        view_data['qa_corrections'] = [correction]


def _model_name(llm, project, model: str = '') -> str:
    """The judge that actually answered: the backend's model, else the backend itself ('ManualLLM' = scored
    by hand), never the configured judge it replaced. Test doubles fall back to the configured one."""
    backend = getattr(llm, 'text_model', None)
    if isinstance(backend, str) and backend:
        return backend
    if isinstance(llm, BaseLLM):
        return type(llm).__name__
    return model or getattr(project, 'qa_model', '') or getattr(project, 'text_model', '')


# ---------------------------------------------------------------------------
# Geometry / aspect helpers
# ---------------------------------------------------------------------------

def expected_aspect_for(
    project,
    config: dict,
    view_name: str,
    view_suffix: str,
    view_data: dict,
) -> str | None:
    from lib.studio.artist import (
        _load_entrance_anchor_points,
        _parse_room_dims,
        _view_aspect_ratio,
    )
    from lib.studio.room_geometry import resolve_room_height_m

    anchor_points = view_data.get('anchor_points') or _load_entrance_anchor_points(
        view_name, view_suffix, project
    )
    room_m = anchor_points.get('room_m') if isinstance(anchor_points, dict) else None
    if isinstance(room_m, (list, tuple)) and len(room_m) >= 2:
        dims = (float(room_m[0]), float(room_m[1]))
    else:
        dims = _parse_room_dims(view_data.get('visual_desc', ''))
    if not dims:
        return None
    room_h, _ = resolve_room_height_m(
        anchor_points if isinstance(anchor_points, dict) else {},
        view_data.get('visual_desc', ''),
    )
    return _view_aspect_ratio(view_suffix, dims, config, room_h)


def aspect_report(image_path: Path, expected_aspect: str | None) -> dict | None:
    """Return a mismatch report without changing anything on disk."""
    if not expected_aspect:
        return None
    try:
        exp_w, exp_h = (int(part) for part in expected_aspect.split(':'))
    except (ValueError, ZeroDivisionError):
        return None
    with Image.open(image_path) as img:
        actual = img.width / img.height
        size = (img.width, img.height)
    expected = exp_w / exp_h
    if abs(actual / expected - 1.0) <= 0.12:
        return None
    return {
        'expected': expected_aspect,
        'expected_ratio': round(expected, 3),
        'actual_size': list(size),
        'actual_ratio': round(actual, 3),
        'message': (
            f"{image_path.name} is {size[0]}x{size[1]} ({actual:.2f}:1); "
            f"physical room proportions require {expected_aspect} ({expected:.2f}:1)."
        ),
    }


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

# A view down a long space shows its wall fixtures past mid-depth small and foreshortened; the judge failed corridors
# attempt after attempt on where along a wall a far locker, intercom or handrail sat (Lincor home and battleship
# corridors: every issue an order along the wall), and each re-render moved other fixtures instead.
LONG_SPACE_RULE = ("\n\nLONG SPACE: this view looks down a space at least twice as deep as it is wide. Past the middle of "
                   "its depth, judge each wall fixture by its wall side, its order along that wall and that it is there "
                   "at all; a shift along the wall that keeps that order, or a size changed by foreshortening, is at "
                   "most a minor issue, never a geometry or architecture failure.")


def _long_space_rule(project, view_name: str, suffix: str) -> str:
    """LONG_SPACE_RULE for a view along an `axial` room (its side-wall views are never rendered), else ''."""
    from lib.studio.room_blocking import ACROSS_VIEWS, axial
    if suffix in ACROSS_VIEWS or suffix not in (VFE_SUFFIX, VTE_SUFFIX, *DERIVED_SUFFIXES):
        return ''
    base = view_name[:-len(suffix)].rstrip('-')
    return LONG_SPACE_RULE if axial(base, lambda name: _ref_json(project, name)) else ''


def _ref_json(project, name: str) -> dict:
    """A ref's JSON from disk ({} when missing or unreadable): another process step may have just written it."""
    try:
        return json.loads((project.ref_dir / f"{safe_name(name)}.json").read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _has_floor_plan(project, view_name: str, view_suffix: str) -> bool:
    base = base_name_of(view_name, view_suffix)
    vfe = _ref_json(project, f"{base}-{VFE_SUFFIX}")
    return bool(vfe.get('floor_plan'))


def evaluate_view(
    project,
    llm,
    view_name: str,
    view_data: dict,
    view_suffix: str,
    image_path: Path,
    config: dict,
    threshold: int = critic.ROOM_QA_PASS_THRESHOLD,
) -> dict:
    """Run the vision judge on one image, with the view's truth refs attached."""
    from lib.studio.artist import _anchor_visibility_block, _load_entrance_anchor_points
    from lib.studio.room_geometry import resolve_room_height_m

    desc = with_design(view_data, view_data.get('visual_desc', '')) + _long_space_rule(project, view_name, view_suffix)
    if view_suffix in (VFE_SUFFIX, OUTDOOR_TRUTH):
        style = {'complex_name': view_data.get('complex', '')}
        if anchor := style_anchor_png(project, view_data):
            with Image.open(anchor) as a:
                style['style_img'] = a.copy()
    if view_suffix == VFE_SUFFIX:
        sketch, sketch_img = project.ref_dir / f"{safe_name(view_name)}.sketch.png", None
        if view_data.get('floor_plan') and sketch.exists():
            with Image.open(sketch) as s:
                sketch_img = s.copy()
        with Image.open(image_path) as img:
            return critic.analyze_room_description(
                llm, img.copy(), desc, view_data.get('room_vocabulary'), threshold, sketch_img=sketch_img, **style)
    if view_suffix == OUTDOOR_TRUTH:
        anchors = view_data.get('anchor_points')
        desc = with_sun(project, view_name, desc, anchors, view_suffix)
        frame = '' if rooftop(view_name) or not anchors else _anchor_visibility_block(  # the render's own block
            anchors, view_suffix, camera_inset_m=0.0, room_height_m=resolve_room_height_m(anchors, desc)[0])
        with Image.open(image_path) as img:
            return critic.analyze_outdoor_description(llm, img.copy(), desc, threshold, rooftop=rooftop(view_name),
                                                      frame_block=frame, **style)

    truth_paths = truth_ref_paths(project.ref_dir, view_name, view_suffix)
    if not truth_paths:
        return critic.normalize_room_view_qa({
            'api_error': True,
            'error': f'no truth PNGs for {view_name}',
            'issues': [{
                'category': 'architecture',
                'severity': 'high',
                'object': 'truth views',
                'expected': ', '.join(truth_suffixes(view_suffix)),
                'observed': 'missing PNGs',
            }],
        }, pass_threshold=threshold, api_error=True)

    source_views: list[tuple[str, Image.Image]] = []
    opened: list[Image.Image] = []
    try:
        for suffix, path in truth_paths:
            img = Image.open(path)
            opened.append(img)
            source_views.append((suffix, img.copy()))

        with Image.open(image_path) as img:
            view_img = img.copy()

        sketch_img = None
        if view_suffix != VTE_SUFFIX or _has_floor_plan(project, view_name, view_suffix):
            sketch_path = project.ref_dir / f"{safe_name(view_name)}.sketch.png"
            if sketch_path.exists():
                sketch_img = Image.open(sketch_path)
                opened.append(sketch_img)

        anchor_points = view_data.get('anchor_points') or _load_entrance_anchor_points(
            view_name, view_suffix, project
        )
        result = critic.analyze_room_view(
            llm=llm,
            view_img=view_img,
            source_views=source_views,
            view_suffix=view_suffix,
            visual_desc=with_sun(project, view_name, desc, anchor_points, view_suffix),
            threshold=threshold,
            anchor_points=anchor_points or None,
            expected_aspect=expected_aspect_for(
                project, config, view_name, view_suffix, view_data
            ),
            sketch_img=sketch_img,
        )
        return result
    finally:
        for img in opened:
            img.close()


# ---------------------------------------------------------------------------
# Candidate rendering / editing / commit
# ---------------------------------------------------------------------------

def _qa_dir(project) -> Path:
    path = project.ref_dir / QA_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _candidate_path(project, view_name: str) -> Path:
    return _qa_dir(project) / f"{safe_name(view_name)}.candidate.png"


def _valid_image(path: Path) -> bool:
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            return img.width > 0 and img.height > 0
    except Exception:
        return False


def _commit_candidate(project, candidate: Path, live: Path) -> bool:
    """Atomically replace the live PNG after keeping a backup."""
    if not candidate.exists() or not _valid_image(candidate):
        logger.warning(f"    ⚠️  Invalid QA candidate for {live.name}; keeping live image")
        return False
    backup_dir = _qa_dir(project) / 'previous'
    backup_dir.mkdir(parents=True, exist_ok=True)
    if live.exists():
        shutil.copy2(live, backup_dir / live.name)
    os.replace(candidate, live)
    logger.info(f"    💾 Committed QA candidate → {live.name}")
    return True


def _edit_instruction(result: dict) -> str:
    parts: list[str] = []
    prompt = (result.get('edit_prompt') or '').strip()
    if prompt:
        parts.append(prompt)
    for op in result.get('edit_instructions') or []:
        if not isinstance(op, dict):
            continue
        action = str(op.get('op') or '').strip()
        target = str(op.get('target') or '').strip()
        src = str(op.get('from') or '').strip()
        dst = str(op.get('to') or '').strip()
        details = str(op.get('details') or '').strip()
        text = f"{action} {target}".strip()
        if src:
            text += f" from {src}"
        if dst:
            text += f" to {dst}"
        if details:
            text += f" ({details})"
        if text:
            parts.append(text)
    if not parts:
        parts = list(result.get('issues') or [])
    return '; '.join(parts)


def apply_targeted_edits(
    project,
    llm,
    view_name: str,
    view_suffix: str,
    view_data: dict,
    result: dict,
    candidate: Path,
    config: dict,
) -> bool:
    """Ask the image backend for a targeted edit; write only to the candidate."""
    instruction = _edit_instruction(result)
    if not instruction:
        logger.warning(f"    ⚠️  No edit instruction for {view_name}")
        return False

    refs = [str(path) for _, path in truth_ref_paths(
        project.ref_dir, view_name, view_suffix
    )]
    if view_suffix != VTE_SUFFIX or _has_floor_plan(project, view_name, view_suffix):
        sketch_path = project.ref_dir / f"{safe_name(view_name)}.sketch.png"
        if sketch_path.exists():
            refs.append(str(sketch_path))

    instruction = (
        "Edit the source image. Keep the camera position, framing, perspective, "
        "materials and lighting unchanged except where explicitly instructed. "
        f"{NO_LABEL_TEXT} "
        "Apply ONLY the following corrections: "
        f"{instruction}"
    )
    live = project.ref_dir / f"{safe_name(view_name)}.png"
    try:
        image_bytes = llm.edit_image(
            str(live),
            instruction,
            refs=refs,
            aspect_ratio=expected_aspect_for(
                project, config, view_name, view_suffix, view_data
            ),
            image_size='1K',
        )
    except NotImplementedError:
        logger.warning("    ⚠️  Backend does not support edit_image")
        return False
    except Exception as exc:
        logger.warning(f"    ⚠️  Targeted edit failed for {view_name}: {exc}")
        return False

    if not image_bytes:
        logger.warning(f"    ⚠️  Empty edit response for {view_name}")
        return False
    candidate.write_bytes(image_bytes)
    if not _valid_image(candidate):
        logger.warning(f"    ⚠️  Edit response is not a valid image for {view_name}")
        candidate.unlink(missing_ok=True)
        return False
    return True


def _render_candidate(
    project,
    llm,
    view_data: dict,
    view_name: str,
    config: dict,
    candidate: Path,
) -> bool:
    from lib.studio.artist import _render_single_ref

    try:
        _render_single_ref(
            view_data, config, project, llm, force=True, output_path=candidate
        )
    except Exception as exc:
        logger.warning(f"    ⚠️  Candidate render failed for {view_name}: {exc}")
        return False
    if not candidate.exists() or not _valid_image(candidate):
        logger.warning(f"    ⚠️  Candidate render produced no valid image for {view_name}")
        return False
    return True


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _history_entry(attempt: int, result: dict, action: str) -> dict:
    return {
        'attempt': attempt,
        'action': action,
        'scores': {
            'style': result.get('style_score'),
            'architecture': result.get('architecture_score'),
            'geometry': result.get('geometry_score'),
            'overall': result.get('overall_score'),
        },
        'issues': list(result.get('issues') or [])[:12],
        'severities': [i.get('severity') for i in result.get('issue_details') or []][:12],
        'api_error': bool(result.get('api_error')),
        'at': _now(),
    }


def _png_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


STOP_AFTER_MAX = 'stop_after_max_attempts'
DONE = ('passed', 'accepted')  # QA is over for the PNG it hashed: `accepted` spent every attempt without passing


def _gate_error(label: str, result: dict) -> str:
    """Why a truth view blocks its place: an accepted one spent its attempts without passing, so it is no truth."""
    if result.get('status') == 'accepted':
        return f"{label} accepted without passing QA ({STOP_AFTER_MAX}): not truth"
    return f"{label} QA {result.get('status')}"


def _settled(qa: dict, live: Path, max_attempts: int) -> bool:
    """QA is over for the live PNG: passed or accepted on this very image; or, recorded before `accepted` existed,
    failed after every attempt on a PNG not touched since (no hash then). A rerun of room-views judged it again,
    three attempts at a time, every run."""
    if qa.get('status') in DONE:
        return qa.get('png_sha256') == _png_sha256(live)
    if qa.get('status') != 'failed' or qa.get('attempts', 0) < max_attempts or not qa.get('updated_at'):
        return False
    try:
        judged = datetime.fromisoformat(qa['updated_at']).timestamp()
    except ValueError:
        return False
    return live.stat().st_mtime <= judged + 1


def persist_view_qa(
    project,
    view_name: str,
    view_data: dict,
    *,
    status: str,
    result: dict | None,
    action: str,
    attempts: int,
    history: list[dict],
    threshold: int,
    model: str,
) -> None:
    block: dict[str, Any] = {
        'status': status,
        'model': model,
        'pass_threshold': threshold,
        'action': action,
        'attempts': attempts,
        'updated_at': _now(),
        'history': history[-10:],
    }
    if result:
        block['scores'] = {
            'style': result.get('style_score'),
            'architecture': result.get('architecture_score'),
            'geometry': result.get('geometry_score'),
            'overall': result.get('overall_score'),
        }
        block['issues'] = list(result.get('issues') or [])[:12]
    if result and result.get('api_error'):
        block['error'] = result.get('error', 'QA API error')
    if status in DONE:
        block['png_sha256'] = _png_sha256(project.ref_dir / f"{safe_name(view_name)}.png")
    if status == 'passed':
        if anchor := style_anchor_png(project, view_data):  # the anchor image it was judged against
            block['style_anchor_sha256'] = _png_sha256(anchor)
    view_data['qa'] = block | {'warnings': [STOP_AFTER_MAX] if status == 'accepted' else []}
    json_path = project.ref_dir / f"{safe_name(view_name)}.json"
    atomic_write(json_path, json.dumps(view_data, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# QA loop
# ---------------------------------------------------------------------------

def _has_high_issue(result: dict | None) -> bool:
    return any(i.get('severity') == 'high' for i in (result or {}).get('issue_details') or [])


def _qa_rank(result: dict | None) -> tuple:
    """Rank QA verdicts so passing candidates and severity/axis improvements are never discarded on min() plateaus."""
    if not result or result.get('api_error'):
        return (-1, -1, 0, 0, -1)
    details = result.get('issue_details') or []
    high = sum(1 for i in details if i.get('severity') == 'high')
    med = sum(1 for i in details if i.get('severity') == 'medium')
    total = sum((result.get(k) or 0) for k in ('style_score', 'architecture_score', 'geometry_score'))
    return (1 if result.get('action') == 'accept' else 0, result.get('overall_score') or 0, -high, -med, total)


def _candidate_improves(current: dict, candidate: dict) -> bool:
    return _qa_rank(candidate) > _qa_rank(current)


def run_view_qa_loop(
    project,
    llm,
    view_name: str,
    *,
    config: dict,
    threshold: int = critic.ROOM_QA_PASS_THRESHOLD,
    max_attempts: int = 3,
    edit_attempts: int = 1,
    model: str = '',
) -> dict:
    """QA one rendered view and correct it using the banded action policy.

    Returns ``{view, status, action, scores, attempts, threshold}``.
    ``status`` is one of ``passed``, ``accepted`` (every attempt spent without passing: the best image is kept and
    QA is not run on it again, ``warnings`` = [stop_after_max_attempts]), ``blocked`` or ``missing``. The live image
    is judged once per PNG: an attempt that replaced nothing reuses its verdict, since judging it again only drew
    another score (a corridor view scored 8, then 6, on one unchanged image).
    """
    suffix = view_suffix_of(view_name)
    json_path = project.ref_dir / f"{safe_name(view_name)}.json"
    live = project.ref_dir / f"{safe_name(view_name)}.png"
    if not suffix or not json_path.exists() or not live.exists():
        return {
            'view': view_name,
            'status': 'missing',
            'action': 'blocked',
            'scores': {},
            'attempts': 0,
            'threshold': threshold,
        }

    view_data = json.loads(json_path.read_text(encoding='utf-8'))
    qa = view_data.get('qa') or {}
    if _settled(qa, live, max_attempts):
        status = 'passed' if qa['status'] == 'passed' else 'accepted'
        if status == 'accepted' and qa['status'] != 'accepted':  # a record from before `accepted`: settle it
            view_data['qa'] = qa | {'status': status, 'warnings': [STOP_AFTER_MAX], 'png_sha256': _png_sha256(live)}
            atomic_write(json_path, json.dumps(view_data, indent=2, ensure_ascii=False))
        logger.info(f"    ✅ {view_name}: {status} earlier"
                    f"{' after ' + str(qa.get('attempts')) + ' attempts' if status == 'accepted' else ''}"
                    f", image unchanged — QA skipped (FORCE=1 re-renders it)")
        return {'view': view_name, 'status': status, 'action': 'accept', 'scores': qa.get('scores', {}),
                'attempts': 0, 'threshold': threshold, 'warnings': [STOP_AFTER_MAX] if status == 'accepted' else []}
    model = _model_name(llm, project, model)
    history: list[dict] = []
    attempts = 0
    status = 'failed'
    last_result: dict | None = None
    last_action = 'regenerate'
    edits_failed = False

    live_verdict: dict | None = None  # the live PNG's last verdict, while no candidate replaced it
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        result = live_verdict or evaluate_view(
            project, llm, view_name, view_data, suffix, live, config, threshold
        )
        live_verdict = result
        last_result = result
        last_action = result['action']
        if last_action == 'targeted_edit' and edits_failed:
            # Edits already failed on this view: escalate to a re-render.
            last_action = 'regenerate_with_instructions'
        history.append(_history_entry(attempt, result, last_action))

        logger.info(
            f"    QA attempt {attempt}: overall={result['overall_score']}/10 "
            f"(style={result['style_score']}, architecture={result['architecture_score']}, "
            f"geometry={result['geometry_score']}) action={last_action}"
        )
        for issue in result.get('issues', []):
            logger.info(f"      ⚠️  {issue}")

        if result.get('api_error'):
            status = 'blocked'
            logger.warning(f"    ⛔ QA blocked for {view_name}; live PNG preserved")
            break

        if last_action == 'accept':
            status = 'passed'
            break

        candidate = _candidate_path(project, view_name)
        candidate.unlink(missing_ok=True)

        if last_action == 'targeted_edit':
            improved = False
            for edit_index in range(1, edit_attempts + 1):
                if not apply_targeted_edits(
                    project, llm, view_name, suffix, view_data, result, candidate, config
                ):
                    break
                candidate_result = evaluate_view(
                    project, llm, view_name, view_data, suffix, candidate, config, threshold
                )
                history.append(_history_entry(
                    attempt, candidate_result, f'targeted_edit_{edit_index}'
                ))
                logger.info(
                    f"      edit {edit_index}: overall={candidate_result['overall_score']}/10 "
                    f"action={candidate_result['action']}"
                )
                if candidate_result.get('api_error'):
                    break
                if _candidate_improves(result, candidate_result):
                    if _commit_candidate(project, candidate, live):
                        improved = True
                        result = last_result = live_verdict = candidate_result
                        last_action = candidate_result['action']
                        if candidate_result['action'] == 'accept':
                            status = 'passed'
                            break
                else:
                    candidate.unlink(missing_ok=True)
                if status == 'passed':
                    break
            if status == 'passed':
                break
            if not improved:
                edits_failed = True
                _set_correction(view_data, _edit_instruction(result))
            if (last_result and last_result['overall_score'] >= critic.ROOM_QA_INSTRUCTION_UNTIL
                    and not _has_high_issue(last_result)):
                logger.info(f"    ℹ️  {view_name}: {last_result['overall_score']}/10 with no high-severity defects "
                            "after targeted edit — keeping layout without destructive full re-render")
                break
            continue

        if last_action == 'regenerate':
            # Full reset: the accumulated corrections are part of what failed.
            view_data['qa_corrections'] = []
        else:  # regenerate_with_instructions
            _set_correction(
                view_data, result.get('regeneration_prompt') or _edit_instruction(result)
            )

        if attempt >= max_attempts:
            break

        if not _render_candidate(project, llm, view_data, view_name, config, candidate):
            continue

        candidate_result = evaluate_view(
            project, llm, view_name, view_data, suffix, candidate, config, threshold
        )
        history.append(_history_entry(attempt + 1, candidate_result, candidate_result['action']))
        logger.info(
            f"      re-render: overall={candidate_result['overall_score']}/10 "
            f"action={candidate_result['action']}"
        )
        if candidate_result.get('api_error'):
            candidate.unlink(missing_ok=True)
            continue
        if _candidate_improves(result, candidate_result):
            if _commit_candidate(project, candidate, live):
                last_result = live_verdict = candidate_result
                last_action = candidate_result['action']
                if candidate_result['action'] == 'accept':
                    status = 'passed'
                    break
        else:
            candidate.unlink(missing_ok=True)

    if status != 'passed':
        if last_result and last_result.get('api_error'):
            status = 'blocked'
        elif last_result and last_result.get('action') == 'accept':
            status = 'passed'
        else:
            status = 'accepted'
        note = 'did not pass; accepted, not judged again unless re-rendered' if status == 'accepted' else status
        logger.warning(f"    ❌ {view_name} QA {note} after {attempts} attempt(s); best image kept")

    persist_view_qa(
        project,
        view_name,
        view_data,
        status=status,
        result=last_result,
        action=last_action,
        attempts=attempts,
        history=history,
        threshold=threshold,
        model=model,
    )
    return {
        'view': view_name,
        'status': status,
        'action': last_action,
        'scores': {
            'style': (last_result or {}).get('style_score'),
            'architecture': (last_result or {}).get('architecture_score'),
            'geometry': (last_result or {}).get('geometry_score'),
            'overall': (last_result or {}).get('overall_score'),
        },
        'attempts': attempts,
        'threshold': threshold,
        'warnings': [STOP_AFTER_MAX] if status == 'accepted' else [],
    }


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
    from lib.studio.artist import _render_single_ref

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


def used_views(project) -> set[str]:
    """Safe names of the views panels name in location_references (plus video turn refs when VIDEO_EXTRA_TURN_REFS=1)."""
    path = project.output_dir / 'animation_metadata.json'
    if not path.exists():
        logger.warning(f"  ⚠️  {path} not found: no screenplay, so no derived view is used yet")
        return set()
    meta = json.loads(path.read_text(encoding='utf-8'))
    scenes = meta.get('scenes', [])
    used = {safe_name(r) for s in scenes for p in s.get('panels', []) for r in p.get('location_references') or []}
    from lib.studio.room_blocking import scene_video_turn_refs, video_extra_turn_refs_enabled
    if video_extra_turn_refs_enabled():
        for s in scenes:
            for p in s.get('panels', []):
                for entry in p.get('video_location_references') or []:
                    slug = entry.get('ref') if isinstance(entry, dict) else entry
                    if slug:
                        used.add(safe_name(slug))
        if not getattr(project, 'character_info', None):
            from lib.studio.artist import load_character_refs
            load_character_refs(project)
        aspect = ((meta.get('config') or {}).get('image_generation') or {}).get('aspect_ratio', '9:16')
        for slug in scene_video_turn_refs(scenes, (project.character_info or {}).get, aspect=aspect):
            used.add(safe_name(slug))
    return used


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
                  and overall >= critic.ROOM_QA_FULL_REGEN_BELOW))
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
    pass_threshold: int = critic.ROOM_QA_PASS_THRESHOLD,
    max_attempts: int = 3,
    edit_attempts: int = 1,
    allow_unverified_vte: bool = False,
    allow_unverified_vfe: bool = False,
    strict_truth: bool = False,
    force: bool = False,
    blender_cmd: str = 'blender',
    model: str = '',
    anchor_llm=None,
    views: str = 'all',
) -> dict:
    """Run the full VFE → VTE → anchors/sketch → derived chain.

    VTE is gated on a passed VFE and derived views on a passed VTE. The
    ``allow_unverified_*`` flags render past a failed gate (the summary records
    the views as unverified). ``views``: VIEW_SCOPES.
    """
    from lib.studio.artist import (
        load_character_refs,
        remake_room_refs,
        run_room_anchors,
    )
    from lib.studio.room_sketch import render_sketches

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
            from lib.studio.shape_classifier import ensure_project_shapes
            ensure_project_shapes(project, anchor_llm or llm, room_filter=planned)
            render_sketches(project, config, blender_cmd=blender_cmd, room_filter=planned)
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
                from lib.studio.shape_classifier import ensure_project_shapes
                ensure_project_shapes(project, anchor_llm or llm, room_filter=set(anchor_bases))
                render_sketches(project, config, blender_cmd=blender_cmd,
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
        strict_truth=strict_truth, force=force, blender_cmd=blender_cmd, model=model,
        anchor_llm=anchor_llm, wanted=wanted)

    summary_path = project.ref_dir / QA_SUMMARY_NAME
    atomic_write(summary_path, json.dumps(summary, indent=2, ensure_ascii=False))
    logger.info(f"  📄 Room-view QA summary: {summary_path}")
    return summary


def _derived_view(project, llm, config: dict, base: str, suffix: str, *, force: bool, qa: dict) -> dict:
    """Render one stale view built from verified truth, then QA it."""
    from lib.studio.artist import _render_single_ref

    view_name = f'{base}-{suffix}'
    json_path = project.ref_dir / f"{safe_name(view_name)}.json"
    png_path = project.ref_dir / f"{safe_name(view_name)}.png"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    if _view_is_stale(data, png_path, force):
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
    project.character_images[view_name] = str(png_path)
    return run_view_qa_loop(project, llm, view_name, config=config, **qa)


def _derived_views(project, llm, config: dict, bases, suffixes, *, force: bool, qa: dict,
                   wanted: set[str] | None = None) -> dict[str, dict]:
    """Every stale derived view of every base (only ``wanted`` safe names, if given), AI_IMAGE_CONCURRENCY at a time:
    they depend on the truth views alone, not on each other. → {base: {suffix: result}}."""
    from lib.studio.room_blocking import ACROSS_VIEWS, axial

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
    pass_threshold: int = critic.ROOM_QA_PASS_THRESHOLD,
    max_attempts: int = 3,
    edit_attempts: int = 1,
    allow_unverified: bool = False,
    strict_truth: bool = False,
    force: bool = False,
    blender_cmd: str = 'blender',
    model: str = '',
    anchor_llm=None,
    wanted: set[str] | None = None,
) -> dict:
    """Outdoor chain: View-Primary (description QA) → anchors + station sketches → the three station views; a
    rooftop's View-Primary is an aerial rendered from its sketch when it has anchors, and its eight edge views follow.

    A Primary that fails QA blocks its other views unless ``allow_unverified``. Returns
    ``{'locations': {base: {'views': {...}, 'error'?}}, 'failed': [base, ...]}``.
    """
    from lib.studio.artist import run_room_anchors
    from lib.studio.room_sketch import render_sketches

    out: dict[str, Any] = {'locations': {}, 'failed': []}
    verified: list[str] = []
    qa = dict(threshold=pass_threshold, max_attempts=max_attempts, edit_attempts=edit_attempts, model=model)
    candidates = _room_targets(project, locations, kind='Outdoor', truth=OUTDOOR_TRUTH)
    if use_sketches and (planned := {b for b, info in candidates
                                     if info.get('anchor_points') and (rooftop(b) or info.get('floor_plan'))}):
        try:  # an anchored rooftop's aerial or a planned street's View-Primary renders from its sketch, as a VFE does
            from lib.studio.shape_classifier import ensure_project_shapes
            ensure_project_shapes(project, anchor_llm or llm, room_filter=planned)
            render_sketches(project, config, blender_cmd=blender_cmd, room_filter=planned)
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
            from lib.studio.shape_classifier import ensure_project_shapes
            ensure_project_shapes(project, anchor_llm or llm, room_filter=set(grounded))
            render_sketches(project, config, blender_cmd=blender_cmd, room_filter=set(grounded))
        except Exception as exc:
            logger.warning(f"  ⚠️  Outdoor sketch rendering failed ({exc}); station views render from View-Primary only")
    for base, views in _derived_views(project, llm, config, verified, OUTDOOR_DERIVED, force=force, qa=qa,
                                      wanted=wanted).items():
        out['locations'][base]['views'].update(views)
    return out
