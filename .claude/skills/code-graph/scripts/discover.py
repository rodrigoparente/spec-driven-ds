"""Safe file discovery, pruning, deduplication, and Jupytext pairing."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from model import DiscoveredFile

PRUNED_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist"})
TEST_DIR_NAMES = frozenset({"tests", "test"})


def _skip_entry(name: str, is_dir: bool, include_tests: bool) -> bool:
    if is_dir:
        return (
            (name.startswith(".") and name not in {".", ".."})
            or name in PRUNED_DIRS
            or name.endswith(".egg-info")
            or (not include_tests and name in TEST_DIR_NAMES)
        )
    return (
        name.lower() == ".env"
        or name.lower().startswith(".env.")
        or (
            not include_tests
            and (name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py"))
        )
    )


def _has_dotdir(path: Path, base: Path) -> bool:
    try:
        rel = path.relative_to(base)
    except ValueError:
        return False
    parts = rel.parts[:-1] if path.is_file() or not path.is_dir() else rel.parts
    return any(p.startswith(".") and p not in {".", ".."} for p in parts)


def is_agent_config_blocked(path: Path, cwd: Path, root: Path) -> bool:
    """Block paths inside dot-directory trees (e.g. .claude/, .agents/, .cursor/, .git/)."""
    norm_p = Path(os.path.abspath(path if path.is_absolute() else (cwd / path)))
    ssh_dir = (Path.home() / ".ssh").resolve()
    if norm_p == ssh_dir or ssh_dir in norm_p.parents:
        return True
    return _has_dotdir(norm_p, Path(os.path.abspath(cwd))) or _has_dotdir(
        norm_p, Path(os.path.abspath(root))
    )


def _rel_posix(abs_path: Path, root: Path, cwd: Path) -> str:
    for base in (root, cwd):
        try:
            return abs_path.relative_to(base).as_posix()
        except ValueError:
            continue
    return abs_path.as_posix()


def _matches_exclude(rel_posix: str, exclude_globs: list[str]) -> bool:
    if not exclude_globs:
        return False
    p = PurePosixPath(rel_posix)
    for cand in (p, *p.parents):
        if str(cand) not in {".", ""} and any(cand.match(g) for g in exclude_globs):
            return True
    return False


def _is_jupytext_py(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for idx, line in enumerate(fh):
                if idx >= 60:
                    break
                s = line.strip()
                if s.startswith("# %%") or s.startswith("# COMMAND ----------") or "jupytext:" in s:
                    return True
    except OSError:
        pass
    return False


def _dedupe_jupytext_pairs(files: list[DiscoveredFile]) -> list[DiscoveredFile]:
    py_jupytext = {f.rel_path for f in files if f.ext == ".py" and _is_jupytext_py(f.abs_path)}
    if not py_jupytext:
        return files
    drop = {
        f.rel_path
        for f in files
        if f.ext == ".ipynb"
        and (
            str(PurePosixPath(f.rel_path).with_suffix(".py")) in py_jupytext
            or str(PurePosixPath(f.rel_path).parent / "py" / f"{PurePosixPath(f.rel_path).stem}.py")
            in py_jupytext
        )
    }
    return [f for f in files if f.rel_path not in drop]


def _walk_directory(
    start_dir: Path,
    root: Path,
    cwd: Path,
    exclude_globs: list[str],
    include_tests: bool,
    exts: frozenset[str],
    out: list[DiscoveredFile],
    *,
    is_root: bool = False,
) -> None:
    if not is_root and (
        (not include_tests and start_dir.name in TEST_DIR_NAMES)
        or _matches_exclude(_rel_posix(start_dir, root, cwd), exclude_globs)
    ):
        return
    for dirpath, dirnames, filenames in os.walk(start_dir, followlinks=False):
        cur = Path(dirpath)
        dirnames[:] = [
            d
            for d in sorted(dirnames)
            if not (cur / d).is_symlink()
            and not _skip_entry(d, True, include_tests)
            and not _matches_exclude(_rel_posix(cur / d, root, cwd), exclude_globs)
        ]
        for fname in sorted(filenames):
            fp = cur / fname
            if fp.suffix not in exts or _skip_entry(fname, False, include_tests):
                continue
            rel = _rel_posix(fp, root, cwd)
            if not _matches_exclude(rel, exclude_globs):
                out.append(DiscoveredFile(fp, rel, False, fp.suffix))


def discover_files(
    targets: list[str],
    root: Path,
    cwd: Path,
    exclude_globs: list[str],
    include_tests: bool,
    no_notebooks: bool,
) -> list[DiscoveredFile]:
    """Validate targets and return deduplicated, deterministically sorted source files."""
    abs_root, abs_cwd = Path(os.path.abspath(root)), Path(os.path.abspath(cwd))
    exts = frozenset({".py"}) if no_notebooks else frozenset({".py", ".ipynb"})
    if not targets:
        if not abs_root.exists():
            raise FileNotFoundError(f"Root path does not exist: {abs_root}")
        raw_paths = [abs_root]
    else:
        raw_paths = [Path(os.path.abspath(abs_cwd / t)) for t in targets]
        for raw, p in zip(targets, raw_paths, strict=True):
            if not p.exists():
                raise FileNotFoundError(f"Target path does not exist: {raw}")

    candidates: list[DiscoveredFile] = []
    for p in raw_paths:
        if is_agent_config_blocked(p, abs_cwd, abs_root):
            continue
        if p.is_file() and not _skip_entry(p.name, False, True) and p.suffix in exts:
            candidates.append(DiscoveredFile(p, _rel_posix(p, abs_root, abs_cwd), True, p.suffix))
        elif p.is_dir() and not (p.is_symlink() and targets):
            _walk_directory(
                p,
                abs_root,
                abs_cwd,
                exclude_globs,
                include_tests,
                exts,
                candidates,
                is_root=(not targets and p == abs_root),
            )

    deduped: dict[Path, DiscoveredFile] = {}
    for item in candidates:
        res = item.abs_path.resolve()
        prev = deduped.get(res)
        if prev is None:
            deduped[res] = item
        else:
            best = min(prev.rel_path, item.rel_path)
            w = item if best == item.rel_path else prev
            deduped[res] = DiscoveredFile(w.abs_path, best, prev.explicit or item.explicit, w.ext)
    return _dedupe_jupytext_pairs(sorted(deduped.values(), key=lambda d: d.rel_path))
