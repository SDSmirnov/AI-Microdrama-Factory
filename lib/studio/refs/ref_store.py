"""Loads the project's ref cards and PNG paths from ref_thriller/."""
import json
import logging

from lib.core.project import Project
from lib.core.utils import ref_jsons

logger = logging.getLogger(__name__)


def load_character_refs(project: Project):
    """Populate project.character_images and project.character_info from ref_dir."""
    ref_dir = project.ref_dir
    for json_path in ref_jsons(ref_dir):
        try:
            char = json.loads(json_path.read_text(encoding='utf-8'))
            name = char.get('name', '')
            if not name:
                continue
            project.character_info[name] = char
            png_path = json_path.with_suffix('.png')
            if png_path.exists():
                project.character_images[name] = str(png_path)
        except Exception as e:
            logger.warning(f"  ⚠️  Could not load {json_path}: {e}")

    have_png = len(project.character_images)
    total = len(project.character_info)
    logger.info(f"  📚 Character refs: {have_png} with PNG, {total - have_png} missing PNG")
