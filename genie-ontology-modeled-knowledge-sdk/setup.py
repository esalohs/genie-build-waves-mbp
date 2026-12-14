"""Build hook: ship the SDK skills inside the wheel (friction item 16).

All metadata is in pyproject.toml. This only copies ``skills/`` into the built package as
``genie_ontology_modeled_knowledge_sdk/_skills/``, so ``wtw-agentic-de install-skills`` works from
the installed wheel with no SDK checkout.
"""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildPyWithSkills(build_py):
    def run(self):
        super().run()
        src = Path(__file__).resolve().parent / "skills"
        if not src.is_dir():
            return
        dst = Path(self.build_lib) / "genie_ontology_modeled_knowledge_sdk" / "_skills"
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".ipynb_checkpoints"))


setup(cmdclass={"build_py": BuildPyWithSkills})
