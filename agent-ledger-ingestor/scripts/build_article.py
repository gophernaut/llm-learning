"""Expand `<!-- include path[:Sym,Sym.method] -->` markers in article/post.src.md
into fenced code copied verbatim from the source tree, and write article/post.md.

Also writes article/post-hugo.md for antonau.tech: the front matter from
article/hugo-front-matter.yaml, then the same body without the source comment
and the H1 (the theme renders the title from front matter).

Listings are whole top-level definitions or whole methods (dedented), never
fragments, so every listing in the article is real code that runs.
"""

import ast
import re
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "article" / "post.src.md"
OUT = ROOT / "article" / "post.md"
HUGO_OUT = ROOT / "article" / "post-hugo.md"
HUGO_FRONT_MATTER = ROOT / "article" / "hugo-front-matter.yaml"
MARKER = re.compile(r"^<!-- include (?P<path>[^\s:]+)(?::(?P<syms>[^\s]+))? -->$", re.M)
RUN = re.compile(r"^<!-- run (?P<cmd>.+?) -->$", re.M)


def _segment(source: str, node: ast.AST) -> str:
    lines = source.splitlines()
    start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
    return textwrap.dedent("\n".join(lines[start : node.end_lineno]))


def _find(tree: ast.Module, name: str) -> ast.AST:
    head, _, rest = name.partition(".")
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.name == head:
            break
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == head for t in targets):
                break
    else:
        raise KeyError(name)
    if not rest:
        return node
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == rest:
            return child
    raise KeyError(name)


def render_include(match: re.Match) -> str:
    path = ROOT / match["path"]
    source = path.read_text()
    if not match["syms"]:
        body = source.rstrip()
    else:
        tree = ast.parse(source)
        body = "\n\n\n".join(_segment(source, _find(tree, s)) for s in match["syms"].split(","))
    return f"```python\n# {match['path']}\n{body}\n```"


def render_run(match: re.Match) -> str:
    out = subprocess.run(match["cmd"], shell=True, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return f"```text\n$ {match['cmd'].replace(sys.executable, 'python')}\n{out.rstrip()}\n```"


if __name__ == "__main__":
    text = SRC.read_text().replace("{python}", sys.executable)
    text = text.replace("SOURCE for article/post.md. Edit this file, then run:", "GENERATED from article/post.src.md by:")
    text = MARKER.sub(render_include, text)
    text = RUN.sub(render_run, text)
    OUT.write_text(text)
    print(f"wrote {OUT} ({len(text.splitlines())} lines)")

    body = re.sub(r"\A<!--.*?-->\s*", "", text, flags=re.S)  # source comment
    body = re.sub(r"\A# [^\n]*\n\s*", "", body)  # H1: the theme prints the title
    hugo = f"---\n{HUGO_FRONT_MATTER.read_text().strip()}\n---\n\n{body}"
    HUGO_OUT.write_text(hugo)
    print(f"wrote {HUGO_OUT} ({len(hugo.splitlines())} lines)")
