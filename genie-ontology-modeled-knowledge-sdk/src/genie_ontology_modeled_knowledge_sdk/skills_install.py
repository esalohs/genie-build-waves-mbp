"""Install the SDK skills as Genie Code user skills (friction item 16).

Genie Code sessions load skills from ``/Users/<user>/.assistant/skills/<name>/SKILL.md`` (user
skills), ``/Workspace/.assistant/skills/`` (workspace skills, admins) or folders registered by
hand in the Genie Code UI. They do not load Unity Catalog skills. Build sessions run as the build
job's run-as identity, so installing the skills into that identity's ``.assistant/skills/``
folder makes them load by name, with no UI step and no SDK checkout.

Each installed skill folder gets an ``SDK_VERSION`` marker file. A folder of the same name
without the marker is someone else's skill and is never overwritten unless ``force``.

* ``skills_source() -> Path``: the skills shipped in the wheel (``_skills/``), or ``skills/`` in a checkout.
* ``list_skills(src) -> list[Skill]``: skill folders whose ``SKILL.md`` ``name`` matches the folder.
* ``install(ws, user, version, ...) -> dict``: copy them to the user's skills folder.
* ``skills_problems(ws, user, version) -> list[str]``: what is missing or at another version.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MARKER = "SDK_VERSION"
_NAME_RE = re.compile(r"(?m)^name:[ \t]*['\"]?([^'\"\n]+?)['\"]?[ \t]*$")
_SKIP = {"__pycache__", ".ipynb_checkpoints"}


@dataclass(frozen=True)
class Skill:
    name: str
    folder: Path
    files: tuple[Path, ...]  # relative to folder


def skills_source() -> Path:
    """The skills shipped in the wheel, or ``skills/`` next to ``src/`` in an SDK checkout."""
    here = Path(__file__).resolve().parent
    packaged = here / "_skills"
    if packaged.is_dir():
        return packaged
    checkout = here.parents[1] / "skills"
    if checkout.is_dir():
        return checkout
    raise FileNotFoundError("no SDK skills found: the installed wheel has no _skills/ folder (rebuild it)")


def list_skills(src: str | Path | None = None) -> list[Skill]:
    root = Path(src) if src else skills_source()
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in _SKIP):
        md = d / "SKILL.md"
        if not md.is_file():
            continue
        m = _NAME_RE.search(md.read_text(encoding="utf-8").split("\n---", 1)[0])
        if not m or m.group(1).strip() != d.name:
            raise ValueError(f"{md}: frontmatter name must equal the folder name '{d.name}' (Genie Code loads skills by name)")
        files = tuple(
            sorted(f.relative_to(d) for f in d.rglob("*") if f.is_file() and not (set(f.relative_to(d).parts) & _SKIP) and f.name != MARKER)
        )
        out.append(Skill(d.name, d, files))
    if not out:
        raise FileNotFoundError(f"no skills (folders with SKILL.md) under {root}")
    return out


def user_skills_dir(user: str) -> str:
    """Workspace path of a user's (or service principal's) Genie Code skills folder."""
    if not user or "/" in user:
        raise ValueError(f"invalid user name {user!r}")
    return f"/Users/{user}/.assistant/skills"


def _not_found(e: Exception) -> bool:
    return type(e).__name__ in ("NotFound", "ResourceDoesNotExist") or "doesn't exist" in str(e) or "RESOURCE_DOES_NOT_EXIST" in str(e)


def installed_version(ws: Any, user: str, name: str) -> str | None:
    """``SDK_VERSION`` of an installed skill; ``""`` if the folder exists without a marker; ``None`` if absent."""
    folder = f"{user_skills_dir(user)}/{name}"
    try:
        ws.workspace.get_status(folder)
    except Exception as e:  # noqa: BLE001
        if _not_found(e):
            return None
        raise
    try:
        return ws.workspace.download(f"{folder}/{MARKER}").read().decode("utf-8").strip()
    except Exception as e:  # noqa: BLE001
        if _not_found(e):
            return ""
        raise


def plan_install(ws: Any, user: str, version: str, src: str | Path | None = None, force: bool = False) -> list[dict[str, Any]]:
    plan = []
    for s in list_skills(src):
        current = installed_version(ws, user, s.name)
        if current is None:
            action = "install"
        elif current == "":
            action = "replace (force)" if force else "conflict"
        elif current == version and not force:
            action = "unchanged"
        else:
            action = "update"
        plan.append({"skill": s.name, "path": f"{user_skills_dir(user)}/{s.name}", "installed": current,
                     "action": action, "files": len(s.files)})
    return plan


def install(
    ws: Any, user: str, version: str, src: str | Path | None = None, *, force: bool = False, dry_run: bool = False
) -> dict[str, Any]:
    """Copy each SDK skill to ``/Users/<user>/.assistant/skills/<name>/`` with an ``SDK_VERSION`` marker.

    A folder of the same name without a marker is reported as a conflict and left alone unless
    ``force``. Files are uploaded as plain files (``RAW``), so scripts are never turned into notebooks.
    """
    from databricks.sdk.service.workspace import ImportFormat

    skills = {s.name: s for s in list_skills(src)}
    plan = plan_install(ws, user, version, src, force=force)
    report = {"user": user, "version": version, "folder": user_skills_dir(user), "skills": plan,
              "conflicts": [p["skill"] for p in plan if p["action"] == "conflict"]}
    if dry_run or report["conflicts"]:
        return report
    for p in plan:
        if p["action"] == "unchanged":
            continue
        s = skills[p["skill"]]
        folder = p["path"]
        try:
            ws.workspace.delete(folder, recursive=True)  # drop files removed in this version
        except Exception as e:  # noqa: BLE001
            if not _not_found(e):
                raise
        ws.workspace.mkdirs(folder)
        for rel in s.files:
            target = f"{folder}/{rel.as_posix()}"
            if len(rel.parts) > 1:
                ws.workspace.mkdirs(target.rsplit("/", 1)[0])
            ws.workspace.upload(target, io.BytesIO((s.folder / rel).read_bytes()), format=ImportFormat.RAW, overwrite=True)
        ws.workspace.upload(f"{folder}/{MARKER}", io.BytesIO((version + "\n").encode("utf-8")), format=ImportFormat.RAW, overwrite=True)
    return report


def skills_problems(ws: Any, user: str, version: str, src: str | Path | None = None) -> list[str]:
    """Why build sessions running as ``user`` would not load the SDK skills at ``version`` (empty = fine)."""
    out = []
    for s in list_skills(src):
        current = installed_version(ws, user, s.name)
        where = f"{user_skills_dir(user)}/{s.name}"
        if current is None:
            out.append(f"{s.name}: not installed in {where}")
        elif current == "":
            out.append(f"{s.name}: {where} exists but was not installed by the SDK (no {MARKER})")
        elif current != version:
            out.append(f"{s.name}: installed at SDK {current}, the project needs {version}")
    return out
