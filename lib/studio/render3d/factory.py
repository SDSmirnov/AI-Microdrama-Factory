"""Render engine selection: AI_RENDER3D=blender (default) | pyvista | auto (pyvista when installed, else blender)."""
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Protocol

from lib.studio.render3d.engines.blender import BlenderEngine
from lib.studio.render3d.engines.pyvista import PyVistaEngine
from lib.studio.render3d.scene import Scene

logger = logging.getLogger(__name__)


class Engine(Protocol):
    name: str

    def available(self) -> bool: ...

    def render(self, jobs: list[tuple[Scene, Path]]) -> None: ...


ENGINES = ('blender', 'pyvista', 'auto')


class _SceneJsonExport:
    """Writes <path>.scene.json beside each rendered PNG so the web viewer can show the same geometry in Three.js."""

    def __init__(self, inner: Engine):
        self._inner = inner
        self.name = inner.name

    def available(self) -> bool:
        return self._inner.available()

    def render(self, jobs: list[tuple[Scene, Path]]) -> None:
        for scene, out in jobs:
            if scene.view is None:
                continue
            try:
                Path(out).with_suffix('.scene.json').write_text(
                    json.dumps(scene.to_dict(), separators=(',', ':')), encoding='utf-8')
            except OSError as e:  # a viewer sidecar must never fail the render
                logger.warning("scene.json export failed for %s: %s", out, e)
        self._inner.render(jobs)


def commit_sidecar(staged_png: Path, final_png: Path) -> None:
    """Move the .scene.json beside a staged PNG next to the committed one (renderers stage in a temp dir)."""
    src = Path(staged_png).with_suffix('.scene.json')
    if src.exists():
        try:
            shutil.move(src, Path(final_png).with_suffix('.scene.json'))
        except OSError as e:
            logger.warning("scene.json commit failed for %s: %s", final_png, e)


def get_engine(name: str | None = None, blender_cmd: str = 'blender') -> Engine:
    name = (name or os.getenv('AI_RENDER3D') or 'blender').strip().lower()
    if name not in ENGINES:
        raise ValueError(f'unknown render engine {name!r}; choose from {list(ENGINES)}')
    if name == 'pyvista' or (name == 'auto' and PyVistaEngine().available()):
        return _SceneJsonExport(PyVistaEngine())
    return _SceneJsonExport(BlenderEngine(blender_cmd))
