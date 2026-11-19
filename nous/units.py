"""Split source files into units of understanding.

A unit id is a hash of the function text, so moving a function keeps its
proof. A unit key is path::name, so editing the body changes the id but
not the key and the proof becomes drift.
"""
import hashlib
import re
from dataclasses import dataclass

# Source extensions gitio will consider. Python is required; the rest are
# common source suffixes so a mixed repo is walked without crashing.
EXTS = {
    ".py", ".pyw", ".pyi",
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".hh", ".cxx",
    ".cs", ".rb", ".php", ".swift", ".m", ".mm",
    ".sh", ".bash", ".lua", ".pl", ".r",
    ".ex", ".exs", ".hs", ".ml", ".sql",
}

_DEF = re.compile(r"^(?:async\s+def|def)\s+([A-Za-z_][A-Za-z0-9_]*)\b")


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
    """Parse top-level functions from src. Other files yield no units."""
    if not src:
        return []
    lines = src.splitlines()
    starts = [i for i, line in enumerate(lines) if _DEF.match(line)]
    units = []
    for n, start in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[start:stop]
        while block and not block[-1].strip():
            block.pop()
        if not block:
            continue
        text = "\n".join(block)
        name = _DEF.match(block[0]).group(1)
        units.append(Unit(
            name=name,
            text=text,
            loc=len(block),
            path=path,
            id=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            key=f"{path}::{name}",
            start=start + 1,
            end=start + len(block),
        ))
    return units
