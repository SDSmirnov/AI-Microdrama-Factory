"""Shared reference resolver: base refs, location variants, and composite insets.

One resolver feeds panel render, panel QA, and panel edit so a variant or inset
resolves to the same asset everywhere. The resolver is pure: it never mutates the
panel or scene metadata.
"""
import json
import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from lib.core.project import Project
from lib.core.utils import VIEW_SUFFIX
from lib.studio.bible.ref_names import match_ref
from lib.studio.continuity.ledger import area_of, panel_place
from lib.studio.geometry.views.view_catalog import VIEW_ALIKE
from lib.studio.refs.ref_errors import CompositeError, MissingRefAsset, RefResolutionError, VariationError
from lib.studio.refs.variations import (
    file_sha256,
    location_variation_key,
    match_variation_target,
    panel_variation_requests,
    resolve_variant_asset,
)

logger = logging.getLogger(__name__)

PURPOSES = ("render", "qa", "edit")
COMPOSITE_MODES = {  # kind: its modes
    "screen": ("screen",),
    "window": ("inside_out", "outside_in"),
    "optical": ("screen", "inside_out", "outside_in"),
}
_COMPOSITE_KEYS = frozenset({"kind", "mode", "inner_ref", "device_anchor"})
_FALLBACK_TRUTHY = ("1", "true", "yes", "on")


@dataclass(frozen=True)
class ResolvedRef:
    name: str
    kind: str  # base | variation | prior_shot | inset
    png_path: Path
    info: dict = field(default_factory=dict)
    ref_type: str = "Character"
    variation: str | None = None
    variation_axes: dict | None = None
    fallback_variation: str | None = None
    inset: bool = False
    composite_kind: str | None = None
    composite_mode: str | None = None
    device_anchor: str | None = None
    prior_shot: bool = False
    prior_panel_index: int | None = None


@dataclass(frozen=True)
class ResolvedPanelRefs:
    refs: list[ResolvedRef]
    composite: dict | None = None


def _fallback_enabled() -> bool:
    return (os.getenv("AI_VARIANT_FALLBACK", "") or "").strip().lower() in _FALLBACK_TRUTHY


def _norm(name: str) -> str:
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def _load_info(project: Project, name: str, png_path: Path) -> dict:
    """Ref metadata: sibling .json beside the base PNG first, then project.character_info."""
    meta_path = Path(png_path).with_suffix(".json")
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return dict(data)
        except Exception as exc:
            logger.warning(f"⚠️  Unreadable metadata for {meta_path}: {exc}")
    info_map = getattr(project, "character_info", None) or {}
    info = info_map.get(name)
    if not isinstance(info, dict):
        matched = match_ref(name, info_map)
        info = info_map.get(matched) if matched else None
    return dict(info) if isinstance(info, dict) else {}


def _ref_type(info: dict) -> str:
    return str(info.get("type") or "Character")


def _resolve_base_name(name: str, project: Project) -> str | None:
    images = getattr(project, "character_images", None) or {}
    if name in images:
        return name
    return match_ref(name, images)


def _base_ref(project: Project, name: str) -> ResolvedRef:
    matched = _resolve_base_name(name, project)
    if matched is None:
        raise MissingRefAsset(f"Reference image missing for {name!r}")
    png_path = Path(project.character_images[matched])
    info = _load_info(project, matched, png_path)
    return ResolvedRef(name=matched, kind="base", png_path=png_path, info=info,
                       ref_type=_ref_type(info))


def validate_composite(panel: dict) -> dict | None:
    """Validate panel.composite metadata; return a normalized copy or None when absent."""
    comp = panel.get("composite")
    if comp is None:
        return None
    if not isinstance(comp, dict):
        raise CompositeError(f"panel.composite must be an object, got {type(comp).__name__}")
    unknown = set(comp) - _COMPOSITE_KEYS
    if unknown:
        raise CompositeError(
            "Unsupported composite field(s): " + ", ".join(sorted(unknown))
        )
    if comp.get("nested"):
        raise CompositeError("Nested composites are not supported")
    kind = comp.get("kind")
    if not isinstance(kind, str) or kind not in COMPOSITE_MODES:
        raise CompositeError(
            f"Invalid composite kind {kind!r}; allowed: {', '.join(COMPOSITE_MODES)}"
        )
    mode = comp.get("mode")
    if mode not in COMPOSITE_MODES[kind]:
        raise CompositeError(
            f"Invalid composite mode {mode!r} for a {kind}; allowed: {', '.join(COMPOSITE_MODES[kind])}"
        )
    inner = comp.get("inner_ref")
    if not isinstance(inner, str) or not inner.strip():
        raise CompositeError("panel.composite requires a non-empty inner_ref")
    inner = inner.strip()
    outer_names = [r for r in (panel.get("location_references") or []) if isinstance(r, str)]
    if kind != "optical" and any(_norm(inner) == _norm(outer) for outer in outer_names):  # optics may frame the panel itself
        raise CompositeError(
            f"Composite inner_ref {inner!r} references its own outer location"
        )
    if not isinstance(comp.get("device_anchor") or "", str):
        raise CompositeError("panel.composite.device_anchor must be a string")
    normalized = dict(comp)
    normalized["inner_ref"] = inner
    return normalized


