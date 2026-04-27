#!/usr/bin/env python3
"""
scribe - generate real docstrings for Python functions using Claude

reads Python source files, finds functions and classes missing docstrings,
sends the actual code to Claude, and writes meaningful documentation back
into the files. not stubs — actual descriptions based on what the code does.
"""

import os
import sys
import ast
import json
import argparse
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

import anthropic


@dataclass
class Target:
    node_type: str       # "function" or "class"
    name: str
    lineno: int
    end_lineno: int
    source: str          # the actual source code of this function/class
    indent: int          # indentation of the body


DOCSTRING_PROMPT = """You are a Python developer writing docstrings for existing code.

Read the following Python {node_type} and write a concise, accurate Google-style docstring.

Rules:
- Describe what it does, not how it does it
- Use the actual parameter names from the signature
- Only include Args section if there are non-trivial parameters (skip self/cls)
- Only include Returns section if it returns something meaningful
- Only include Raises section if exceptions are explicitly raised
- Keep it concise — if a function is simple, one line is fine
- Don't pad with obvious information ("This function takes x and returns y")
- Don't write "TODO" — write the actual docstring based on the code

{node_type} source:
```python
{source}
```

Return only the docstring content (without triple quotes), nothing else.
If a one-liner suffices, return just that one line. Otherwise use the multi-line format:

First line summary.

Args:
    param_name: Description.

Returns:
    Description of return value.
"""

BATCH_PROMPT = """You are a Python developer writing docstrings for existing code.

Below are {n} Python functions/classes that need docstrings. For each one, write a
concise, accurate Google-style docstring based on what the code actually does.

Rules:
- Describe what it does, not how it does it
- Only include Args/Returns/Raises if they add real value
- Keep simple functions to one line
- Don't write "TODO" or placeholder text
- Base the description on the actual implementation

Return a JSON object mapping function name to docstring content (without triple quotes):
{{
  "function_name": "docstring content here",
  ...
}}

Functions:
{functions}

Return only valid JSON.
"""


def has_docstring(node) -> bool:
    if not node.body:
        return False
    first = node.body[0]
    return (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )


def get_body_indent(source_lines: list[str], def_lineno: int) -> int:
    """Figure out the indentation of the function body."""
    # look for first non-empty line after the def
    for line in source_lines[def_lineno:]:
        stripped = line.lstrip()
        if stripped and not stripped.startswith("#"):
            return len(line) - len(stripped)
    return 4  # fallback


def collect_targets(source: str, file: Path) -> list[Target]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    lines = source.splitlines()
    targets = []

    class Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            self._check(node, "function")
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node):
            self._check(node, "function")
            self.generic_visit(node)

        def visit_ClassDef(self, node):
            self._check(node, "class")
            self.generic_visit(node)

        def _check(self, node, kind):
            if has_docstring(node):
                return
            # skip one-liners — they usually don't need docs
            if kind == "function" and hasattr(node, "end_lineno"):
                if node.end_lineno - node.lineno <= 1:
                    return

            start = node.lineno - 1
            end = getattr(node, "end_lineno", node.lineno)
            node_source = "\n".join(lines[start:end])
            body_indent = get_body_indent(lines, node.lineno)  # lineno is 1-indexed, body starts after

            targets.append(Target(
                node_type=kind,
                name=node.name,
                lineno=node.lineno,
                end_lineno=end,
                source=node_source,
                indent=body_indent,
            ))

    Visitor().visit(tree)
    return targets


def generate_docstrings_batch(client: anthropic.Anthropic, targets: list[Target]) -> dict[str, str]:
    """Send up to ~10 functions in one request to save API calls."""
    functions_text = "\n\n".join(
        f"--- {t.name} ({t.node_type}) ---\n```python\n{t.source}\n```"
        for t in targets
    )

    message = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=3000,
        messages=[{
            "role": "user",
            "content": BATCH_PROMPT.format(n=len(targets), functions=functions_text)
        }]
    )

    raw = message.content[0].text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def insert_docstrings(source: str, targets: list[Target], docstrings: dict[str, str]) -> str:
    """Insert generated docstrings into source. Works backwards to preserve line numbers."""
    lines = source.splitlines(keepends=True)
    sorted_targets = sorted(targets, key=lambda t: t.lineno, reverse=True)

    for target in sorted_targets:
        doc_content = docstrings.get(target.name)
        if not doc_content:
            continue

        # find the colon that ends the def/class signature
        insert_after = target.lineno - 1  # 0-indexed
        for i in range(target.lineno - 1, min(target.lineno + 15, len(lines))):
            if lines[i].rstrip().endswith(":"):
                insert_after = i
                break

        pad = " " * target.indent
        doc_content = doc_content.strip()

        if "\n" in doc_content:
            # multi-line
            doc_lines = doc_content.splitlines()
            formatted = f'{pad}"""{doc_lines[0]}\n'
            for dl in doc_lines[1:]:
                formatted += f"{pad}{dl}\n" if dl.strip() else "\n"
            formatted += f'{pad}"""\n'
        else:
            # single line
            formatted = f'{pad}"""{doc_content}"""\n'

        lines.insert(insert_after + 1, formatted)

    return "".join(lines)


def process_file(client: anthropic.Anthropic, file: Path, dry_run: bool, batch_size: int = 8) -> int:
    source = file.read_text(encoding="utf-8", errors="replace")
    targets = collect_targets(source, file)

    if not targets:
        return 0

    print(f"  {file.name}: {len(targets)} missing docstring(s)", flush=True)

    if dry_run:
        for t in targets:
            print(f"    line {t.lineno}: {t.node_type} '{t.name}'")
        return len(targets)

    # process in batches to avoid giant prompts
    all_docstrings = {}
    for i in range(0, len(targets), batch_size):
        batch = targets[i:i + batch_size]
        result = generate_docstrings_batch(client, batch)
        all_docstrings.update(result)

    if not all_docstrings:
        print(f"    (no docstrings generated)")
        return 0

    new_source = insert_docstrings(source, targets, all_docstrings)
    file.write_text(new_source)

    return len(all_docstrings)


def find_python_files(root: Path, exclude: list[str]) -> list[Path]:
    skip_dirs = {".venv", "venv", "__pycache__", "node_modules", ".git",
                 "site-packages", "dist", "build", ".tox", "eggs"}
    skip_dirs.update(exclude)

    files = []
    for path in root.rglob("*.py"):
        if not any(part in skip_dirs for part in path.parts):
            files.append(path)
    return sorted(files)


def main():
    parser = argparse.ArgumentParser(
        description="scribe - generate docstrings for Python code using Claude"
    )
    parser.add_argument("path", nargs="?", default=".", help="file or directory")
    parser.add_argument("--dry-run", action="store_true", help="show what would be documented without writing")
    parser.add_argument("--exclude", nargs="*", default=[], metavar="DIR")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("[scribe] ANTHROPIC_API_KEY not set")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    target = Path(args.path).resolve()

    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = find_python_files(target, args.exclude)
        print(f"[scribe] {len(files)} Python file(s) in {target}")
    else:
        print(f"[scribe] {target} not found")
        sys.exit(1)

    if args.dry_run:
        print("[scribe] dry run — no files will be modified\n")

    total = 0
    for f in files:
        count = process_file(client, f, dry_run=args.dry_run)
        total += count

    action = "would add" if args.dry_run else "added"
    print(f"\n[scribe] {action} {total} docstring(s)")


if __name__ == "__main__":
    main()
