"""Split Python source into auditable function and method units.

Identity is based on normalized source text, so moving an unchanged unit keeps
its proof. The path-qualified key detects edits and makes drift actionable.
"""
import ast
import hashlib
import os
from dataclasses import dataclass

# NOUS currently parses Python with the standard-library AST. Other language
# suffixes must not be counted as if they had been analyzed.
EXTS = {".py", ".pyw", ".pyi"}


@dataclass
class Unit:
    name: str
    text: str
    loc: int
    path: str
    id: str
    key: str
    start: int = 0
    end: int = 0


def split(path, src):
    """Return top-level functions and class methods from one Python file.

    Decorators are part of the unit. Nested functions are covered by their
    enclosing function rather than double-counted as overlapping units.
    Syntax errors are raised so a gate cannot silently skip invalid source.
    """
    if not src:
        return []
    tree = ast.parse(src, filename=path)
    lines = src.splitlines()
    units = []

    def visit_scope(body, prefix=()):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit_scope(node.body, prefix + (node.name,))
                continue
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue

            start = node.lineno
            if node.decorator_list:
                start = min(start, *(decorator.lineno for decorator in node.decorator_list))
            end = node.end_lineno or node.lineno
            block = lines[start - 1:end]
            text = "\n".join(block)
            normalized = "\n".join(line.rstrip() for line in block).strip()
            name = ".".join(prefix + (node.name,))
            units.append(Unit(
                name=name,
                text=text,
                loc=sum(1 for line in block if line.strip()),
                path=path,
                id=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
                key=f"{path}::{name}",
                start=start,
                end=end,
            ))

    visit_scope(tree.body)
    return units
