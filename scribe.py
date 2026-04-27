#!/usr/bin/env python3
"""
scribe - add missing docstrings to Python functions and classes
"""

import ast
import sys
import argparse
import textwrap
from pathlib import Path
from dataclasses import dataclass
from typing import Optional


@dataclass
class Missing:
    node_type: str   # "function" or "class"
    name: str
    lineno: int
    args: list[str]
    returns: Optional[str]
    file: Path


def get_arg_names(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    args = func.args
    names = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
    # skip self/cls — those don't need documenting
    return [n for n in names if n not in ("self", "cls")]


def get_return_annotation(func: ast.FunctionDef | ast.AsyncFunctionDef) -> Optional[str]:
    if func.returns is None:
        return None
    try:
        return ast.unparse(func.returns)
    except Exception:
        return None


def has_docstring(node) -> bool:
    """Check if the first statement of a function/class body is a string literal."""
    if not node.body:
        return False
    first = node.body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        return isinstance(first.value.value, str)
    return False


def collect_missing(tree: ast.AST, file: Path) -> list[Missing]:
    missing = []

    class Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            self._check_func(node)
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node):
            self._check_func(node)
            self.generic_visit(node)

        def _check_func(self, node):
            # skip private/dunder methods? debatable. let's include them.
            if has_docstring(node):
                return
            # skip very short functions — one-liners probably don't need docs
            if len(node.body) == 1:
                return
            args = get_arg_names(node)
            ret = get_return_annotation(node)
            missing.append(Missing(
                node_type="function",
                name=node.name,
                lineno=node.lineno,
                args=args,
                returns=ret,
                file=file,
            ))

        def visit_ClassDef(self, node):
            if not has_docstring(node):
                missing.append(Missing(
                    node_type="class",
                    name=node.name,
                    lineno=node.lineno,
                    args=[],
                    returns=None,
                    file=file,
                ))
            self.generic_visit(node)

    Visitor().visit(tree)
    return missing


def generate_docstring(m: Missing, indent: int = 4) -> str:
    """Build a template docstring for a missing item."""
    pad = " " * indent

    if m.node_type == "class":
        return f'{pad}"""{m.name}."""'

    lines = [f'{pad}"""TODO: describe {m.name}.']

    if m.args:
        lines.append("")
        lines.append(f"{pad}Args:")
        for arg in m.args:
            lines.append(f"{pad}    {arg}: TODO")

    if m.returns and m.returns not in ("None", "None"):
        lines.append("")
        lines.append(f"{pad}Returns:")
        lines.append(f"{pad}    {m.returns}: TODO")

    if len(lines) == 1:
        # no args or return, keep it a one-liner
        return f'{pad}"""TODO: describe {m.name}."""'

    lines.append(f'{pad}"""')
    return "\n".join(lines)


def apply_docstrings(file: Path, missing: list[Missing], dry_run: bool) -> int:
    """Insert docstrings into the file. Returns number of insertions."""
    if not missing:
        return 0

    lines = file.read_text().splitlines(keepends=True)

    # sort by line number in reverse so insertions don't shift subsequent indices
    missing_sorted = sorted(missing, key=lambda m: m.lineno, reverse=True)

    for m in missing_sorted:
        # find the line with the def/class statement
        def_line = m.lineno - 1  # 0-indexed

        # find the opening colon line (handles multi-line signatures)
        insert_after = def_line
        for i in range(def_line, min(def_line + 20, len(lines))):
            if lines[i].rstrip().endswith(":"):
                insert_after = i
                break

        # figure out indentation of the body
        body_indent = 4  # default
        if insert_after + 1 < len(lines):
            next_line = lines[insert_after + 1]
            stripped = next_line.lstrip()
            if stripped:
                body_indent = len(next_line) - len(stripped)

        docstring = generate_docstring(m, indent=body_indent)
        insertion = docstring + "\n"

        if dry_run:
            print(f"  {m.file.name}:{m.lineno} {m.node_type} {m.name!r}")
            print(f"    would insert: {docstring.strip()!r}")
            print()
        else:
            lines.insert(insert_after + 1, insertion)

    if not dry_run:
        file.write_text("".join(lines))

    return len(missing)


def process_file(file: Path, dry_run: bool, verbose: bool) -> int:
    try:
        source = file.read_text()
        tree = ast.parse(source, filename=str(file))
    except SyntaxError as e:
        print(f"[scribe] skipping {file}: syntax error — {e}")
        return 0

    missing = collect_missing(tree, file)
    if not missing:
        if verbose:
            print(f"[scribe] {file}: all good")
        return 0

    if verbose or dry_run:
        print(f"[scribe] {file}: {len(missing)} missing docstring(s)")

    return apply_docstrings(file, missing, dry_run=dry_run)


def find_python_files(root: Path, exclude: list[str]) -> list[Path]:
    files = []
    for path in root.rglob("*.py"):
        # skip common junk directories
        parts = path.parts
        skip = False
        for part in parts:
            if part in (".venv", "venv", "__pycache__", "node_modules", ".git", "site-packages", "dist", "build") + tuple(exclude):
                skip = True
                break
        if not skip:
            files.append(path)
    return sorted(files)


def main():
    parser = argparse.ArgumentParser(
        description="scribe - fill in missing docstrings in Python files"
    )
    parser.add_argument("path", nargs="?", default=".", help="file or directory to process")
    parser.add_argument("--dry-run", action="store_true", help="show what would be added without writing")
    parser.add_argument("--verbose", "-v", action="store_true", help="show all files checked")
    parser.add_argument("--exclude", nargs="*", default=[], help="directory names to skip")
    args = parser.parse_args()

    target = Path(args.path).resolve()

    if target.is_file():
        if not target.suffix == ".py":
            print(f"[scribe] {target} doesn't look like a Python file")
            sys.exit(1)
        files = [target]
    elif target.is_dir():
        files = find_python_files(target, args.exclude)
        print(f"[scribe] found {len(files)} Python file(s) in {target}")
    else:
        print(f"[scribe] {target} not found")
        sys.exit(1)

    total = 0
    for f in files:
        count = process_file(f, dry_run=args.dry_run, verbose=args.verbose)
        total += count

    action = "would add" if args.dry_run else "added"
    print(f"\n[scribe] {action} {total} docstring(s)")
    if total and not args.dry_run:
        print("[scribe] done — you'll want to fill in the TODOs")


if __name__ == "__main__":
    main()
