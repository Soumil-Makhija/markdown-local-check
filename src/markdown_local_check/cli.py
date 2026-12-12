"""Console entry point and recursive Markdown discovery."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .core import check_paths

EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"}
MARKDOWN_SUFFIXES = {".md", ".markdown"}


def _nonnegative(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a nonnegative integer") from None
    if number < 0:
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    return number


def _discover(inputs: list[str]) -> tuple[list[Path], list[dict]]:
    files: list[Path] = []
    errors: list[dict] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        # Deduplicate spellings without resolving symlinks before core validation.
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            files.append(path)

    def walk_error(error: OSError) -> None:
        errors.append({"path": str(error.filename or ""), "line": 0, "target": "",
                       "code": "discovery_error", "message": "cannot read directory"})

    for value in inputs:
        path = Path(value)
        if path.is_dir() and not path.is_symlink():
            for directory, dirs, names in os.walk(path, followlinks=False, onerror=walk_error):
                dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS
                                 and not (Path(directory) / d).is_symlink())
                for name in sorted(names):
                    candidate = Path(directory) / name
                    if candidate.suffix.lower() in MARKDOWN_SUFFIXES:
                        add(candidate)
        else:
            add(path)
    if not files and not errors:
        errors.append({"path": "", "line": 0, "target": "", "code": "no_sources",
                       "message": "no Markdown source files found"})
    return files, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check local Markdown file links and heading anchors. No network requests.")
    parser.add_argument("paths", nargs="*", help="Markdown files or directories (default: current directory)")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="allowed link root; /links start here (default: current directory)")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="report format")
    parser.add_argument("--max-issues", type=_nonnegative, default=100, help="maximum retained diagnostics; total is always counted (default: 100)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    try:
        if not args.root.is_dir():
            raise OSError("root must be an existing directory")
        files, discovery_errors = _discover(args.paths or ["."])
        report = check_paths(files, root=args.root, max_issues=args.max_issues)
        for issue in discovery_errors:
            report["issue_count"] += 1
            if len(report["issues"]) < args.max_issues:
                report["issues"].append(issue)
        if discovery_errors:
            report["status"] = "error"
        report["truncated"] = report["issue_count"] > len(report["issues"])
    except (OSError, ValueError) as error:
        report = {"status": "error", "files_checked": 0, "links_checked": 0,
                  "links_skipped": 0, "issue_count": 1, "truncated": args.max_issues == 0,
                  "issues": ([{"path": str(args.root), "line": 0, "target": "",
                               "code": "input_error", "message": str(error)}]
                             if args.max_issues else [])}

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        for issue in report["issues"]:
            # repr keeps control characters in filenames/targets from changing terminal output.
            print(f"{issue['path']!r}:{issue['line']}: {issue['code']}: {issue['message']} ({issue['target']!r})")
        print(f"{report['status']}: {report['files_checked']} file(s), "
              f"{report['links_checked']} local link(s), {report['links_skipped']} skipped, "
              f"{report['issue_count']} issue(s)")
        if report["truncated"]:
            print(f"Showing {len(report['issues'])} issue(s); raise --max-issues to see more.")
    return {"ok": 0, "broken": 1, "error": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
