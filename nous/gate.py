"""The gate: the point where understanding becomes a requirement, not a hope."""
import fnmatch

from .report import new_dark


def evaluate(root, report, minimum=0.0, critical=(), base=None):
    fails = []
    if not report.rows:
        fails.append(
            "no supported Python functions or class methods were found; "
            "comprehension cannot be measured"
        )
    if report.coverage * 100 < minimum:
        fails.append(
            f"global comprehension {report.coverage * 100:.1f}% < required {minimum:g}%"
        )
    for glob, percentage in critical:
        coverage = report.coverage_of(lambda path, pattern=glob: fnmatch.fnmatch(path, pattern)) * 100
        if coverage < percentage:
            fails.append(
                f"critical path '{glob}': {coverage:.1f}% < required {percentage:g}%"
            )
    if base:
        dark = new_dark(root, report, base)
        if dark:
            fails.append(
                f"{len(dark)} unit(s) in this change that no human has vouched for:"
            )
            fails.extend(
                f"    {row.unit.key} (L{row.unit.start}-{row.unit.end})"
                for row in dark[:25]
            )
    return fails
