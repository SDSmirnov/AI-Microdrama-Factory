"""Location render variants: controlled vocabulary, sidecars, generation, and requests.

A variant is a post-computed edit of an already rendered location view. The base
view stays in ``location_references``; the resolver maps the base ref name to the
variant PNG for render, QA, and edit. Variant assets live outside the top-level
ref namespace so ``utils.ref_jsons()`` never scans their sidecars as refs.
"""
import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image

from lib.core.schemas import VARIATION_AXES as AXES
from lib.core.utils import atomic_write, safe_name
from lib.studio.continuity.ledger import area_of
from lib.studio.refs.ref_errors import MissingRefAsset, RefResolutionError, VariationError
from lib.studio.refs.retoucher import edit_image

logger = logging.getLogger(__name__)

AXIS_ORDER: tuple[str, ...] = tuple(AXES)
TOKEN_AXIS: dict[str, str] = {token: axis for axis, tokens in AXES.items() for token in tokens}
VARIATIONS_DIRNAME = ".variations"
DAMAGE_RULE = ("Damage scars, burns or floods what stands: every wall, opening and landmark stays recognisable in its "
               "place, and the floor people act on stays where it was.")
ACCEPTED_QA_STATUSES = ("passed", "generated")
QA_STATUS_FAILED = "failed"
QA_STATUS_PASSED = "passed"
QA_STATUS_GENERATED = "generated"

VARIANT_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean", "description": "True when the variant preserves the base architecture and applies the requested variation."},
        "summary": {"type": "string", "description": "One-sentence reason for the verdict."},
    },
    "required": ["passed", "summary"],
}


@dataclass(frozen=True)
class VariationSpec:
    key: str
    axes: dict[str, str]


@dataclass(frozen=True)
class VariationRequest:
    target: str
    spec: VariationSpec


def parse_variation(spec: str | VariationSpec) -> VariationSpec:
    """Parse a variation string into canonical token order; reject unknown or duplicate axes."""
    if isinstance(spec, VariationSpec):
        return spec
    if not isinstance(spec, str):
        raise VariationError(f"Variation must be a string, got {type(spec).__name__}")
    tokens = [t.strip().lower() for t in spec.split("+") if t.strip()]
    if not tokens:
        raise VariationError(
            "Empty variation; allowed tokens: " + ", ".join(sorted(TOKEN_AXIS))
        )
    axes: dict[str, str] = {}
    for token in tokens:
        axis = TOKEN_AXIS.get(token)
        if axis is None:
            raise VariationError(
                f"Unknown variation token {token!r}; allowed tokens: "
                + ", ".join(sorted(TOKEN_AXIS))
            )
        if axis in axes:
            raise VariationError(
                f"Duplicate {axis} token in variation {spec!r}: {axes[axis]!r} and {token!r}"
            )
        axes[axis] = token
    ordered = {axis: axes[axis] for axis in AXIS_ORDER if axis in axes}
    return VariationSpec(key="+".join(ordered.values()), axes=ordered)


def variation_slug(key: str) -> str:
    """Filesystem-safe path segment for a canonical variation key."""
    return re.sub(r"[^a-z0-9+-]+", "-", key.lower()).strip("-")


