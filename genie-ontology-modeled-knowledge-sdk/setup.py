"""Build hook: ship the SDK skills and project templates inside the wheel.

All metadata is in pyproject.toml. This only copies, into the built package:

* ``skills/`` as ``genie_ontology_modeled_knowledge_sdk/_skills/``, so ``wtw-agentic-de install-skills``
  works from the installed wheel with no SDK checkout (friction item 16);
* ``templates/`` as ``genie_ontology_modeled_knowledge_sdk/_bundled/templates/``, so
  ``wtw-agentic-de scaffold`` works from the installed wheel (``_bundled`` is used as the SDK root);
* the sibling ``genie-build-waves/`` bundle (its ``VERSION.txt`` is the pinned release) as
  ``genie_ontology_modeled_knowledge_sdk/_bundled/genie_build_waves/``, so ``wtw-agentic-de deploy``
  deploys a project's build instance with no genie-build-waves checkout. The build fails without it,
  so a release never ships without the bundle (``WTW_GENIE_BUILD_WAVES_SRC`` points elsewhere).
"""

import os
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
# What a genie-build-waves instance deploy needs (tests, docs and examples stay out).
GBW_DST = "_bundled/genie_build_waves"
GBW_PARTS = ("databricks.yml", "VERSION.txt", "README.md", ".gitignore", "resources", "src", "scripts")


def genie_build_waves_src() -> Path:
    return Path(os.environ.get("WTW_GENIE_BUILD_WAVES_SRC") or ROOT.parent / "genie-build-waves")


class BuildPyWithSkills(build_py):
    def run(self):
        super().run()
        pkg = Path(self.build_lib) / PKG
        for src_name, dst_name in COPIES:
            src = ROOT / src_name
            if not src.is_dir():
                continue
            dst = pkg / dst_name
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, ignore=IGNORE)
        gbw = genie_build_waves_src()
        missing = [p for p in GBW_PARTS if p != ".gitignore" and not (gbw / p).exists()]
        if missing:
            raise SystemExit(f"genie-build-waves bundle not found at {gbw} (missing {', '.join(missing)}): "
                             "build from the repo checkout, or set WTW_GENIE_BUILD_WAVES_SRC")
        dst = pkg / GBW_DST
        shutil.rmtree(dst, ignore_errors=True)
        dst.mkdir(parents=True)
        for part in GBW_PARTS:
            src = gbw / part
            if src.is_dir():
                shutil.copytree(src, dst / part, ignore=IGNORE)
            elif src.is_file():
                shutil.copy2(src, dst / part)


setup(cmdclass={"build_py": BuildPyWithSkills})
