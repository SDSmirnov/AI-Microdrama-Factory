"""Per scene: blocking sketches, background views and static renders as three grids side by side, a row per panel."""
import logging
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from lib.core.project import Project
from lib.studio.blocking import parse_aspect

logger = logging.getLogger(__name__)

ROW_H, CAP, GUTTER = 560, 36, 40


def _shape(cells: list, default: float) -> float:
    """The widest image's width / height, so a widened blocking sketch shows whole, not only its frame band."""
    ratios = []
    for path, _ in cells:
        if path and path.exists():
            with Image.open(path) as img:
                ratios.append(img.width / img.height)
    return max(ratios, default=default)


def _cell(path: Path | None, w: int, h: int) -> Image.Image:
    if not (path and path.exists()):
        return Image.new('RGB', (w, h), (225, 225, 225))
    with Image.open(path) as src:
        scale = min(w / src.width, h / src.height)  # fit, never crop: a sketch's dimmed sides are the point
        img = src.convert('RGB').resize((max(1, round(src.width * scale)), max(1, round(src.height * scale))))
    cell = Image.new('RGB', (w, h), 'white')
    cell.paste(img, ((w - img.width) // 2, (h - img.height) // 2))
    return cell


def compose(grids: list[list], ratios: list[float], cols: int | None = None, row_h: int = ROW_H) -> Image.Image:
    """Grids of (path, caption) side by side, `cols` cells wide (None: 2 for 4 or 6 panels, else 3); cell k of every
    grid shares a row."""
    widths = [round(row_h * r) for r in ratios]
    cols = cols or (2 if max(map(len, grids)) in (4, 6) else 3)
    rows = math.ceil(max(map(len, grids)) / cols)
    sheet = Image.new('RGB', (cols * sum(widths) + GUTTER * (len(grids) - 1), rows * (row_h + CAP)), 'white')
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=20)
    x0 = 0
    for cells, cw in zip(grids, widths):
        for k, (path, caption) in enumerate(cells):
            x, y = x0 + k % cols * cw, k // cols * (row_h + CAP)
            sheet.paste(_cell(path, cw, row_h), (x, y + CAP))
            draw.text((x + 8, y + 8), caption, fill='black', font=font)
            draw.rectangle([x, y, x + cw - 1, y + CAP + row_h - 1], outline='black', width=2)
        x0 += cols * cw + GUTTER
    return sheet


def build_sheets(project: Project, scenes: list[dict], aspect: str, blender_cmd: str = 'blender') -> list[Path]:
    from lib.studio.blocking_sketch import render_blockings, scene_blockings  # blocking_sketch imports artist
    found = scene_blockings(scenes, project.character_info.get, aspect, images=project.character_images)
    try:
        rendered = render_blockings([b for *_, b in found], project.ref_dir, blender_cmd)
    except RuntimeError as exc:
        logger.warning(f'  ⚠️  Sketches not rendered: {exc}')
        rendered = {}
    sketch = {(sid, pid): rendered.get(b) for sid, pid, b in found}
    panel_ratio = (lambda w, h: w / h)(*parse_aspect(aspect))
    written = []
    for scene in scenes:
        sid, sketches, views, renders = scene['scene_id'], [], [], []
        for p in scene.get('panels', []):
            idx, ref = p['panel_index'], (p.get('location_references') or [''])[0]
            tag = f"P{idx} {(p.get('drama_requirements') or {}).get('shot_scale', '')}"
            view = project.character_images.get(ref)
            sketches.append((sketch.get((sid, idx)), tag))
            views.append((Path(view) if view else None, f"{tag}  {ref.rsplit('-View-', 1)[-1]}"))
            renders.append((project.panels_dir / f'{sid:03d}_{idx:02d}_static.png', tag))
        out = project.output_dir / f'scene_{sid:03d}_sketch_background_render.png'
        compose([sketches, views, renders],
                [_shape(sketches, panel_ratio), _shape(views, 16 / 9), _shape(renders, panel_ratio)]).save(out)
        written.append(out)
    return written