def _normalize_target(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")


def match_variation_target(target: str, refs: Iterable[str]) -> list[str]:
    """The `refs` a location_variations target means: the view it names, else every view of its place (`positions`
    may have turned the camera to another view since)."""
    refs = [r for r in refs if isinstance(r, str)]
    named = [r for r in refs if _normalize_target(r) == _normalize_target(target)]
    place = _normalize_target(area_of(target))
    return named or [r for r in refs if _normalize_target(area_of(r)) == place]


def panel_variation_requests(panel: dict) -> list[VariationRequest]:
    """The panel's explicit location_variations as normalized requests.

    Accepts both the idea-file list form ``[{"place": ..., "variation": ...}]``
    (``ref`` is accepted in place of ``place``) and the shorthand mapping form
    ``{ref: variation}``.
    """
    raw = panel.get("location_variations")
    if not raw:
        return []
    entries: list[tuple[str, object]] = []
    if isinstance(raw, dict):
        entries = [(str(k), v) for k, v in raw.items()]
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                raise VariationError(f"location_variations entry must be an object, got {item!r}")
            target = item.get("ref") or item.get("place")
            if not target:
                raise VariationError(f"location_variations entry needs 'place' or 'ref': {item!r}")
            entries.append((str(target), item.get("variation")))
    else:
        raise VariationError(
            f"location_variations must be a list or mapping, got {type(raw).__name__}"
        )
    requests: list[VariationRequest] = []
    seen: set[tuple[str, str]] = set()
    for target, variation in entries:
        spec = parse_variation(variation)
        key = (target.lower(), spec.key)
        if key in seen:
            continue
        seen.add(key)
        requests.append(VariationRequest(target=target, spec=spec))
    return requests


def location_variation_key(panel: dict, name: str) -> str | None:
    """The variation key the panel asks for its location ref `name`, None for the base view."""
    refs = panel.get("location_references") or []
    return next((r.spec.key for r in panel_variation_requests(panel)
                 if name in match_variation_target(r.target, refs)), None)


def collect_variation_requests(scenes: Iterable[dict]) -> list[tuple[int, int, str, VariationSpec]]:
    """(scene_id, panel_index, base_ref, spec) for every panel variation request, in scene order."""
    out: list[tuple[int, int, str, VariationSpec]] = []
    for scene in scenes:
        sid = scene.get("scene_id")
        for panel in scene.get("panels", []) or []:
            pid = panel.get("panel_index")
            refs = panel.get("location_references") or []
            for request in panel_variation_requests(panel):
                base_refs = match_variation_target(request.target, refs)
                if not base_refs:
                    raise VariationError(
                        f"Scene {sid} panel {pid}: location_variations target "
                        f"{request.target!r} does not match location_references {refs}"
                    )
                out += [(sid, pid, base_ref, request.spec) for base_ref in base_refs]
    return out


def base_png_path(ref_dir: Path, base_ref: str) -> Path:
    return Path(ref_dir) / f"{safe_name(base_ref)}.png"


def variant_paths(ref_dir: Path, base_ref: str, spec: VariationSpec) -> tuple[Path, Path]:
    folder = Path(ref_dir) / VARIATIONS_DIRNAME / variation_slug(spec.key)
    stem = safe_name(base_ref)
    return folder / f"{stem}.png", folder / f"{stem}.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve_variant_asset(
    ref_dir: Path,
    base_ref: str,
    spec: VariationSpec,
    accept_statuses: tuple[str, ...] = ACCEPTED_QA_STATUSES,
) -> tuple[Path, dict]:
    """Return (variant_png, sidecar) when the variant is present, current, and usable."""
    base_png = base_png_path(ref_dir, base_ref)
    if not base_png.exists():
        raise MissingRefAsset(f"Base view PNG missing for {base_ref}: {base_png}")
    png_path, json_path = variant_paths(ref_dir, base_ref, spec)
    if not png_path.exists() or not json_path.exists():
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is missing. "
            "Run `make render-variations SCENE=<n> VIEWS=used WRITE=1`."
        )
    try:
        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise MissingRefAsset(f"Variant sidecar unreadable for {base_ref} [{spec.key}]: {json_path}") from exc
    if sidecar.get("variation") != spec.key:
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is stale: sidecar records "
            f"{sidecar.get('variation')!r}. Re-run `make render-variations ... FORCE=1`."
        )
    if sidecar.get("base_ref") != base_ref:
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is stale: sidecar records base_ref "
            f"{sidecar.get('base_ref')!r}. Re-run `make render-variations ... FORCE=1`."
        )
    if sidecar.get("axes") != spec.axes:
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is stale: sidecar axes do not match "
            f"{spec.axes!r}. Re-run `make render-variations ... FORCE=1`."
        )
    if sidecar.get("base_sha256") != file_sha256(base_png):
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is stale: base view changed. "
            "Re-run `make render-variations ... FORCE=1`."
        )
    if sidecar.get("image_sha256") != file_sha256(png_path):
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is stale: variant image changed on disk. "
            "Re-run `make render-variations ... FORCE=1`."
        )
    qa = sidecar.get("qa") if isinstance(sidecar.get("qa"), dict) else {}
    status = qa.get("status")
    if status not in accept_statuses:
        raise MissingRefAsset(
            f"Variant {spec.key!r} for {base_ref} is not usable "
            f"(QA status {status!r}: {qa.get('summary', '')})."
        )
    return png_path, sidecar


def _axis_lines(spec: VariationSpec) -> str:
    labels = {
        "season": "season",
        "weather": "weather",
        "time": "time of day",
        "density": "background density",
        "damage": "damage state",
    }
    return "\n".join(f"- {labels[axis]}: {value}" for axis, value in spec.axes.items())


def _damage_rule(spec: VariationSpec) -> str:
    return f"{DAMAGE_RULE} " if "damage" in spec.axes else ""


def variation_instruction(spec: VariationSpec) -> str:
    """The edit prompt. The source picture shows the place: its description would name the old light and ground."""
    relight = ("The source picture's own light and weather go, its sun and cast shadows too, unless the change asks for them. "
               if spec.axes.keys() & {"time", "weather"} else "Keep the light as it is. ")
    people = ("Background people are anonymous passers-by of the place, never the subject. "
              if "density" in spec.axes else "Add no people or vehicles. ")
    return (
        "Edit this picture of a place: the same place from the same camera, with ONLY this changed:\n"
        f"{_axis_lines(spec)}\n"
        "Show the change on every surface it touches: ground, ledges, roofs, awnings, furniture. "
        f"{relight}{people}{_damage_rule(spec)}\n"
        "Keep the architecture and geometry exactly: camera position, framing, perspective and scale; every "
        "building, wall, door, window, landmark and piece of furniture in its place, size and own colour. Add or remove nothing built, no new signs or lettering."
    )


