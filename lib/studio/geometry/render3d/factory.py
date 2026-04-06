"""The render engine (PyVista) and the .scene.json sidecar written beside each PNG it renders."""
import json
import logging
import shutil
from pathlib import Path

from lib.studio.geometry.render3d.engines.pyvista import PyVistaEngine
from lib.studio.geometry.render3d.scene import Scene

logger = logging.getLogger(__name__)


class _SceneJsonExport:
    """Writes <path>.scene.json beside each rendered PNG so the web viewer can show the same geometry in Three.js."""

    def __init__(self, inner: PyVistaEngine):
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


def get_engine() -> _SceneJsonExport:
    return _SceneJsonExport(PyVistaEngine())
