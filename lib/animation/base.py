"""
BaseAnimator abstract class for animation backends.
"""
import hashlib
import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.animation.capabilities import MODELS, caps_for, estimate_clip_cost

logger = logging.getLogger(__name__)

TAKES_LOG = 'takes.jsonl'
_TAKES_LOCK = threading.Lock()  # clips run in worker threads; one line per take, never interleaved

# Injected into every animation prompt regardless of backend.
# Prevents uncanny-valley artifacts that video models add automatically to
# tense/emotional scenes (sweat, tears, breath vapor, oral fluids, theatrical faces).
ANIMATION_PROHIBITIONS = (
    "CRITICALLY FORBIDDEN: object morphing, adding new objects, adding new actors.\n"
    "NO sweat — no dripping, beading, shiny skin, or wet clothing.\n"
    "NO tears — no tear tracks, glistening eyes, or eyes filling with liquid.\n"
    "NO breath vapor or mouth condensation — no visible exhale cloud.\n"
    "NO oral liquids — no saliva, drool, foam, or spittle.\n"
    "NO theatrical facial extremes: no bared teeth in anger, no sustained gaping mouth, "
    "no frozen wide-eye terror held beyond 1s.\n"
    "NO crying face for fear or shock: no trembling chin, no knotted jaw, no deeply drawn brows.\n"
)


def clip_path_for_panel(start_path: Path, out_dir: Path) -> Path:
    """Return the canonical clip path for a panel image.

    Panel images are named ``{scene:03d}_{panel:02d}_{frame}.png``; clips
    must be named ``clip_{scene:02d}_{panel:03d}.mp4`` so ``studio.post.cutter``
    can find them. Non-standard stems fall back to the legacy stem-derived
    id.
    """
    parts = start_path.stem.split("_")
    if len(parts) >= 2:
        try:
            return out_dir / f"clip_{int(parts[0]):02d}_{int(parts[1]):03d}.mp4"
        except ValueError:
            pass
    legacy = start_path.stem.replace("_start", "").replace("_static", "")
    return out_dir / f"clip_{legacy}.mp4"


def qa_failed(panel_path: Path, force: bool = False) -> bool:
    """A panel whose .qa.json says it failed QA is not animated (a clip of a broken frame is paid for twice);
    force animates it. No record or an unreadable one: animated, as before panel QA existed."""
    record = panel_path.with_suffix('.qa.json')
    if force or not record.exists():
        return False
    try:
        failed = json.loads(record.read_text(encoding='utf-8')).get('status') == 'failed'
    except (OSError, ValueError) as e:
        logger.warning(f"⚠️  {record.name} unreadable ({e}): animating {panel_path.name}")
        return False
    if failed:
        logger.warning(f"⚠️  {panel_path.name} failed QA: not animated (--force animates it)")
    return failed


def save_prompt(out_path: Path, prompt: str) -> None:
    """The exact prompt of the clip's latest take, beside it: clip_01_001.prompt.txt (written before submitting)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.with_suffix('.prompt.txt').write_text(prompt, encoding='utf-8')


def log_take(out_path: Path, prompt: str, *, model: str, seconds: int, resolution: str, n_images: int,
             started: float, error: BaseException | None = None) -> None:
    """Append one line per paid attempt to takes.jsonl beside the clips: what was sent, what it cost, how it ended.

    A report, not a source of truth: the next take is still built from animation_metadata.json. The full prompt is
    kept so two takes can be diffed after .prompt.txt was overwritten. It never fails the clip it reports on.
    """
    try:
        entry = {'ts': datetime.now().isoformat(timespec='seconds'), 'clip': out_path.name, 'model': model,
                 'seconds': seconds, 'resolution': resolution, 'images': n_images,
                 'est_cost_usd': _clip_cost(model, seconds, resolution, n_images),
                 'elapsed_s': round(time.monotonic() - started, 1), 'status': 'error' if error else 'ok',
                 **({'error': str(error)[:300]} if error else {}),
                 'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest()[:16], 'prompt': prompt}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        path = out_path.parent / TAKES_LOG
        with _TAKES_LOCK:
            entry = {'take': 1 + sum(_take(line).get('clip') == out_path.name for line in
                                     (path.read_text(encoding='utf-8').splitlines() if path.exists() else [])),
                     **entry}
            with path.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except Exception as e:  # the clip is already paid for: a broken report must not mark it failed
        logger.warning("takes.jsonl not updated for %s: %s", out_path.name, e)


def _clip_cost(model: str, seconds: int, resolution: str, n_images: int) -> float | None:
    """Only a model on the price list has a price: caps_for's fallback envelope would invent one."""
    try:
        return round(estimate_clip_cost(model, seconds, resolution, n_images), 3) if caps_for(model).slug in MODELS else None
    except ValueError:  # the model has no price at this resolution
        return None


def _take(line: str) -> dict:
    """One takes.jsonl line; a hand-edited, broken line counts as no take."""
    try:
        return json.loads(line)
    except ValueError:
        return {}


class BaseAnimator(ABC):
    """Abstract base for video animation backends."""

    @abstractmethod
    def animate(
        self,
        start_path: Path,
        end_path: Optional[Path],
        meta: dict,
        index: int,
        out_dir: Path,
    ) -> Optional[Path]:
        """
        Animate a panel from start frame to end frame.

        start_path: path to start PNG
        end_path:   path to end PNG (or None for image-to-video)
        meta:       panel metadata dict
        index:      sequential index for logging
        out_dir:    directory to write the output clip

        Returns path to the output clip, or None on failure.
        """
        ...
