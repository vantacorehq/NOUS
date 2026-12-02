"""Thin, fail-closed git and filesystem access."""
import os
import re
import subprocess
import stat

from .units import EXTS

MAX_SOURCE_BYTES = 1_048_576
SKIP_DIRS = {
    ".git", ".nous", "node_modules", "venv", ".venv",
    "__pycache__", "dist", "build", ".tox", ".mypy_cache",
}


def git(root, *args):
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


def tracked(root):
    marker = os.path.join(root, ".git")
    if os.path.isdir(marker) or os.path.isfile(marker):
        code, output = git(root, "ls-files")
        if code != 0:
            raise ValueError(f"cannot enumerate tracked source files under {root}")
        paths = output.splitlines()
    else:
        # Test fixtures and standalone source folders are intentionally scanned
        # from disk; do not let Git discover an unrelated parent repository.
        paths = _walk(root)
    return sorted(path for path in paths if os.path.splitext(path)[1].lower() in EXTS)


def _walk(root):
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        for filename in files:
            yield os.path.relpath(os.path.join(directory, filename), root)


def read(root, path):
    root_real = os.path.realpath(root)
    normalized = path.replace("\\", "/") if isinstance(path, str) else ""
    parts = normalized.split("/")
    if (
        not normalized
        or normalized.startswith("/")
        or re.match(r"^[A-Za-z]:", normalized)
        or any(part == ".." for part in parts)
    ):
        raise ValueError(f"refusing unsafe source path: {path!r}")
    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        raise ValueError(f"refusing empty source path: {path!r}")
    source_path = root_real
    try:
        for part in parts:
            source_path = os.path.join(source_path, part)
            if os.path.islink(source_path):
                raise ValueError(f"refusing to follow symlinked source path: {path}")
        resolved = os.path.realpath(source_path)
        if os.path.commonpath((root_real, resolved)) != root_real:
            raise ValueError(f"source path escapes repository root: {path}")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(resolved, flags)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError(f"tracked source is not a regular file: {path}")
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(MAX_SOURCE_BYTES + 1)
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValueError(f"source file exceeds the 1 MiB analysis limit: {path}")
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read tracked source file {path}: {error}") from error


def identity(root):
    code, output = git(root, "config", "user.email")
    return output.strip() if code == 0 and output.strip() else os.environ.get("USER", "unknown")


def changed_files(root, base):
    code, output = git(root, "diff", "--name-only", f"{base}...HEAD")
    if code != 0:
        code, output = git(root, "diff", "--name-only", base)
    if code != 0:
        raise ValueError(f"cannot diff against base ref {base!r}; fetch the ref and retry")
    return output.splitlines()


def show(root, ref, path):
    code, output = git(root, "show", f"{ref}:{path}")
    return output if code == 0 else None
