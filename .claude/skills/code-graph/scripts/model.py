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


def _split_pip_packages(raw: str) -> list[tuple[str, str]]:
    norm = re.sub(r"\s*([<>=!~]+)\s*", r"\1", raw.strip())
    norm = re.sub(r",\s*(?=[<>=!~])", ",", norm)
    out: list[tuple[str, str]] = []
    for part in re.split(r"\s+|,(?=[A-Za-z0-9])", norm):
        clean_part = part.strip()
        if not clean_part:
            continue
        name, spec = _parse_req_spec(clean_part)
        if name:
            out.append((name, spec))
    return out


def _collect_declared_deps(
    root: Path, resolved: resolve.ResolvedProject | None = None
) -> tuple[str, list[dict]]:
    py_requires, items = _read_pyproject_deps(root / "pyproject.toml")
    req_files = sorted(root.glob("requirements*.txt"))
    req_dir = root / "requirements"
    if req_dir.is_dir() and not req_dir.is_symlink():
        req_files.extend(sorted(req_dir.glob("*.txt")))
    for req_path in req_files:
        rel = req_path.relative_to(root).as_posix()
        items.extend(_read_requirements_file(req_path, rel))

    if resolved is not None:
        for finfo in resolved.file_infos:
            for p_spec in finfo.pip_packages:
                for name, spec in _split_pip_packages(p_spec.raw):
                    items.append(
                        {"name": name, "spec": spec, "group": "runtime", "source": p_spec.source}
                    )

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


_NAMESPACE_ROOTS = frozenset(
    {
        "google",
        "azure",
        "zope",
        "jaraco",
        "ruamel",
        "opentelemetry",
        "sphinxcontrib",
        "backports",
        "mpl_toolkits",
    }
)
_THREE_LEVEL_NAMESPACES = frozenset(
    {
        ("google", "cloud"),
        ("azure", "storage"),
        ("azure", "mgmt"),
        ("azure", "monitor"),
        ("azure", "ai"),
    }
)


def _declared_import_prefixes(declared: list[dict]) -> list[tuple[str, ...]]:
    prefixes: set[tuple[str, ...]] = set()
    for dep in declared:
        parts = tuple(p.lower() for p in re.split(r"[-_.]+", str(dep.get("name", ""))) if p)
        if len(parts) >= 2 and parts[0] not in {"python", "py", "apache", "scikit"}:
            prefixes.add(parts)
    return sorted(prefixes, key=lambda p: (-len(p), p))


def _map_import_path(
    imp_path: str,
    internal_roots: set[str],
    stdlib: set[str],
    declared_prefixes: list[tuple[str, ...]],
) -> str:
    parts = tuple(p for p in imp_path.split(".") if p)
    if not parts or parts[0] in stdlib or parts[0] in internal_roots:
        return ""
    low_parts = tuple(p.lower() for p in parts)
    for pfx in declared_prefixes:
        if low_parts[: len(pfx)] == pfx:
            return ".".join(parts[: len(pfx)])
    if len(parts) >= 3 and parts[:2] in _THREE_LEVEL_NAMESPACES:
        return ".".join(parts[:3])
    if len(parts) >= 2 and parts[0] in _NAMESPACE_ROOTS:
        return ".".join(parts[:2])
    return parts[0]


def _collect_imported_packages(
    resolved: resolve.ResolvedProject, root: Path, declared: list[dict] | None = None
) -> list[dict]:
    internal_roots = _internal_module_roots(resolved, root)
    stdlib = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
    decl_prefixes = _declared_import_prefixes(declared or [])
    pkg_to_files: dict[str, set[str]] = {}
    for fdict, finfo in zip(resolved.files, resolved.file_infos, strict=True):
        file_leaf_internal = set(resolved.resolved_leaf_imports.get(fdict["id"], ()))
        raw_paths = finfo.import_paths or finfo.all_imports
        mapped = {
            m
            for imp in raw_paths
            if imp.split(".")[0] not in file_leaf_internal
            and (m := _map_import_path(imp, internal_roots, stdlib, decl_prefixes))
        }
        for pkg in mapped:
            if any(other.startswith(pkg + ".") for other in mapped):
                continue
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