def _inset_ref(project: Project, composite: dict) -> ResolvedRef:
    inner = composite["inner_ref"]
    matched = _resolve_base_name(inner, project)
    if matched is None:
        raise MissingRefAsset(
            f"Composite inner_ref {inner!r} is not a known reference with a PNG"
        )
    png_path = Path(project.character_images[matched])
    if not png_path.exists():
        raise MissingRefAsset(f"Composite inner_ref {inner!r} PNG missing: {png_path}")
    info = _load_info(project, matched, png_path)
    return ResolvedRef(
        name=matched,
        kind="inset",
        png_path=png_path,
        info=info,
        ref_type=_ref_type(info),
        inset=True,
        composite_kind=composite.get("kind"),
        composite_mode=composite.get("mode"),
        device_anchor=composite.get("device_anchor"),
    )


def _variation_map(panel: dict, project: Project) -> dict[str, Any]:
    """Map canonical base location ref name -> VariationSpec for this panel."""
    requests = panel_variation_requests(panel)
    if not requests:
        return {}
    loc_refs = [r for r in (panel.get("location_references") or []) if isinstance(r, str)]
    mapping: dict[str, Any] = {}
    for request in requests:
        targets = match_variation_target(request.target, loc_refs)
        if not targets:
            raise VariationError(
                f"location_variations target {request.target!r} does not match "
                f"location_references {loc_refs}"
            )
        for target in targets:
            base = _resolve_base_name(target, project) or target
            existing = mapping.get(base)
            if existing is not None and existing.key != request.spec.key:
                raise VariationError(
                    f"Conflicting variations for {base}: {existing.key!r} and {request.spec.key!r}"
                )
            mapping[base] = request.spec
    return mapping


def _variation_ref(project: Project, base: ResolvedRef, spec) -> ResolvedRef:
    try:
        png_path, _sidecar = resolve_variant_asset(project.ref_dir, base.name, spec)
    except MissingRefAsset as exc:
        if not _fallback_enabled():
            raise
        logger.warning(
            f"  ⚠️  Variant fallback to base view for {base.name} [{spec.key}]: {exc}"
        )
        info = dict(base.info)
        info["variation_fallback"] = spec.key
        return ResolvedRef(
            name=base.name,
            kind="base",
            png_path=base.png_path,
            info=info,
            ref_type=base.ref_type,
            fallback_variation=spec.key,
        )
    return ResolvedRef(
        name=base.name,
        kind="variation",
        png_path=png_path,
        info=dict(base.info),
        ref_type=base.ref_type,
        variation=spec.key,
        variation_axes=dict(spec.axes),
    )


def location_variant(panel: dict, name: str, project: Project) -> ResolvedRef | None:
    """The variant the panel shows its location `name` in, for the video refs; None when it shows the base view.
    An unusable variant raises MissingRefAsset, or falls back to the base view under AI_VARIANT_FALLBACK=1."""
    if not (variations := _variation_map(panel, project)):
        return None
    base = _resolve_base_name(name, project) or name
    return _variation_ref(project, _base_ref(project, base), variations[base]) if base in variations else None


def _primary_location_ref(panel: dict) -> str:
    for ref in panel.get("location_references") or []:
        if isinstance(ref, str) and ref.strip():
            return ref.strip()
    return ""


def _view_family(ref_name: str) -> tuple[str, str]:

    match = VIEW_SUFFIX.search(ref_name or "")
    if match is None:
        return ("raw", (ref_name or "").strip().lower())
    suffix = match.group(0)[1:].lower()
    alike = {key.lower(): value.lower() for key, value in VIEW_ALIKE.items()}
    return ("view", alike.get(suffix, suffix))


def _place_key(panel: dict, scene: dict | None) -> str:
    place = panel_place(panel, scene)
    return area_of(place).strip().lower()


def _variation_key(panel: dict) -> str | None:
    loc_refs = [r for r in (panel.get("location_references") or []) if isinstance(r, str) and r.strip()]
    if not loc_refs:
        return None
    return location_variation_key(panel, loc_refs[0])


