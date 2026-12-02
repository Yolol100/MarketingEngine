"""Offline source-hygiene regression check; explicit reexports are retained."""
import ast
import collections
import hashlib
import json
import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class RepositoryHygieneReview(unittest.TestCase):
    def test_source_inventory(self):
        paths = sorted(p for parent in ("marketing_engine", "scripts", "tests", "docs", "contracts")
                       for p in (ROOT / parent).rglob("*")
                       if p.is_file() and p.suffix in (".py", ".md", ".json", ".ps1"))
        paths += [ROOT / "README.md", ROOT / "pyproject.toml"]
        hashes = collections.defaultdict(list)
        repeated = collections.defaultdict(list)
        unused = []
        duplicate_defs = []
        duplicate_imports = []
        missing_links = []
        findings = []
        python_count = 0
        doc_count = 0
        json_count = 0
        for path in paths:
            rel = path.relative_to(ROOT).as_posix()
            raw = path.read_bytes()
            hashes[hashlib.sha256(raw).hexdigest()].append(rel)
            text = raw.decode("utf-8-sig")
            if path.suffix == ".json":
                json_count += 1
                def pairs(items):
                    d = {}
                    for key, val in items:
                        self.assertNotIn(key, d, rel + ": duplicate JSON key")
                        d[key] = val
                    return d
                json.loads(text, object_pairs_hook=pairs)
            elif path.suffix == ".md":
                doc_count += 1
                for target in re.findall(r"\]\(([^)\s]+)\)", text):
                    target = unquote(target.split("#", 1)[0])
                    if not target or urlsplit(target).scheme or target.startswith(("/", "<")):
                        continue
                    if not (path.parent / target).exists():
                        missing_links.append((rel, target))
            elif path.suffix == ".py":
                python_count += 1
                parsed = ast.parse(text, filename=rel)
                names = {n.id for n in ast.walk(parsed) if isinstance(n, ast.Name)}
                string_words = set()
                for n in ast.walk(parsed):
                    if isinstance(n, ast.Constant) and isinstance(n.value, str):
                        string_words.update(re.findall(r"[A-Za-z_]\w*", n.value))
                top = collections.defaultdict(list)
                imports = collections.Counter()
                for node in parsed.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        top[node.name].append(node.lineno)
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        for alias in node.names:
                            name = alias.asname or alias.name.split(".")[0]
                            key = (getattr(node, "module", None), getattr(node, "level", 0), alias.name, alias.asname)
                            imports[key] += 1
                            if (name != "*" and getattr(node, "module", None) != "__future__"
                                    and name not in names and name not in string_words
                                    and alias.asname != alias.name and path.name != "__init__.py"):
                                unused.append((rel, node.lineno, alias.name, name))
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not rel.startswith("tests/"):
                        body = node.body[1:] if ast.get_docstring(node) else node.body
                        if sum(1 for n in body for _ in ast.walk(n)) >= 22:
                            key = ast.dump(node.args) + "".join(ast.dump(n) for n in body)
                            repeated[key].append((rel, node.lineno, node.name))
                duplicate_defs.extend((rel, k, v) for k, v in top.items() if len(v) > 1)
                duplicate_imports.extend((rel, str(k), v) for k, v in imports.items() if v > 1)
                for idx, line in enumerate(text.splitlines(), 1):
                    if re.search(r"^\s*#.*\b(?:FIXME|XXX|HACK|TODO)\b", line):
                        findings.append((rel, idx, line.strip()[:140]))
        result = {
            "paths": len(paths), "python": python_count, "markdown": doc_count, "json": json_count,
            "duplicate_files": [v for v in hashes.values() if len(v) > 1],
            "duplicate_top_level_defs": duplicate_defs, "duplicate_top_level_imports": duplicate_imports,
            "broken_relative_links": missing_links, "unused_import_candidates": unused,
            "duplicate_function_bodies": [v for v in repeated.values() if len(v) > 1],
            "comment_markers": findings,
        }
        print("HYGIENE_REVIEW " + json.dumps(result, ensure_ascii=True, sort_keys=True))
        self.assertFalse(duplicate_defs)
        self.assertFalse(duplicate_imports)
        self.assertFalse(missing_links)
        self.assertFalse(result["duplicate_files"])
        self.assertFalse(unused, "Review unused imports; declare intentional reexports explicitly.")
