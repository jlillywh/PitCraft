"""Stage V59: Static AST lint hygiene (unused imports, bare excepts, mutable defaults) & docs accuracy gate."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_v59_zero_unused_imports_bare_excepts_or_mutable_defaults():
    unused: list[str] = []
    mut_defaults: list[str] = []
    bare_excepts: list[str] = []

    for folder in ("mine", "web"):
        for p in sorted((ROOT / folder).rglob("*.py")):
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(p))

            tc_lines: set[int] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
                    for sub in ast.walk(node):
                        if hasattr(sub, "lineno"):
                            tc_lines.add(sub.lineno)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x is not None]:
                        if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                            mut_defaults.append(f"{p.name}:{node.lineno}:{node.name}")
                elif isinstance(node, ast.ExceptHandler) and node.type is None:
                    bare_excepts.append(f"{p.name}:{node.lineno}")

            imports: dict[str, int] = {}
            for node in ast.iter_child_nodes(tree):
                if getattr(node, "lineno", None) in tc_lines:
                    continue
                if isinstance(node, ast.Import):
                    for a in node.names:
                        imports[a.asname or a.name.split(".")[0]] = node.lineno
                elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
                    for a in node.names:
                        if a.name != "*":
                            imports[a.asname or a.name] = node.lineno

            used: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    used.add(node.id)
                elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    used.add(node.value.id)

            for name, lineno in sorted(imports.items(), key=lambda kv: kv[1]):
                if name not in used and not name.startswith("_"):
                    if f'"{name}"' in src or f"'{name}'" in src:
                        continue
                    unused.append(f"{p.relative_to(ROOT)}:{lineno}:{name}")

    assert unused == [], f"Unused top-level imports found: {unused}"
    assert mut_defaults == [], f"Mutable default args found: {mut_defaults}"
    assert bare_excepts == [], f"Bare except: clauses found: {bare_excepts}"


def test_v59_readme_and_how_to_play_match_actual_architecture_and_ui():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "blueprint.py" not in readme, "README must reference mine/construction.py, not nonexistent blueprint.py"
    assert "construction.py" in readme
    assert "vendor/three/" in readme
    assert "needs internet the first time" not in readme
    assert "Windows PowerShell" in readme
    assert "/api/export/" in readme

    guide = (ROOT / "HOW_TO_PLAY.md").read_text(encoding="utf-8")
    index_html = (ROOT / "web" / "templates" / "web" / "index.html").read_text(encoding="utf-8")
    assert "1x`..`60x" in guide and '<option value="60">60x</option>' in index_html
    assert "1x`..`500x" not in guide
    assert "Stage 5:" in guide
    assert "Export Full Lab Bundle (ZIP)" in guide