def _ordered_panels(scene: dict, panel: dict) -> tuple[list[dict], int, list[int]]:
    """Scene panels in panel_index order, current position, and time-segment per panel."""
    current_pid = panel.get("panel_index")
    if current_pid is None:
        return [], -1, []
    raw = list(scene.get("panels") or [])
    if not any(p is panel or p.get("panel_index") == current_pid for p in raw):
        raw.append(panel)
    ordered = sorted(raw, key=lambda p: p.get("panel_index") if isinstance(p.get("panel_index"), int) else 0)
    current_pos = next((i for i, p in enumerate(ordered) if p is panel), None)
    if current_pos is None:
        current_pos = next((i for i, p in enumerate(ordered)
                            if p.get("panel_index") == current_pid), None)
    if current_pos is None:
        return [], -1, []
    segments: list[int] = []
    segment = 0
    for item in ordered:
        if (item.get("state") or {}).get("time_cut"):
            segment += 1
        segments.append(segment)
    return ordered, current_pos, segments


def _structural_prior_candidates(panel: dict, scene: dict | None) -> list[tuple[int, dict]]:
    """Earlier scene panels that share place, view family, time segment, and variation."""
    if not isinstance(scene, dict):
        return []
    ordered, current_pos, segments = _ordered_panels(scene, panel)
    if current_pos <= 0:
        return []
    current_segment = segments[current_pos]
    current_place = _place_key(panel, scene)
    if not current_place:
        return []
    current_family = _view_family(_primary_location_ref(panel))
    current_variation = _variation_key(panel)
    candidates: list[tuple[int, dict]] = []
    for index in range(current_pos):
        candidate = ordered[index]
        if candidate.get("panel_index") == panel.get("panel_index"):
            continue
        if segments[index] != current_segment:
            continue
        if _place_key(candidate, scene) != current_place:
            continue
        if _view_family(_primary_location_ref(candidate)) != current_family:
            continue
        try:
            candidate_variation = _variation_key(candidate)
        except RefResolutionError as exc:
            logger.info(
                f"  ⏭  Prior-shot details ref skipped for scene {scene.get('scene_id')} "
                f"panel {panel.get('panel_index')}: panel {candidate.get('panel_index')} "
                f"has invalid variation metadata ({exc})"
            )
            continue
        if candidate_variation != current_variation:
            continue
        candidates.append((index, candidate))
    return candidates


def scene_uses_prior_shot(scene: dict) -> bool:
    """True when any panel in the scene can use an earlier panel as a details ref."""
    panels = list(scene.get("panels") or [])
    for panel in panels:
        try:
            if _structural_prior_candidates(panel, scene):
                return True
        except RefResolutionError:
            continue
    return False


def _panel_png_path(project: Project, scene_id: int | None, panel_index: int | None) -> Path | None:
    if scene_id is None or not isinstance(panel_index, int):
        return None
    panels_dir = getattr(project, "panels_dir", None)
    if panels_dir is None:
        return None
    for suffix in ("_static", "_start"):
        path = Path(panels_dir) / f"{int(scene_id):03d}_{panel_index:02d}{suffix}.png"
        if path.exists():
            return path
    return None


def _prior_panel_status(png_path: Path) -> str:
    """'passed', 'unjudged', 'failed', 'stale', or 'missing' for a prior panel PNG."""
    qa_path = png_path.with_suffix(".qa.json")
    if not qa_path.exists():
        return "unjudged"
    try:
        record = json.loads(qa_path.read_text(encoding="utf-8"))
    except Exception:
        return "stale"
    if not isinstance(record, dict):
        return "stale"
    status = record.get("status")
    if status == "failed":
        return "failed"
    recorded = record.get("png_sha256")
    if isinstance(recorded, str) and recorded:
        try:
            if recorded != file_sha256(png_path):
                return "stale"
        except OSError:
            return "missing"
    return "passed" if status == "passed" else "unjudged"