def _collect_airflow_variable_configs(resolved: resolve.ResolvedProject) -> list[dict]:
    by_var: dict[str, list[astparse.AirflowVarAccess]] = {}
    for finfo in resolved.file_infos:
        for acc in finfo.airflow_var_accesses:
            by_var.setdefault(acc.var_name, []).append(acc)

    configs: list[dict] = []
    for var_name in sorted(by_var):
        items = by_var[var_name]
        sources = sorted({a.file_rel for a in items})
        keyed = [a for a in items if a.key]
        key_details: list[dict] = []
        if keyed:
            by_key: dict[str, list[astparse.AirflowVarAccess]] = {}
            for a in keyed:
                by_key.setdefault(a.key, []).append(a)
            for k in sorted(by_key):
                k_items = by_key[k]
                req = any(a.required for a in k_items)
                has_def = (not req) and any(a.has_default for a in k_items)
                def_lit = next((a.default_literal for a in k_items if a.default_literal is not None), None)
                key_details.append(
                    {"name": k, "required": req, "hasDefault": has_def, "default": def_lit}
                )
        else:
            req = any(a.required for a in items)
            has_def = (not req) and any(a.has_default for a in items)
            def_lit = next((a.default_literal for a in items if a.default_literal is not None), None)
            key_details.append(
                {"name": var_name, "required": req, "hasDefault": has_def, "default": def_lit}
            )
        configs.append(
            {
                "path": f"Variable:{var_name}",
                "role": "airflow variable",
                "category": "dag",
                "variableName": var_name,
                "sources": sources,
                "keys": [kd["name"] for kd in key_details],
                "keyDetails": key_details,
            }
        )
    return configs


def _extract_project_env(
    resolved: resolve.ResolvedProject, root: Path, scan_dirs: list[Path] | None = None
) -> dict:
    py_requires, declared = _collect_declared_deps(root, resolved=resolved)
    imported = _collect_imported_packages(resolved, root, declared=declared)
    configs = _collect_config_files(root, scan_dirs=scan_dirs)
    configs.extend(_collect_airflow_variable_configs(resolved))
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
                "artifactKind": art.artifact_kind,
                "zone": art.zone,
                "namespace": art.namespace,
                "dataset": art.dataset,
                "writeModes": list(art.write_modes),
                "partitionBy": list(art.partition_by),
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
            direct.update(stage.get("fileIds", ()))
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
        if not nid or nid in visited_nodes:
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
            for sfid in stage.get("fileIds", ()):
                if sfid not in ep_file_ids and sfid not in ordered_fids:
                    ordered_fids.append(sfid)
            for sid in stage.get("stepIds", []):
                visit_node(step_by_id.get(sid, {}).get("targetNodeId") or "")
        for step in flow.get("steps", []):
            visit_node(step.get("targetNodeId") or "")
    return ordered_fids


