"""Build hook: ship the SDK skills and project templates inside the wheel.

All metadata is in pyproject.toml. This only copies, into the built package:

* ``skills/`` as ``genie_ontology_modeled_knowledge_sdk/_skills/``, so ``wtw-agentic-de install-skills``
  works from the installed wheel with no SDK checkout (friction item 16);
* ``templates/`` as ``genie_ontology_modeled_knowledge_sdk/_bundled/templates/``, so
  ``wtw-agentic-de scaffold`` works from the installed wheel (``_bundled`` is used as the SDK root).
"""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


ROOT = Path(__file__).resolve().parent
PKG = "genie_ontology_modeled_knowledge_sdk"
# Source folder -> folder inside the package. Dotfiles (.gitignore, .gitkeep) in templates are kept:
# scaffold writes them into projects.
COPIES = (("skills", "_skills"), ("templates", "_bundled/templates"))
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".ipynb_checkpoints", ".databricks")


class BuildPyWithSkills(build_py):
    def run(self):
        super().run()
        for src_name, dst_name in COPIES:
            src = ROOT / src_name
            if not src.is_dir():
                continue
            dst = Path(self.build_lib) / PKG / dst_name
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, ignore=IGNORE)


setup(cmdclass={"build_py": BuildPyWithSkills})
