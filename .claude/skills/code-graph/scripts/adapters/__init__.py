"""Pluggable flow adapters for code-graph."""

from __future__ import annotations

from adapters.airflow import AirflowAdapter
from adapters.base import Adapter, run_adapters
from adapters.decorated import DecoratedAdapter
from adapters.notebook import NotebookAdapter
from adapters.script import ScriptAdapter

DEFAULT_ADAPTERS: list[Adapter] = [
    AirflowAdapter(),
    NotebookAdapter(),
    DecoratedAdapter(),
    ScriptAdapter(),
]
__all__ = ["DEFAULT_ADAPTERS", "run_adapters"]
