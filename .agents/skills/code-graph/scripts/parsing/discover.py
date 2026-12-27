"""Safe source discovery: pruning, exclusion globs, deduplication, Jupytext pairing."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from core.model import DiscoveredFile

PRUNED_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist"})
TEST_DIR_NAMES = frozenset({"tests", "test"})
BLOCKED_DOT_DIRS = frozenset({".agents", ".claude", ".git", ".venv", ".ssh"})
_JUPYTEXT_RE = re.compile(r"^\s*#\s*(?:%%|COMMAND ----------)")


def _is_env_file(name: str) -> bool:
    low = name.lower()
    return low.startswith(".env") and low not in {".env.example", ".env.template"}


def _is_test_file(name: str) -> bool:
    return name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py")


def _has_dot_component(path: Path, base: Path) -> bool:
    try:
        parts = path.relative_to(base).parts
    except ValueError:
        return False
    if not path.is_dir():
        parts = parts[:-1]  # a dot-prefixed *file* name is fine; dot directories are not
    return any(p.startswith(".") and p not in {".", ".."} for p in parts)


def is_blocked(path: Path, cwd: Path, root: Path) -> bool:
    """Never read `~/.ssh` (even via symlink) or anything under `.env*` / dot-directories."""
    try:
        resolved = path.resolve()
        ssh_dir = (Path.home() / ".ssh").resolve()
        if resolved.is_relative_to(ssh_dir):
            return True
    except RuntimeError:
        return True
    for candidate in (path, resolved):
        is_dir = candidate.is_dir()
        dir_parts = candidate.parts if is_dir else candidate.parts[:-1]
        if any(p in BLOCKED_DOT_DIRS or _is_env_file(p) for p in dir_parts):
            return True
        if not is_dir and _is_env_file(candidate.name):
            return True
    return _has_dot_component(path, cwd) or _has_dot_component(path, root)


@dataclass(frozen=True)
class _Scan:
    root: Path
    cwd: Path
    excludes: tuple[str, ...]
    include_tests: bool
    exts: frozenset[str]

    def rel(self, path: Path) -> str:
        for base in (self.root, self.cwd):
            try:
                return path.relative_to(base).as_posix()
            except ValueError:
                continue
        return path.as_posix()

    def excluded(self, path: Path) -> bool:
        if not self.excludes:
            return False
        p = PurePosixPath(self.rel(path))
        return any(
            str(cand) not in {".", ""} and any(cand.match(g) for g in self.excludes)
            for cand in (p, *p.parents)
        )

    def keep_dir(self, path: Path) -> bool:
        name = path.name
        return not (
            path.is_symlink()
            or name.startswith(".")
            or name in PRUNED_DIRS
            or name.endswith(".egg-info")
            or (not self.include_tests and name in TEST_DIR_NAMES)
            or self.excluded(path)
        )

    def keep_file(self, path: Path) -> bool:
        name = path.name
        return (
            path.suffix in self.exts
            and not _is_env_file(name)
            and not (not self.include_tests and _is_test_file(name))
            and not self.excluded(path)
        )

    def walk(self, start: Path, *, is_root: bool) -> Iterator[DiscoveredFile]:
        if not is_root and (
            (not self.include_tests and start.name in TEST_DIR_NAMES) or self.excluded(start)
        ):
            return
        for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
            cur = Path(dirpath)
            dirnames[:] = [d for d in sorted(dirnames) if self.keep_dir(cur / d)]
            for fn in sorted(filenames):
                if self.keep_file(fp := cur / fn):
                    yield DiscoveredFile(fp, self.rel(fp), False)


def _is_jupytext_py(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for idx, line in enumerate(fh):
                if idx >= 60:
                    break
                if _JUPYTEXT_RE.match(line) or "jupytext:" in line.strip():
                    return True
    except OSError:
        pass
    return False


def _drop_jupytext_pairs(files: list[DiscoveredFile]) -> list[DiscoveredFile]:
    """Drop `x.ipynb` when its paired `x.py` or `py/x.py` percent script is also present."""
    paired = {f.rel_path for f in files if f.ext == ".py" and _is_jupytext_py(f.abs_path)}
    if not paired:
        return files

    def is_pair(f: DiscoveredFile) -> bool:
        p = PurePosixPath(f.rel_path)
        if str(p.with_suffix(".py")) in paired or str(p.parent / "py" / f"{p.stem}.py") in paired:
            return True
        # Also match `notebooks/<sub...>/<name>.ipynb` <-> `notebooks/py/<sub...>/<name>.py`.
        return any(
            str(PurePosixPath(*p.parts[:i], "py", *p.parts[i:]).with_suffix(".py")) in paired
            for i in range(1, len(p.parts))
        )

    return [f for f in files if not (f.ext == ".ipynb" and is_pair(f))]


def discover_files(
    targets: list[str],
    root: Path,
    cwd: Path,
    exclude_globs: list[str],
    include_tests: bool,
    no_notebooks: bool,
) -> list[DiscoveredFile]:
    """Validate targets and return deduplicated, deterministically sorted source files.

    Explicit file targets bypass `--exclude` and test filters, but never the
    dot-directory / `.env` / `~/.ssh` safety blocks.
    """
    abs_root = Path(os.path.abspath(root))
    abs_cwd = Path(os.path.abspath(cwd))
    scan = _Scan(
        abs_root,
        abs_cwd,
        tuple(exclude_globs),
        include_tests,
        frozenset({".py"} if no_notebooks else {".py", ".ipynb"}),
    )
    paths = [Path(os.path.abspath(abs_cwd / t)) for t in targets] or [abs_root]
    for raw, p in zip(targets or [str(abs_root)], paths, strict=True):
        if not p.exists():
            raise FileNotFoundError(f"Path does not exist: {raw}")

    found: list[DiscoveredFile] = []
    for p in paths:
        if is_blocked(p, abs_cwd, abs_root):
            continue
        if p.is_file():
            if p.suffix in scan.exts and not _is_env_file(p.name):
                found.append(DiscoveredFile(p, scan.rel(p), True))
        elif p.is_dir() and not (p.is_symlink() and targets):
            found.extend(scan.walk(p, is_root=not targets))

    by_real_path: dict[Path, DiscoveredFile] = {}
    for item in found:
        key = item.abs_path.resolve()
        if (prev := by_real_path.get(key)) is None:
            by_real_path[key] = item
        else:
            best = min(prev, item, key=lambda d: (len(d.rel_path), d.rel_path))
            by_real_path[key] = replace(best, explicit=prev.explicit or item.explicit)
    return _drop_jupytext_pairs(sorted(by_real_path.values(), key=lambda d: d.rel_path))
