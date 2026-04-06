"""render-variations: detect, report, and generate location render variants."""
import logging
import sys

from PIL import Image

from lib.commands.common import _make_llm, _make_vision_llm
from lib.core.project import QA_JUDGE_MODEL, QA_REASONING_EFFORT, load_project
from lib.core.utils import safe_name
from lib.studio.bible.ref_names import match_ref
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.artist.render_utils import _load_scenes
from lib.studio.geometry.views.view_geometry import _nearest_supported_aspect
from lib.studio.refs.ref_errors import MissingRefAsset, VariationError
from lib.studio.geometry.views.view_refs import used_views
from lib.studio.refs.variations import (
    base_png_path,
    collect_variation_requests,
    generate_variant,
    resolve_variant_asset,
)

logger = logging.getLogger(__name__)


def _scene_filter(value) -> int | None:
    if value is None or str(value).lower() == "all":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        logger.error(f"❌ Invalid scene {value!r}; expected a scene id or 'all'")
        sys.exit(2)


def _views_filter(value: str | None) -> tuple[str, set[str]]:
    raw = (value or "used").strip()
    if raw.lower() in ("all", "used", ""):
        return raw.lower() or "used", set()
    return "explicit", {safe_name(v.strip()) for v in raw.split(",") if v.strip()}


def cmd_render_variations(args):
    project, prompts, _ = load_project(style=args.style)
    load_character_refs(project)
    scene_id = _scene_filter(getattr(args, "scene", "all"))
    scenes = _load_scenes(project)
    if scene_id is not None:
        scenes = [s for s in scenes if s.get("scene_id") == scene_id]
        if not scenes:
            logger.error(f"❌ Scene {scene_id} not found in animation_metadata.json")
            sys.exit(2)

    try:
        requests = collect_variation_requests(scenes)
    except VariationError as exc:
        logger.error(f"❌ {exc}")
        sys.exit(2)

    view_mode, explicit_views = _views_filter(getattr(args, "views", "used"))
    if view_mode == "used":
        used = used_views(project)
        requests = [r for r in requests if safe_name(r[2]) in used]
    elif view_mode == "explicit":
        requests = [r for r in requests if safe_name(r[2]) in explicit_views]

    # Deduplicate by (base ref, canonical variation key), preserving scene order.
    unique: list[tuple[str, object]] = []
    seen: set[tuple[str, str]] = set()
    for _sid, _pid, base_ref, spec in requests:
        canonical = match_ref(base_ref, project.character_images) or base_ref
        key = (canonical, spec.key)
        if key not in seen:
            seen.add(key)
            unique.append((canonical, spec))

    if not unique:
        logger.info("✅ No location variations requested.")
        return

    if not getattr(args, "write", False):
        missing = 0
        for base_ref, spec in unique:
            try:
                resolve_variant_asset(project.ref_dir, base_ref, spec)
                logger.info(f"  ✓ ready: {base_ref} [{spec.key}]")
            except MissingRefAsset as exc:
                missing += 1
                logger.warning(f"  ⚠️  missing: {base_ref} [{spec.key}]: {exc}")
        logger.info(
            f"📋 {len(unique)} variation request(s): {len(unique) - missing} ready, {missing} missing. "
            "Re-run with --write to generate."
        )
        return

    llm = _make_llm(args.llm, project, system_prompt=prompts.get("screenplay", ""))
    qa_llm = _make_vision_llm(
        args.llm, project, system_prompt=prompts.get("screenplay", ""),
        model=QA_JUDGE_MODEL, reasoning_effort=QA_REASONING_EFFORT,
    )
    failures = []
    for base_ref, spec in unique:
        try:
            with Image.open(base_png_path(project.ref_dir, base_ref)) as base:
                aspect_ratio = _nearest_supported_aspect(base.width / base.height)  # the view's own, not the film's
            sidecar = generate_variant(
                project.ref_dir, base_ref, spec, llm,
                aspect_ratio=aspect_ratio, image_size="1K",
                force=getattr(args, "force", False),
                qa_llm=qa_llm,
            )
        except Exception as exc:
            failures.append((base_ref, spec.key, str(exc)))
            logger.error(f"  ❌ {base_ref} [{spec.key}]: {exc}")
            continue
        qa = sidecar.get("qa") or {}
        if qa.get("status") == "failed":
            failures.append((base_ref, spec.key, qa.get("summary", "variant QA failed")))
            logger.error(f"  ❌ {base_ref} [{spec.key}]: QA failed: {qa.get('summary', '')}")
        else:
            logger.info(f"  ✅ {base_ref} [{spec.key}] ({qa.get('status')})")

    logger.info(f"\nVariations: {len(unique) - len(failures)} ready, {len(failures)} failed.")
    if failures:
        sys.exit(2)


def register(sub):
    p = sub.add_parser(
        "render-variations",
        help="Detect and render location view variants (weather, season, time, density, damage)",
    )
    p.add_argument("scene", nargs="?", default="all", help="Scene id or 'all' (default: all)")
    p.add_argument("--views", default="used", help="used | all | comma-separated base view names (default: used)")
    p.add_argument("--write", action="store_true", help="Generate missing/stale variants and sidecars")
    p.add_argument("--force", action="store_true", help="Regenerate existing variants even when current")
    p.set_defaults(func=cmd_render_variations)
