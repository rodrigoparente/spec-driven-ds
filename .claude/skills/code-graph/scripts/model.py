"""Compose the full code-graph model and serialize JSON payload / Mermaid.

Pipeline:
    astparse.py  -> per-file AST facts
    resolve.py   -> cross-file symbols, calls, artifacts, file edges, graph helpers
    stepflow.py  -> per-entrypoint sequential stages & def-use dependencies
    model.py     -> compose, execution-order ranking, and serialize JSON / Mermaid
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import astparse
import resolve
import stepflow

_REQ_NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
_URL_CRED_RE = re.compile(r"(?:git\+)?(?:https?|ssh|ftp)://\S+", re.IGNORECASE)
_YAML_KEY_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:")
_ENV_KEY_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
_MAKE_TARGET_RE = re.compile(r"^([A-Za-z0-9_.-]+):")
_INI_SECTION_RE = re.compile(r"^\[([^\]]+)\]")
_SAFE_ENV_FILES = frozenset({".env.example", ".env.template"})
_SECRET_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx", ".jks", ".crt", ".der"})
_SECRET_TOKENS = (
    "secret",
    "credential",
    "token",
    "password",
    "private_key",
    "id_rsa",
    "id_ed25519",
)
_NO_KEY_EXTRACT = frozenset(
    {
        "uv.lock",
        "poetry.lock",
        "pipfile.lock",
        "package-lock.json",
        "dockerfile",
        ".python-version",
    }
)
_ROOT_CONFIG_ROLES = {
    "pyproject.toml": "project & tooling",
    "uv.lock": "lockfile",
    "poetry.lock": "lockfile",
    "pipfile": "dependencies",
    "pipfile.lock": "lockfile",
    "setup.py": "packaging",
    "setup.cfg": "packaging",
    ".python-version": "python version",
    "jupytext.toml": "notebook pairing",
    "ruff.toml": "linter & formatter",
    ".ruff.toml": "linter & formatter",
    "pytest.ini": "test runner",
    "mypy.ini": "type checker",
    "pyrightconfig.json": "type checker",
    "dockerfile": "container",
    "docker-compose.yml": "container",
    "docker-compose.yaml": "container",
    "compose.yml": "container",
    "compose.yaml": "container",
    "makefile": "tasks",
    ".pre-commit-config.yaml": "git hooks",
    ".env.example": "env template",
    ".env.template": "env template",
    "airflow.cfg": "airflow config",
    "params.yaml": "pipeline params",
    "params.yml": "pipeline params",
    "dvc.yaml": "pipeline params",
}
_CONFIG_SUBDIRS = ("config", "configs", "conf", "settings")
_APP_CONFIG_EXTS = frozenset({".yaml", ".yml", ".toml", ".json", ".ini", ".cfg"})
_DAG_ROOT_DIRS = ("dags", "pipelines", "workflows")
_DAG_JSON_TOKENS = ("config", "settings", "params", "dag", "variables")
_DAG_CATEGORY_TOKENS = ("dag", "airflow", "pipeline", "workflow")
_EXTRA_CODE_ROOTS = ("dags", "plugins", "include", "app", "lib", "pipelines", "workflows")


@dataclass
class CodeGraph:
    """Complete code-graph representation ready for HTML or Mermaid output."""

    root: str
    files: list[dict]
    nodes: list[dict]
    edges: list[dict]
    step_flows: list[dict]
    file_view: dict
    derived: dict
    unresolved: list[dict]
    parse_errors: list[dict]
    project_env: dict = field(default_factory=dict)


def _sanitize_spec(spec: str) -> str:
    return _URL_CRED_RE.sub("<url>", spec)


def _parse_req_spec(raw: str) -> tuple[str, str]:
    clean = _sanitize_spec(raw.split("#", 1)[0].strip())
    if not clean:
        return "", ""
    match = _REQ_NAME_RE.match(clean)
    if not match:
        return clean, ""
    name = match.group(1)
    return name, clean[len(name) :].strip()


def _add_req_items(items: object, group: str, source: str, out: list[dict]) -> None:
    if not isinstance(items, list):
        return
    for raw in items:
        if not isinstance(raw, str):
            continue
        name, spec = _parse_req_spec(raw)
        if name:
            out.append({"name": name, "spec": spec, "group": group, "source": source})


def _read_poetry_group(deps_tbl: object, group: str, out: list[dict]) -> None:
    if not isinstance(deps_tbl, dict):
        return
    for pkg, val in deps_tbl.items():
        if pkg == "python" or not isinstance(pkg, str):
            continue
        spec = (
            _sanitize_spec(val)
            if isinstance(val, str)
            else (_sanitize_spec(val.get("version", "")) if isinstance(val, dict) else "")
        )
        out.append({"name": pkg, "spec": spec, "group": group, "source": "pyproject.toml"})


def _read_pyproject_deps(path: Path) -> tuple[str, list[dict]]:
    if path.is_symlink() or not path.is_file():
        return "", []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return "", []

    proj = data.get("project") if isinstance(data.get("project"), dict) else {}
    raw_py = proj.get("requires-python", "")
    py_requires = raw_py if isinstance(raw_py, str) else ""
    out: list[dict] = []

    _add_req_items(proj.get("dependencies"), "dependencies", "pyproject.toml", out)
    opt = proj.get("optional-dependencies")
    if isinstance(opt, dict):
        for grp, grp_items in opt.items():
            _add_req_items(grp_items, str(grp), "pyproject.toml", out)

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for grp, grp_items in dep_groups.items():
            _add_req_items(grp_items, str(grp), "pyproject.toml", out)

    if not proj:
        tool = data.get("tool")
        poetry = tool.get("poetry") if isinstance(tool, dict) else None
        if isinstance(poetry, dict):
            _read_poetry_group(poetry.get("dependencies"), "dependencies", out)
            p_groups = poetry.get("group")
            if isinstance(p_groups, dict):
                for grp, grp_tbl in p_groups.items():
                    if isinstance(grp_tbl, dict):
                        _read_poetry_group(grp_tbl.get("dependencies"), str(grp), out)
    return py_requires, out


def _read_requirements_file(path: Path, rel_path: str) -> list[dict]:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            return []
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    stem = path.stem.lower()
    if stem.startswith(("requirements-", "requirements_")):
        group = stem.split("requirements", 1)[1].lstrip("-_") or "dependencies"
    elif stem != "requirements":
        group = stem
    else:
        group = "dependencies"
    out: list[dict] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        name, spec = _parse_req_spec(line)
        if name:
            out.append({"name": name, "spec": spec, "group": group, "source": rel_path})
    return out


def _collect_declared_deps(root: Path) -> tuple[str, list[dict]]:
    py_requires, items = _read_pyproject_deps(root / "pyproject.toml")
    req_files = sorted(root.glob("requirements*.txt"))
    req_dir = root / "requirements"
    if req_dir.is_dir() and not req_dir.is_symlink():
        req_files.extend(sorted(req_dir.glob("*.txt")))
    for req_path in req_files:
        rel = req_path.relative_to(root).as_posix()
        items.extend(_read_requirements_file(req_path, rel))

    dedup: dict[tuple[str, str, str], dict] = {}
    for item in items:
        key = (item["name"].lower(), item["group"], item["source"])
        dedup.setdefault(key, item)
    ordered = sorted(
        dedup.values(),
        key=lambda x: (0 if x["group"] == "dependencies" else 1, x["group"], x["name"].lower()),
    )
    return py_requires, ordered


def _internal_module_roots(resolved: resolve.ResolvedProject, root: Path) -> set[str]:
    roots: set[str] = {"src", *resolved.internal_roots}
    for finfo in resolved.file_infos:
        if finfo.module:
            roots.add(finfo.module.split(".")[0])
        if finfo.short_module:
            roots.add(finfo.short_module.split(".")[0])

    base_dirs = [root, root / "src", *(root / sub for sub in _EXTRA_CODE_ROOTS)]
    for base_dir in base_dirs:
        if not base_dir.is_dir() or base_dir.is_symlink():
            continue
        for item in base_dir.iterdir():
            if (
                item.is_symlink()
                or item.name.startswith(".")
                or item.name in astparse.EXCLUDED_DIRS
            ):
                continue
            if (item.is_file() and item.suffix == ".py") or (
                item.is_dir() and any(item.glob("*.py"))
            ):
                roots.add(item.name if item.is_dir() else item.stem)
    return roots


def _collect_imported_packages(resolved: resolve.ResolvedProject, root: Path) -> list[dict]:
    internal_roots = _internal_module_roots(resolved, root)
    stdlib = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
    pkg_to_files: dict[str, set[str]] = {}
    for fdict, finfo in zip(resolved.files, resolved.file_infos, strict=True):
        file_leaf_internal = resolved.resolved_leaf_imports.get(fdict["id"], ())
        for pkg in finfo.all_imports:
            if pkg not in stdlib and pkg not in internal_roots and pkg not in file_leaf_internal:
                pkg_to_files.setdefault(pkg, set()).add(fdict["id"])

    return [
        {"name": pkg, "fileIds": sorted(fids, key=resolve.id_sort_key)}
        for pkg, fids in sorted(pkg_to_files.items(), key=lambda kv: kv[0].lower())
    ]


def _is_secret_config_name(name: str) -> bool:
    low = name.lower()
    if (low == ".env" or low.startswith(".env.")) and low not in _SAFE_ENV_FILES:
        return True
    if Path(low).suffix in _SECRET_EXTENSIONS:
        return True
    return any(tok in low for tok in _SECRET_TOKENS)


def _extract_toml_keys(text: str) -> list[str]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    keys: list[str] = []
    for k, val in data.items():
        if k == "tool" and isinstance(val, dict):
            keys.extend(f"tool.{sub}" for sub in val)
        else:
            keys.append(str(k))
    return keys[:12]


def _extract_regex_keys(lines: list[str], pattern: re.Pattern[str]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for line in lines:
        match = pattern.match(line)
        if not match:
            continue
        key = match.group(1)
        if key.startswith(".") or key in seen:
            continue
        seen.add(key)
        keys.append(key)
        if len(keys) >= 12:
            break
    return keys


def _safe_config_keys(path: Path) -> list[str]:
    """Return ONLY top-level key/section names (never values) up to 12 items."""
    low = path.name.lower()
    if path.is_symlink() or _is_secret_config_name(low) or low in _NO_KEY_EXTRACT:
        return []
    try:
        if not path.is_file() or path.stat().st_size > 128 * 1024:
            return []
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    suf = path.suffix.lower()
    if suf == ".toml":
        return _extract_toml_keys(text)
    if suf == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return []
        return [str(k) for k in list(data.keys())[:12]] if isinstance(data, dict) else []
    lines = text.splitlines()
    if suf in {".yaml", ".yml"}:
        return _extract_regex_keys(lines, _YAML_KEY_RE)
    if low in _SAFE_ENV_FILES:
        return _extract_regex_keys(lines, _ENV_KEY_RE)
    if low == "makefile":
        return _extract_regex_keys(lines, _MAKE_TARGET_RE)
    if suf in {".ini", ".cfg"}:
        return _extract_regex_keys(lines, _INI_SECTION_RE)
    return []


def _categorize_config(rel_path: str, role: str) -> str:
    low_rel = rel_path.lower()
    low_name = Path(low_rel).name
    if low_name in {"airflow.cfg", "params.yaml", "params.yml", "dvc.yaml"}:
        return "dag"
    if low_rel.startswith(("dags/", "pipelines/", "workflows/")):
        return "dag"
    if role in {"app config", "dag config"} and any(t in low_rel for t in _DAG_CATEGORY_TOKENS):
        return "dag"
    if role in {"app config", "env template"}:
        return "app"
    if role == "dag config":
        return "dag"
    return "project"


def _walk_config_dir(
    directory: Path, root: Path, depth: int, out: list[dict], role: str = "app config"
) -> None:
    if depth > 2 or not directory.is_dir() or directory.is_symlink():
        return
    for item in sorted(directory.iterdir()):
        if (
            item.is_symlink()
            or item.name.startswith(".")
            or item.name in astparse.EXCLUDED_DIRS
            or _is_secret_config_name(item.name)
        ):
            continue
        if item.is_dir():
            _walk_config_dir(item, root, depth + 1, out, role=role)
        elif item.is_file() and item.suffix.lower() in _APP_CONFIG_EXTS:
            rel = item.relative_to(root).as_posix()
            out.append(
                {
                    "path": rel,
                    "role": role,
                    "category": _categorize_config(rel, role),
                    "keys": _safe_config_keys(item),
                }
            )


def _is_standalone_dag_config(item: Path) -> bool:
    low_name = item.name.lower()
    if low_name in _ROOT_CONFIG_ROLES:
        return False
    suf = item.suffix.lower()
    if suf in {".yaml", ".yml", ".toml", ".ini", ".cfg"}:
        return True
    if suf == ".json":
        stem = item.stem.lower()
        return any(tok in stem for tok in _DAG_JSON_TOKENS)
    return False


def _walk_dag_configs(directory: Path, root: Path, depth: int, out: list[dict]) -> None:
    if depth > 2 or not directory.is_dir() or directory.is_symlink():
        return
    for item in sorted(directory.iterdir()):
        if (
            item.is_symlink()
            or item.name.startswith(".")
            or item.name in astparse.EXCLUDED_DIRS
            or _is_secret_config_name(item.name)
        ):
            continue
        if item.is_dir():
            _walk_dag_configs(item, root, depth + 1, out)
        elif item.is_file() and _is_standalone_dag_config(item):
            try:
                rel = item.relative_to(root).as_posix()
            except ValueError:
                rel = item.as_posix()
            out.append(
                {
                    "path": rel,
                    "role": "dag config",
                    "category": "dag",
                    "keys": _safe_config_keys(item),
                }
            )


def _collect_subdir_configs(root: Path, scan_dirs: list[Path] | None) -> list[dict]:
    sub_items: list[dict] = []
    for sub_name in _CONFIG_SUBDIRS:
        _walk_config_dir(root / sub_name, root, 1, sub_items)
    for src_dir_name in ("dags", "src", "pipelines", "workflows"):
        role = "dag config" if src_dir_name != "src" else "app config"
        for sub_name in _CONFIG_SUBDIRS:
            _walk_config_dir(root / src_dir_name / sub_name, root, 1, sub_items, role=role)
    for dag_root in _DAG_ROOT_DIRS:
        _walk_dag_configs(root / dag_root, root, 1, sub_items)
    for sdir in scan_dirs or ():
        if sdir == root or sdir.name in {"src", "tests", "test", "notebooks"}:
            continue
        for sub_name in _CONFIG_SUBDIRS:
            _walk_config_dir(sdir / sub_name, root, 1, sub_items)
        _walk_dag_configs(sdir, root, 1, sub_items)
    return sub_items


def _collect_config_files(root: Path, scan_dirs: list[Path] | None = None) -> list[dict]:
    found: dict[str, dict] = {}
    for item in sorted(root.iterdir()):
        if item.is_symlink() or not item.is_file() or _is_secret_config_name(item.name):
            continue
        low = item.name.lower()
        role = _ROOT_CONFIG_ROLES.get(low)
        if role is None and low.startswith("requirements") and item.suffix.lower() == ".txt":
            role = "dependencies"
        if role is None:
            continue
        rel = item.relative_to(root).as_posix()
        keys = [] if role == "dependencies" else _safe_config_keys(item)
        found[rel] = {
            "path": rel,
            "role": role,
            "category": _categorize_config(rel, role),
            "keys": keys,
        }

    for entry in _collect_subdir_configs(root, scan_dirs):
        found.setdefault(entry["path"], entry)
    return [found[p] for p in sorted(found)]


def _extract_project_env(
    resolved: resolve.ResolvedProject, root: Path, scan_dirs: list[Path] | None = None
) -> dict:
    py_requires, declared = _collect_declared_deps(root)
    imported = _collect_imported_packages(resolved, root)
    configs = _collect_config_files(root, scan_dirs=scan_dirs)
    return {
        "pythonRequires": py_requires,
        "declared": declared,
        "imported": imported,
        "configs": configs,
    }


def _is_private_symbol(qualname: str) -> bool:
    short_name = qualname.rsplit(".", 1)[-1]
    return short_name.startswith("_") and not (
        short_name.startswith("__") and short_name.endswith("__")
    )


def _serialize_nodes(
    resolved: resolve.ResolvedProject,
    parallel_nodes: set[str],
    unused_set: set[str],
) -> list[dict]:
    file_of_node = {n.id: n.file_id for n in resolved.nodes}
    out: list[dict] = []
    for node in resolved.nodes:
        out.append(
            {
                "id": node.id,
                "kind": node.kind,
                "trigger": node.trigger,
                "routeLabel": node.route_label,
                "name": node.name,
                "fileId": node.file_id,
                "file": node.file,
                "line": node.line,
                "signature": node.signature,
                "params": node.params,
                "docstring": node.docstring,
                "isAsync": node.is_async,
                "isPrivate": _is_private_symbol(node.qualname),
                "isParallel": node.id in parallel_nodes,
                "isUnused": node.id in unused_set,
                "hasStepFlow": node.has_stepflow,
            }
        )
    for art in resolved.artifacts:
        reads_by = sorted(art.reads_by, key=resolve.id_sort_key)
        writes_by = sorted(art.writes_by, key=resolve.id_sort_key)
        read_files = sorted(
            {file_of_node[nid] for nid in reads_by if nid in file_of_node},
            key=resolve.id_sort_key,
        )
        write_files = sorted(
            {file_of_node[nid] for nid in writes_by if nid in file_of_node},
            key=resolve.id_sort_key,
        )
        out.append(
            {
                "id": art.id,
                "kind": "artifact",
                "trigger": "",
                "routeLabel": "",
                "name": art.name,
                "fileId": "",
                "file": art.path,
                "line": 0,
                "signature": art.path,
                "params": [],
                "docstring": "",
                "isAsync": False,
                "isPrivate": False,
                "isParallel": False,
                "isUnused": False,
                "hasStepFlow": False,
                "readFiles": read_files,
                "writeFiles": write_files,
            }
        )
    return out


def _ordered_call_targets(resolved: resolve.ResolvedProject) -> dict[str, list[str]]:
    raw: dict[str, list[tuple[int, tuple[str, int, str], str]]] = {}
    for edge in resolved.edges:
        if edge["kind"] != "call":
            continue
        first_ln = min((c["line"] for c in edge["calls"]), default=0)
        raw.setdefault(edge["f"], []).append((first_ln, resolve.id_sort_key(edge["t"]), edge["t"]))
    return {caller: [t for _, _, t in sorted(items)] for caller, items in raw.items()}


def _direct_called_files(
    resolved: resolve.ResolvedProject,
    flows: list[dict],
    ep_nodes: set[str],
    ep_file_ids: set[str],
    node_file: dict[str, str],
) -> set[str]:
    direct = {
        node_file[e["t"]]
        for e in resolved.edges
        if e["kind"] == "call"
        and (e["f"] in ep_nodes or node_file.get(e["f"]) in ep_file_ids)
        and e["t"] in node_file
    }
    for flow in flows:
        for stage in flow.get("stages", []):
            sfid = stage.get("fileId")
            if sfid:
                direct.add(sfid)
        for step in flow.get("steps", []):
            src_fid = step.get("sourceFileId")
            if src_fid and src_fid not in ep_file_ids:
                continue
            tid = step.get("targetNodeId")
            if tid in node_file:
                direct.add(node_file[tid])
    return direct - ep_file_ids


def _order_flow_files(
    flows: list[dict],
    ep_file_ids: set[str],
    node_file: dict[str, str],
    call_targets: dict[str, list[str]],
) -> list[str]:
    visited_nodes: set[str] = set()
    ordered_fids: list[str] = []

    def visit_node(nid: str) -> None:
        if nid in visited_nodes:
            return
        visited_nodes.add(nid)
        fid = node_file.get(nid)
        if fid and fid not in ep_file_ids and fid not in ordered_fids:
            ordered_fids.append(fid)
        for nxt in call_targets.get(nid, []):
            visit_node(nxt)

    for flow in flows:
        step_by_id = {s["id"]: s for s in flow.get("steps", [])}
        for stage in flow.get("stages", []):
            sfid = stage.get("fileId")
            if sfid and sfid not in ep_file_ids and sfid not in ordered_fids:
                ordered_fids.append(sfid)
            for sid in stage.get("stepIds", []):
                tid = step_by_id.get(sid, {}).get("targetNodeId")
                if tid:
                    visit_node(tid)
        for step in flow.get("steps", []):
            if step.get("targetNodeId"):
                visit_node(step["targetNodeId"])
    return ordered_fids


def _compute_file_layout(
    resolved: resolve.ResolvedProject,
    flows: list[dict],
    file_layers: dict[str, int],
) -> tuple[dict[str, int], dict[str, int], set[str]]:
    """Return `(tiers, exec_order, ep_file_ids)` ordered by runtime execution."""
    ep_nodes = {f["entrypointId"] for f in flows}
    node_file = {n.id: n.file_id for n in resolved.nodes}
    ep_file_ids = {node_file[nid] for nid in ep_nodes if nid in node_file}
    call_targets = _ordered_call_targets(resolved)
    direct_file_ids = _direct_called_files(resolved, flows, ep_nodes, ep_file_ids, node_file)

    tiers: dict[str, int] = {}
    for f in resolved.files:
        fid = f["id"]
        if not ep_file_ids:
            tiers[fid] = file_layers.get(fid, 0)
        elif fid in ep_file_ids:
            tiers[fid] = 0
        elif fid in direct_file_ids:
            tiers[fid] = 1
        else:
            tiers[fid] = 2

    ordered_fids = _order_flow_files(flows, ep_file_ids, node_file, call_targets)
    remaining = sorted(
        (f for f in resolved.files if f["id"] not in ep_file_ids and f["id"] not in ordered_fids),
        key=lambda f: (tiers[f["id"]], file_layers.get(f["id"], 0), f["path"]),
    )
    ordered_fids.extend(f["id"] for f in remaining)
    exec_order = {fid: idx for idx, fid in enumerate(ordered_fids, 1)}
    return tiers, exec_order, ep_file_ids


def _build_file_view(
    resolved: resolve.ResolvedProject, flows: list[dict]
) -> tuple[list[dict], dict]:
    file_ids = [f["id"] for f in resolved.files]
    edge_pairs = [(e["source"], e["target"]) for e in resolved.file_edges]
    layer_map, _ = resolve.layers_of(file_ids, edge_pairs)
    tiers, exec_order, ep_file_ids = _compute_file_layout(resolved, flows, layer_map)

    def_counts: dict[str, int] = {fid: 0 for fid in file_ids}
    for n in resolved.nodes:
        is_block_dag = n.trigger == "dag" and n.signature.endswith(" [dag]")
        if n.trigger not in {"notebook", "main", "script"} and not is_block_dag and n.file_id in def_counts:
            def_counts[n.file_id] += 1

    enriched = [
        {
            **f,
            "tier": tiers.get(f["id"], 0),
            "execOrder": exec_order.get(f["id"], 0),
            "isEntrypointFile": f["id"] in ep_file_ids,
            "defCount": def_counts.get(f["id"], 0),
            "hasDefinitions": def_counts.get(f["id"], 0) > 0,
        }
        for f in resolved.files
    ]
    return enriched, {"edges": resolved.file_edges}


def _scan_dir_targets(paths: list[str] | None, root_path: Path) -> tuple[list[Path], list[str]]:
    scan_dirs: list[Path] = []
    scan_prefixes: list[str] = []
    for raw in paths or ():
        cand = Path(raw)
        target = (root_path / cand) if not cand.is_absolute() else cand
        if target.is_symlink():
            continue
        resolved_t = target.resolve()
        if resolved_t.is_dir():
            scan_dirs.append(resolved_t)
            try:
                rel = resolved_t.relative_to(root_path).as_posix()
                if rel and rel != ".":
                    scan_prefixes.append(rel)
            except ValueError:
                pass
    return scan_dirs, scan_prefixes


def build(
    paths: list[str] | None = None,
    root: str | None = None,
    include_tests: bool = False,
) -> CodeGraph:
    """Discover, parse, resolve, and derive the complete `CodeGraph`."""
    root_path = Path(root or ".").resolve()
    scan_dirs, scan_prefixes = _scan_dir_targets(paths, root_path)
    discovered, _ = astparse.discover_files(paths or [], root_path, include_tests=include_tests)
    file_infos = [astparse.parse_file(p, root_path) for p in discovered]
    resolved = resolve.resolve_project(file_infos, scan_prefixes=scan_prefixes)
    flows = stepflow.build_stepflows(resolved)

    raw_node_dicts = [{"id": n.id, "kind": n.kind, "name": n.name} for n in resolved.nodes] + [
        {"id": a.id, "kind": "artifact", "name": a.name} for a in resolved.artifacts
    ]

    all_ids = [n["id"] for n in raw_node_dicts]
    edge_pairs = [(e["f"], e["t"]) for e in resolved.edges]
    _, cyclic = resolve.layers_of(all_ids, edge_pairs)

    edge_tuples = [(e["f"], e["t"], e["kind"]) for e in resolved.edges]
    unused = resolve.orphans_of(raw_node_dicts, edge_tuples)
    unused_set = set(unused)

    parallel_nodes: set[str] = set()
    for edge in resolved.edges:
        if edge["parallel"]:
            parallel_nodes.add(edge["f"])
            parallel_nodes.add(edge["t"])
    for node in resolved.nodes:
        if node.parallel_calls > 0:
            parallel_nodes.add(node.id)

    nodes_out = _serialize_nodes(resolved, parallel_nodes, unused_set)
    enriched_files, file_view = _build_file_view(resolved, flows)
    project_env = _extract_project_env(resolved, root_path, scan_dirs=scan_dirs)

    derived = {
        "unused": unused,
        "cyclic": cyclic,
    }

    return CodeGraph(
        root=root_path.name,
        files=enriched_files,
        nodes=nodes_out,
        edges=resolved.edges,
        step_flows=flows,
        file_view=file_view,
        derived=derived,
        unresolved=resolved.unresolved,
        parse_errors=resolved.parse_errors,
        project_env=project_env,
    )


def _build_meta(graph: CodeGraph) -> dict:
    nodes = graph.nodes
    edges = graph.edges
    active_ep_ids = {f["entrypointId"] for f in graph.step_flows}
    return {
        "files": len(graph.files),
        "entrypoints": sum(
            1 for n in nodes if n["kind"] == "entrypoint" and n["id"] in active_ep_ids
        ),
        "notebooks": sum(1 for n in nodes if n["kind"] == "notebook"),
        "dags": sum(1 for n in nodes if n.get("trigger") == "dag" and n["id"] in active_ep_ids),
        "scripts": sum(
            1 for n in nodes if n.get("trigger") in {"main", "script"} and n["id"] in active_ep_ids
        ),
        "apiRoutes": sum(1 for n in nodes if n.get("trigger") == "api"),
        "functions": sum(1 for n in nodes if n["kind"] == "function"),
        "artifacts": sum(1 for n in nodes if n["kind"] == "artifact"),
        "calls": sum(len(e.get("calls", [])) for e in edges if e["kind"] == "call"),
        "parallelCalls": sum(1 for e in edges if e["kind"] == "call" and e.get("parallel")),
        "unused": len(graph.derived.get("unused", [])),
        "unresolved": len(graph.unresolved),
    }


def to_payload(graph: CodeGraph, title: str | None = None) -> dict:
    """Serialize `CodeGraph` to the JSON payload expected by `graph-template.html`."""
    return {
        "title": title or graph.root,
        "root": graph.root,
        "meta": _build_meta(graph),
        "files": graph.files,
        "nodes": graph.nodes,
        "edges": graph.edges,
        "stepFlows": graph.step_flows,
        "fileView": graph.file_view,
        "derived": graph.derived,
        "unresolved": graph.unresolved,
        "parseErrors": graph.parse_errors,
        "projectEnv": graph.project_env,
    }


def _mmd_clean(text: str) -> str:
    return " ".join(text.replace('"', "'").split())


def _mmd_edge_label(edge: dict) -> str:
    calls = edge.get("calls", [])
    if not calls:
        return ""
    first_args = _mmd_clean(calls[0].get("args", ""))
    if len(first_args) > 36:
        first_args = first_args[:35] + "…"
    parts: list[str] = []
    if edge.get("parallel"):
        parts.append("⚡")
    if first_args and first_args != "()":
        parts.append(first_args)
    if len(calls) > 1:
        parts.append(f"×{len(calls)}")
    return " ".join(parts)


def to_mermaid(graph: CodeGraph) -> str:
    """Render a deterministic Mermaid `flowchart TD` diagram of the code graph."""
    lines: list[str] = ["flowchart TD"]
    nodes_by_file: dict[str, list[dict]] = {}
    artifacts: list[dict] = []

    for node in graph.nodes:
        if node["kind"] == "artifact":
            artifacts.append(node)
        else:
            nodes_by_file.setdefault(node["fileId"], []).append(node)

    for finfo in graph.files:
        group = nodes_by_file.get(finfo["id"], [])
        if not group:
            continue
        lines.append(f'    subgraph {finfo["id"]}["{_mmd_clean(finfo["path"])}"]')
        for node in group:
            nid = node["id"]
            raw_lbl = (
                f"{node['routeLabel']} · {node['name']}"
                if node.get("routeLabel")
                else (node["signature"] if node["kind"] == "function" else node["name"])
            )
            lbl = _mmd_clean(raw_lbl)
            if node["kind"] == "notebook":
                lines.append(f'        {nid}[["{lbl}"]]')
            elif node["kind"] == "entrypoint":
                lines.append(f'        {nid}(["{lbl}"])')
            else:
                lines.append(f'        {nid}["{lbl}"]')
        lines.append("    end")

    if artifacts:
        lines.append('    subgraph ARTIFACTS["Artifacts"]')
        for art in artifacts:
            lines.append(f'        {art["id"]}[("{_mmd_clean(art["file"])}")]')
        lines.append("    end")

    for edge in graph.edges:
        src, dst, kind = edge["f"], edge["t"], edge["kind"]
        if kind == "call":
            lbl = _mmd_edge_label(edge)
            arrow = f'-->|"{lbl}"|' if lbl else "-->"
            lines.append(f"    {src} {arrow} {dst}")
        else:
            lines.append(f'    {src} -.->|"{kind}"| {dst}')

    return "\n".join(lines) + "\n"