def _collect_dag_stage_info(
    flows: list[dict], ep_file_ids: set[str]
) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Return contiguous DAG `(stage_order, file_task_ids)` for delegated stage files."""
    stage_order: dict[str, int] = {}
    file_task_ids: dict[str, list[str]] = {}
    next_ord = 1
    for flow in flows:
        if flow.get("trigger") != "dag":
            continue
        for st in flow.get("stages", []):
            tids = list(st.get("taskIds") or ([st["taskId"]] if st.get("taskId") else []))
            for sfid in st.get("fileIds", ()):
                if sfid not in ep_file_ids and sfid not in stage_order:
                    stage_order[sfid] = next_ord
                    next_ord += 1
                if tids:
                    bucket = file_task_ids.setdefault(sfid, [])
                    for tid in tids:
                        if tid not in bucket:
                            bucket.append(tid)
    return stage_order, file_task_ids


def _compute_file_layout(
    resolved: resolve.ResolvedProject,
    flows: list[dict],
    file_layers: dict[str, int],
) -> tuple[
    dict[str, int],
    dict[str, int],
    dict[str, int],
    dict[str, int],
    set[str],
    dict[str, list[str]],
]:
    """Return `(tiers, exec_order, stage_order, module_rank, ep_file_ids, file_task_ids)`."""
    ep_nodes = {f["entrypointId"] for f in flows}
    node_file = {n.id: n.file_id for n in resolved.nodes}
    ep_file_ids = {node_file[nid] for nid in ep_nodes if nid in node_file}
    call_targets = _ordered_call_targets(resolved)
    direct_file_ids = _direct_called_files(resolved, flows, ep_nodes, ep_file_ids, node_file)
    stage_order, file_task_ids = _collect_dag_stage_info(flows, ep_file_ids)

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

    flow_fids = _order_flow_files(flows, ep_file_ids, node_file, call_targets)
    stage_fids = sorted(stage_order, key=lambda fid: stage_order[fid])
    ordered_fids: list[str] = list(stage_fids)
    for fid in flow_fids:
        if fid not in ordered_fids:
            ordered_fids.append(fid)
    remaining = sorted(
        (f for f in resolved.files if f["id"] not in ep_file_ids and f["id"] not in ordered_fids),
        key=lambda f: (tiers[f["id"]], file_layers.get(f["id"], 0), f["path"]),
    )
    ordered_fids.extend(f["id"] for f in remaining)
    exec_order = {fid: idx for idx, fid in enumerate(ordered_fids, 1)}

    non_ep_files = [f for f in resolved.files if f["id"] not in ep_file_ids]
    topo_sorted = sorted(
        non_ep_files,
        key=lambda f: (
            file_layers.get(f["id"], 0),
            tiers.get(f["id"], 0),
            exec_order.get(f["id"], 9999),
            f["path"],
        ),
    )
    module_rank = {f["id"]: idx for idx, f in enumerate(topo_sorted, 1)}
    return tiers, exec_order, stage_order, module_rank, ep_file_ids, file_task_ids


def _file_purpose(
    fdict: dict, finfo: astparse.FileInfo | None, task_ids: list[str]
) -> str:
    if fdict.get("docstring"):
        return str(fdict["docstring"])
    if finfo is not None and finfo.header_comment:
        return finfo.header_comment
    if task_ids:
        return ", ".join(task_ids)
    return ""


def _build_file_view(
    resolved: resolve.ResolvedProject, flows: list[dict]
) -> tuple[list[dict], dict]:
    file_ids = [f["id"] for f in resolved.files]
    edge_pairs = [(e["source"], e["target"]) for e in resolved.file_edges]
    layer_map, _ = resolve.layers_of(file_ids, edge_pairs)
    (
        tiers,
        exec_order,
        stage_order,
        module_rank,
        ep_file_ids,
        file_task_ids,
    ) = _compute_file_layout(resolved, flows, layer_map)
    finfo_by_id = {
        f["id"]: fi for f, fi in zip(resolved.files, resolved.file_infos, strict=True)
    }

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
            "stageOrder": stage_order.get(f["id"], 0),
            "moduleRank": module_rank.get(f["id"], 0),
            "isEntrypointFile": f["id"] in ep_file_ids,
            "defCount": def_counts.get(f["id"], 0),
            "hasDefinitions": def_counts.get(f["id"], 0) > 0,
            "purpose": _file_purpose(f, finfo_by_id.get(f["id"]), file_task_ids.get(f["id"], [])),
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
    unused = resolve.orphans_of(
        raw_node_dicts, edge_tuples, referenced=resolved.referenced_nodes
    )
    unused_set = set(unused)

    parallel_nodes: set[str] = set(resolved.parallel_helpers)
    for edge in resolved.edges:
        if edge["parallel"]:
            parallel_nodes.add(edge["f"])
            parallel_nodes.add(edge["t"])
    for node in resolved.nodes:
        if node.parallel_calls > 0 or node.parallel_kinds:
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


def _mmd_collapsed_private_nodes(graph: CodeGraph) -> set[str]:
    ep_ids = {fl.get("entrypointId", "") for fl in graph.step_flows}
    node_file = {n["id"]: n.get("fileId", "") for n in graph.nodes}
    callers_of: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge["kind"] == "call":
            callers_of.setdefault(edge["t"], set()).add(edge["f"])

    collapsed: set[str] = set()
    for node in graph.nodes:
        nid = node["id"]
        if node["kind"] != "function" or not node.get("isPrivate") or nid in ep_ids:
            continue
        fid = node.get("fileId", "")
        cids = callers_of.get(nid, ())
        if all(node_file.get(cid) == fid for cid in cids):
            collapsed.add(nid)
    return collapsed


def _mmd_trace_collapsed(
    start_nodes: list[tuple[str, bool]],
    call_adj: dict[str, list[tuple[str, bool]]],
    write_adj: dict[str, list[str]],
    collapsed: set[str],
) -> tuple[dict[str, bool], set[str]]:
    seen: dict[str, bool] = {}
    queue: list[tuple[str, bool]] = list(start_nodes)
    direct_vis: dict[str, bool] = {}
    write_arts: set[str] = set()
    while queue:
        cur, par = queue.pop(0)
        if cur in collapsed:
            if cur in seen and (seen[cur] or not par):
                continue
            seen[cur] = seen.get(cur, False) or par
            for art in write_adj.get(cur, ()):
                write_arts.add(art)
            for nxt, n_par in call_adj.get(cur, ()):
                queue.append((nxt, par or n_par))
        else:
            direct_vis[cur] = direct_vis.get(cur, False) or par
    return direct_vis, write_arts


def _mmd_collect_read_bridges(
    graph: CodeGraph,
    collapsed: set[str],
    rev_call_adj: dict[str, list[str]],
) -> set[tuple[str, str]]:
    extra_reads: set[tuple[str, str]] = set()
    for edge in graph.edges:
        if edge["kind"] != "read" or edge["t"] not in collapsed:
            continue
        seen_c: set[str] = set()
        queue = [edge["t"]]
        while queue:
            cur = queue.pop(0)
            if cur in seen_c:
                continue
            seen_c.add(cur)
            for caller in rev_call_adj.get(cur, ()):
                if caller in collapsed:
                    queue.append(caller)
                else:
                    extra_reads.add((edge["f"], caller))
    return extra_reads


def _mmd_index_edges(
    edges: list[dict], collapsed: set[str]
) -> tuple[
    dict[str, list[tuple[str, bool]]],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[tuple[str, str], dict],
    list[dict],
    set[tuple[str, str, str]],
]:
    call_adj: dict[str, list[tuple[str, bool]]] = {}
    rev_call_adj: dict[str, list[str]] = {}
    write_adj: dict[str, list[str]] = {}
    direct_calls: dict[tuple[str, str], dict] = {}
    visible_art: list[dict] = []
    seen_art: set[tuple[str, str, str]] = set()
    for edge in edges:
        src, dst, kind = edge["f"], edge["t"], edge["kind"]
        if kind == "call":
            call_adj.setdefault(src, []).append((dst, bool(edge.get("parallel"))))
            rev_call_adj.setdefault(dst, []).append(src)
            if src not in collapsed and dst not in collapsed:
                direct_calls[(src, dst)] = dict(edge)
        elif kind == "write" and src in collapsed:
            write_adj.setdefault(src, []).append(dst)
        elif src not in collapsed and dst not in collapsed:
            key = (src, dst, kind)
            if key not in seen_art:
                seen_art.add(key)
                visible_art.append(edge)
    return call_adj, rev_call_adj, write_adj, direct_calls, visible_art, seen_art


def _mmd_merge_bridged_calls(
    bridged_calls: dict[tuple[str, str], bool], direct_calls: dict[tuple[str, str], dict]
) -> None:
    for (src, dst), par in bridged_calls.items():
        if (src, dst) in direct_calls:
            direct_calls[(src, dst)]["parallel"] = bool(direct_calls[(src, dst)].get("parallel") or par)
        else:
            direct_calls[(src, dst)] = {
                "f": src,
                "t": dst,
                "kind": "call",
                "calls": [{"line": 0, "args": ""}],
                "parallel": par,
            }


def _mmd_bridge_edges(graph: CodeGraph, collapsed: set[str]) -> list[dict]:
    if not collapsed:
        return list(graph.edges)

    call_adj, rev_call_adj, write_adj, direct_calls, visible_art, seen_art = _mmd_index_edges(
        graph.edges, collapsed
    )
    bridged_calls: dict[tuple[str, str], bool] = {}
    for node in graph.nodes:
        nid = node["id"]
        if nid in collapsed:
            continue
        starts = [(nxt, par) for nxt, par in call_adj.get(nid, ()) if nxt in collapsed]
        if not starts:
            continue
        targets, write_arts = _mmd_trace_collapsed(starts, call_adj, write_adj, collapsed)
        for tid, par in targets.items():
            if tid != nid:
                bridged_calls[(nid, tid)] = bridged_calls.get((nid, tid), False) or par
        for art_id in write_arts:
            if (nid, art_id, "write") not in seen_art:
                seen_art.add((nid, art_id, "write"))
                visible_art.append({"f": nid, "t": art_id, "kind": "write"})

    for art_id, caller_id in _mmd_collect_read_bridges(graph, collapsed, rev_call_adj):
        if (art_id, caller_id, "read") not in seen_art:
            seen_art.add((art_id, caller_id, "read"))
            visible_art.append({"f": art_id, "t": caller_id, "kind": "read"})

    _mmd_merge_bridged_calls(bridged_calls, direct_calls)
    out = [
        direct_calls[k]
        for k in sorted(direct_calls, key=lambda pair: (resolve.id_sort_key(pair[0]), resolve.id_sort_key(pair[1])))
    ]
    visible_art.sort(key=lambda e: (resolve.id_sort_key(e["f"]), resolve.id_sort_key(e["t"]), e["kind"]))
    return out + visible_art


def _mmd_stage_label(st: dict) -> str:
    tids = list(st.get("taskIds") or ([st["taskId"]] if st.get("taskId") else []))
    base = ", ".join(tids) if tids else str(st.get("title", "stage"))
    if st.get("operator"):
        base = f"{base} ({st['operator']})"
    if st.get("conditional") and st.get("condition"):
        base = f"{base} [if {st['condition']}]"
    return _mmd_clean(base)


def _mmd_stage_targets(
    st: dict,
    fl: dict,
    ep_id: str,
    step_by_id: dict[str, dict],
    node_by_id: dict[str, dict],
    ep_calls: dict[str, list[str]],
    collapsed: set[str],
) -> list[str]:
    st_fids = set(st.get("fileIds", ()))
    targets: list[str] = []
    for nid in ep_calls.get(ep_id, ()):
        if nid in collapsed or nid not in node_by_id:
            continue
        if node_by_id[nid].get("fileId") in st_fids and nid not in targets:
            targets.append(nid)
    for sid in st.get("stepIds", ()):
        step = step_by_id.get(sid, {})
        for key in ("callerNodeId", "targetNodeId"):
            nid = step.get(key) or ""
            if not nid or nid == ep_id or nid in collapsed or nid not in node_by_id:
                continue
            nfid = node_by_id[nid].get("fileId")
            if (nfid in st_fids or nid in ep_calls.get(ep_id, ())) and nid not in targets:
                targets.append(nid)
    return targets


def _mmd_format_stage_node(st_nid: str, st: dict) -> str:
    lbl = _mmd_stage_label(st)
    if st.get("isDummy"):
        return f'        {st_nid}(("{lbl}"))'
    if st.get("conditional"):
        return f'        {st_nid}{{{{"{lbl}"}}}}'
    return f'        {st_nid}(["{lbl}"])'


def _mmd_format_stage_edge(fi: int, se: dict, stages: list[dict]) -> str:
    s_i, d_i = se["from"], se["to"]
    dst_st = stages[d_i] if 0 <= d_i < len(stages) else {}
    labels = list(se.get("labels", ()))
    if dst_st.get("conditional") and dst_st.get("condition"):
        cond_lbl = _mmd_clean(f"if {dst_st['condition']}")
        full_lbl = f"{cond_lbl} · {', '.join(labels)}" if labels else cond_lbl
        return f'    ST_{fi}_{s_i} -.->|"{full_lbl}"| ST_{fi}_{d_i}'
    if labels:
        return f'    ST_{fi}_{s_i} -->|"{_mmd_clean(", ".join(labels))}"| ST_{fi}_{d_i}'
    return f"    ST_{fi}_{s_i} --> ST_{fi}_{d_i}"


def _mmd_collect_dag_lines(
    graph: CodeGraph,
    bridged_edges: list[dict],
    collapsed: set[str],
) -> tuple[dict[str, list[str]], list[str], set[tuple[str, str]]]:
    dag_flows = [fl for fl in graph.step_flows if fl.get("trigger") == "dag" and fl.get("stages")]
    if not dag_flows:
        return {}, [], set()

    node_by_id = {n["id"]: n for n in graph.nodes}
    ep_calls: dict[str, list[str]] = {}
    for edge in bridged_edges:
        if edge["kind"] == "call":
            ep_calls.setdefault(edge["f"], []).append(edge["t"])

    stage_nodes_by_file: dict[str, list[str]] = {}
    extra_edges: list[str] = []
    suppressed_calls: set[tuple[str, str]] = set()

    for fi, fl in enumerate(dag_flows, 1):
        ep_id = fl.get("entrypointId", "")
        ep_node = node_by_id.get(ep_id)
        ep_fid = ep_node["fileId"] if ep_node else ""
        stages = fl["stages"]
        step_by_id = {s["id"]: s for s in fl.get("steps", [])}
        bucket = stage_nodes_by_file.setdefault(ep_fid, [])

        for si, st in enumerate(stages):
            st_nid = f"ST_{fi}_{si}"
            bucket.append(_mmd_format_stage_node(st_nid, st))
            for tid in _mmd_stage_targets(st, fl, ep_id, step_by_id, node_by_id, ep_calls, collapsed):
                extra_edges.append(f"    {st_nid} --> {tid}")
                suppressed_calls.add((ep_id, tid))

        incoming_stages = {se["to"] for se in fl.get("stageEdges", [])}
        for se in fl.get("stageEdges", []):
            extra_edges.append(_mmd_format_stage_edge(fi, se, stages))

        root_indices = [i for i in range(len(stages)) if i not in incoming_stages] or [0]
        for r_i in root_indices if ep_id else ():
            extra_edges.append(f"    {ep_id} --> ST_{fi}_{r_i}")

    return stage_nodes_by_file, extra_edges, suppressed_calls


def _mmd_node_line(node: dict) -> str:
    nid = node["id"]
    raw_lbl = (
        f"{node['routeLabel']} · {node['name']}"
        if node.get("routeLabel")
        else (node["signature"] if node["kind"] == "function" else node["name"])
    )
    lbl = _mmd_clean(raw_lbl)
    if node["kind"] == "notebook":
        return f'        {nid}[["{lbl}"]]'
    if node["kind"] == "entrypoint":
        return f'        {nid}(["{lbl}"])'
    return f'        {nid}["{lbl}"]'


def _mmd_render_edge_line(edge: dict, suppressed_calls: set[tuple[str, str]]) -> str | None:
    src, dst, kind = edge["f"], edge["t"], edge["kind"]
    if kind == "call":
        if (src, dst) in suppressed_calls:
            return None
        lbl = _mmd_edge_label(edge)
        arrow = f'-->|"{lbl}"|' if lbl else "-->"
        return f"    {src} {arrow} {dst}"
    return f'    {src} -.->|"{kind}"| {dst}'


def to_mermaid(graph: CodeGraph) -> str:
    """Render a deterministic Mermaid `flowchart TD` diagram of the code graph."""
    collapsed = _mmd_collapsed_private_nodes(graph)
    bridged_edges = _mmd_bridge_edges(graph, collapsed)
    stage_nodes_by_file, dag_stage_edges, suppressed_calls = _mmd_collect_dag_lines(
        graph, bridged_edges, collapsed
    )

    lines: list[str] = ["flowchart TD"]
    nodes_by_file: dict[str, list[dict]] = {}
    artifacts: list[dict] = []
    for node in graph.nodes:
        if node["kind"] == "artifact":
            artifacts.append(node)
        elif node["id"] not in collapsed:
            nodes_by_file.setdefault(node["fileId"], []).append(node)

    for finfo in graph.files:
        fid = finfo["id"]
        group = nodes_by_file.get(fid, [])
        dag_st_lines = stage_nodes_by_file.get(fid, [])
        if not group and not dag_st_lines:
            continue
        lines.append(f'    subgraph {fid}["{_mmd_clean(finfo["path"])}"]')
        lines.extend(_mmd_node_line(node) for node in group)
        lines.extend(dag_st_lines)
        lines.append("    end")

    if "" in stage_nodes_by_file:
        lines.append('    subgraph DAG_STAGES["DAG Stages"]')
        lines.extend(stage_nodes_by_file[""])
        lines.append("    end")

    if artifacts:
        lines.append('    subgraph ARTIFACTS["Artifacts"]')
        lines.extend(f'        {art["id"]}[("{_mmd_clean(art["file"])}")]' for art in artifacts)
        lines.append("    end")

    lines.extend(dag_stage_edges)
    for edge in bridged_edges:
        rendered = _mmd_render_edge_line(edge, suppressed_calls)
        if rendered:
            lines.append(rendered)

    return "\n".join(lines) + "\n"
