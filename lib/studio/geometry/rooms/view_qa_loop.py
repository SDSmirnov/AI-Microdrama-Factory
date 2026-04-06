"""Renders, judges and corrects one view until it passes or its attempts are spent."""
from __future__ import annotations
import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from lib.core.prompts import NO_LABEL_TEXT
from lib.core.utils import atomic_write, safe_name
from lib.llm.base import BaseLLM
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist.room_views import zoom_crop_image
from lib.studio.geometry.rooms.view_judging import (
    VTE_SUFFIX, _has_floor_plan, evaluate_view, expected_aspect_for, truth_ref_paths,
)
from lib.studio.geometry.views.view_catalog import ZOOM_FACTOR, ZOOM_VIEWS
from lib.studio.geometry.views.view_refs import DONE, _png_sha256, style_anchor_png, view_suffix_of
from lib.studio.qa import room_critic

logger = logging.getLogger(__name__)

QA_DIRNAME = '.room_qa'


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

    if view_suffix in ZOOM_VIEWS:
        refs = []
        for _, path in truth_ref_paths(project.ref_dir, view_name, view_suffix):
            crop_path = _qa_dir(project) / f"{safe_name(view_name)}.parent_crop.png"
            crop = zoom_crop_image(path, float(view_data.get('zoom_factor') or ZOOM_FACTOR))
            try:
                crop.save(crop_path)
            finally:
                crop.close()
            refs.append(str(crop_path))
    else:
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


STOP_AFTER_MAX = 'stop_after_max_attempts'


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
    threshold: int = room_critic.ROOM_QA_PASS_THRESHOLD,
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
            if (last_result and last_result['overall_score'] >= room_critic.ROOM_QA_INSTRUCTION_UNTIL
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