def select_prior_shot(panel: dict, scene: dict | None, project: Project) -> ResolvedRef | None:
    """Deterministically select one earlier panel PNG as a details-only ref, or None."""
    if not isinstance(scene, dict) or project is None:
        return None
    candidates = _structural_prior_candidates(panel, scene)
    if not candidates:
        if panel.get("panel_index") not in (None, 1):
            logger.info(
                f"  ⏭  No qualifying prior-shot details ref for scene {scene.get('scene_id')} "
                f"panel {panel.get('panel_index')}"
            )
        return None
    scene_id = scene.get("scene_id")
    eligible: list[tuple[bool, int, Path, dict]] = []
    for _index, candidate in candidates:
        pid = candidate.get("panel_index")
        png_path = _panel_png_path(project, scene_id, pid)
        if png_path is None:
            logger.info(
                f"  ⏭  Prior-shot details ref skipped for scene {scene_id} "
                f"panel {panel.get('panel_index')}: panel {pid} PNG missing"
            )
            continue
        status = _prior_panel_status(png_path)
        if status in ("failed", "stale", "missing"):
            logger.info(
                f"  ⏭  Prior-shot details ref skipped for scene {scene_id} "
                f"panel {panel.get('panel_index')}: panel {pid} {status}"
            )
            continue
        eligible.append((status == "passed", pid, png_path, candidate))
    if not eligible:
        return None
    _passed, pid, png_path, _candidate = max(eligible, key=lambda item: (item[0], item[1]))
    logger.info(
        f"  🔗 Prior-shot details ref for scene {scene_id} panel {panel.get('panel_index')}: "
        f"panel {pid} ({png_path.name})"
    )
    return ResolvedRef(
        name=f"Prior-Shot-P{pid:02d}",
        kind="prior_shot",
        png_path=png_path,
        info={"type": "PriorShot",
              "visual_desc": f"Earlier panel {pid} of the same scene, place and view family."},
        ref_type="PriorShot",
        prior_shot=True,
        prior_panel_index=pid,
    )


def resolve_panel_refs(panel: dict, scene: dict | None, project: Project,
                       purpose: str = "render", *, include_prior_shot: bool = True) -> ResolvedPanelRefs:
    """Resolve a panel's references for render, QA, or edit.

    Order: panel references (declared order, deduped), location references, then
    a composite inset, then at most one prior-shot details ref. A variant keeps
    the base ref name and swaps only its PNG.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown resolver purpose {purpose!r}; expected one of {PURPOSES}")

    composite = validate_composite(panel)
    variations = _variation_map(panel, project)

    char_names = list(panel.get("references") or [])
    loc_names = list(panel.get("location_references") or [])
    ordered = list(dict.fromkeys([*char_names, *loc_names]))

    images = getattr(project, "character_images", None) or {}
    refs: list[ResolvedRef] = []
    seen: set[str] = set()
    for raw_name in ordered:
        matched = match_ref(raw_name, images)
        if matched is None:
            # A variation request for a missing base asset must fail loudly.
            norm = _norm(raw_name)
            if any(_norm(base) == norm for base in variations):
                raise MissingRefAsset(f"Location view missing for variation target {raw_name!r}")
            logger.warning(f"  ⚠️  No ref for [{raw_name}]")
            continue
        if matched in seen:
            continue
        seen.add(matched)
        base = _base_ref(project, matched)
        spec = variations.get(matched)
        if spec is not None:
            refs.append(_variation_ref(project, base, spec))
        else:
            refs.append(base)

    if composite is not None:
        inset = _inset_ref(project, composite)
        if inset.name not in seen:
            refs.append(inset)
        elif inset.composite_kind == "optical":
            refs = [replace(r, composite_kind="optical") if r.name == inset.name else r for r in refs]

    if include_prior_shot:
        prior = select_prior_shot(panel, scene, project)
        if prior is not None and prior.name not in seen:
            refs.append(prior)

    return ResolvedPanelRefs(refs=refs, composite=composite)


def resolve_scene_refs(scene: dict, project: Project, purpose: str = "render") -> list[ResolvedRef]:
    """Resolve all refs used across a scene's panels in first-appearance order.

    A scene grid shares one image per ref, so a base view and a variant (or two
    different variants) for the same ref across panels are rejected instead of
    silently using the first one for every panel. Per-panel prior-shot details
    refs are excluded because one grid image cannot carry a different earlier
    panel per panel.
    """
    refs: list[ResolvedRef] = []
    identities: dict[str, tuple[str, str | None]] = {}
    for panel in scene.get("panels", []) or []:
        resolved = resolve_panel_refs(panel, scene, project, purpose, include_prior_shot=False)
        for ref in resolved.refs:
            if ref.inset:
                identity = ("inset", None)
            elif ref.variation:
                identity = ("variation", ref.variation)
            elif ref.fallback_variation:
                identity = ("base-fallback", ref.fallback_variation)
            else:
                identity = ("base", None)
            prior = identities.get(ref.name)
            if prior is None:
                identities[ref.name] = identity
                refs.append(ref)
                continue
            if prior != identity:
                detail = f"{prior[0]} {prior[1] or ''}".strip() + " vs " + f"{identity[0]} {identity[1] or ''}".strip()
                error = CompositeError if "inset" in (prior[0], identity[0]) else VariationError
                raise error(
                    f"Scene {scene.get('scene_id')}: conflicting refs for {ref.name}: {detail}"
                )
    return refs
