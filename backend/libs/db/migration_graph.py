"""
Parse Alembic revision files without invoking the alembic CLI.

Used by ``verify_alembic_head`` when alembic is not on PATH / venv inactive.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, Union

VERSIONS_DIR = Path(__file__).resolve().parent / "migrations" / "versions"


def _parse_down_revision(node: Optional[ast.AST]) -> Union[str, Tuple[str, ...], None]:
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Tuple):
        parts: List[str] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                parts.append(elt.value)
        return tuple(parts) if parts else None
    return None


def load_revision_graph(versions_dir: Path = VERSIONS_DIR) -> Dict[str, Union[str, Tuple[str, ...], None]]:
    """Map revision id → down_revision (str, merge tuple, or None)."""
    graph: Dict[str, Union[str, Tuple[str, ...], None]] = {}
    for path in versions_dir.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rev: Optional[str] = None
        down: Union[str, Tuple[str, ...], None] = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "revision":
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            rev = node.value.value
                    if isinstance(target, ast.Name) and target.id == "down_revision":
                        down = _parse_down_revision(node.value)
        if rev:
            graph[rev] = down
    return graph


def find_heads(graph: Dict[str, Union[str, Tuple[str, ...], None]]) -> List[str]:
    """Return revision ids that are not any other revision's down_revision."""
    parents: Set[str] = set()
    for down in graph.values():
        if down is None:
            continue
        if isinstance(down, tuple):
            parents.update(down)
        else:
            parents.add(down)
    return sorted(r for r in graph if r not in parents)


def assert_single_head(expected: str, versions_dir: Path = VERSIONS_DIR) -> str:
    """Return the sole head or raise ValueError."""
    graph = load_revision_graph(versions_dir)
    heads = find_heads(graph)
    if len(heads) != 1:
        raise ValueError(f"expected 1 migration head, found {len(heads)}: {heads}")
    head = heads[0]
    if head != expected:
        raise ValueError(f"migration head {head!r} != expected {expected!r}")
    return head