def _variant_lock(png_path: Path) -> threading.Lock:
    key = str(Path(png_path).resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _write_failed_sidecar(json_path: Path, base_ref: str, spec: VariationSpec,
                          base_hash: str, error: str) -> dict:
    sidecar = {
        "base_ref": base_ref,
        "variation": spec.key,
        "axes": spec.axes,
        "base_sha256": base_hash,
        "image_sha256": "",
        "qa": {"status": QA_STATUS_FAILED, "summary": error[:1000]},
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(json_path, json.dumps(sidecar, ensure_ascii=False, indent=2))
    return sidecar


def qa_variant(llm, variant_png: Path, base_png: Path, spec: VariationSpec) -> dict:
    """Judge a variant against the base view and the requested axes."""
    prompt = (
        "You are checking a generated location-view variant against its base view.\n"
        f"Requested variation: {spec.key} ({spec.axes}).\n"
        "Image 1 is the BASE view. Image 2 is the VARIANT.\n"
        "Pass ONLY when: architecture, geometry, landmarks and camera match the base; "
        "the requested variation is visibly present; no structural openings or landmarks were "
        "added or removed; no named characters were introduced; the light fits any requested time and weather. "
        f"{_damage_rule(spec)}Fail on any other structural change.\n"
        "Return JSON: passed (bool), summary (one sentence)."
    )
    contents = []
    opened = []
    try:
        for label, path in (("BASE", base_png), ("VARIANT", variant_png)):
            contents.append(f"# {label} VIEW\n")
            try:
                img = Image.open(path)
                opened.append(img)
                contents.append(img)
            except Exception as exc:
                logger.warning(f"⚠️  Variant QA could not decode {label} image {path}: {exc}")
                contents.append(f"# {label} IMAGE PATH: {path}\n")
        raw = llm.analyze_image(image=contents, prompt=prompt, schema=VARIANT_QA_SCHEMA)
        if isinstance(raw, list):
            raw = raw[0] if raw and isinstance(raw[0], dict) else {}
        if not isinstance(raw, dict):
            raw = {}
        return {"passed": bool(raw.get("passed")), "summary": str(raw.get("summary") or "")}
    except Exception as exc:
        return {"passed": False, "summary": f"Variant QA failed: {exc}"}
    finally:
        for img in opened:
            img.close()


def generate_variant(
    ref_dir: Path,
    base_ref: str,
    spec: VariationSpec,
    llm,
    *,
    aspect_ratio: str | None = None,
    image_size: str = "2K",
    force: bool = False,
    qa_llm=None,
) -> dict:
    """Generate (or validate and skip) one variant asset; returns its sidecar."""

    base_png = base_png_path(ref_dir, base_ref)
    png_path, json_path = variant_paths(ref_dir, base_ref, spec)
    with _variant_lock(png_path):
        if not base_png.exists():
            raise MissingRefAsset(f"Base view PNG missing for {base_ref}: {base_png}")
        if not force:
            try:
                _, sidecar = resolve_variant_asset(ref_dir, base_ref, spec)
                logger.info(f"  ⏭  Variant up to date: {base_ref} [{spec.key}]")
                return sidecar
            except MissingRefAsset:
                pass
        base_hash = file_sha256(base_png)
        png_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_png = png_path.with_name(f".{png_path.name}.tmp.png")
        try:
            edit_image(
                output_path=str(tmp_png),
                instruction=variation_instruction(spec),
                source_images=[str(base_png)],
                llm=llm,
                aspect_ratio=aspect_ratio or "16:9",
                image_size=image_size,
            )
            if not tmp_png.exists():
                raise RuntimeError("image edit produced no file")
            tmp_png.replace(png_path)
        except Exception as exc:
            tmp_png.unlink(missing_ok=True)
            _write_failed_sidecar(json_path, base_ref, spec, base_hash, str(exc))
            raise RefResolutionError(
                f"Variant generation failed for {base_ref} [{spec.key}]: {exc}"
            ) from exc
        image_hash = file_sha256(png_path)
        qa = {"status": QA_STATUS_GENERATED, "summary": "not judged"}
        if qa_llm is not None:
            verdict = qa_variant(qa_llm, png_path, base_png, spec)
            qa = {
                "status": QA_STATUS_PASSED if verdict.get("passed") else QA_STATUS_FAILED,
                "summary": verdict.get("summary", ""),
            }
        sidecar = {
            "base_ref": base_ref,
            "variation": spec.key,
            "axes": spec.axes,
            "base_sha256": base_hash,
            "image_sha256": image_hash,
            "qa": qa,
            "generator": {"aspect_ratio": aspect_ratio or "16:9", "image_size": image_size},
        }
        atomic_write(json_path, json.dumps(sidecar, ensure_ascii=False, indent=2))
        return sidecar
