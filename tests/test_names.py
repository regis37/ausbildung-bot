"""Names are whole words (CLAUDE.md): `candidate`, not `c`."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
PACKAGE = ROOT / "ausbildung_bot"
LOOP_OR_SET = re.compile(r"\{%-?\s*(?:for|set)\s+([\w\s,]+?)\s*(?:=|\bin\b)")


def python_files() -> list[Path]:
    layers = [path for path in PACKAGE.iterdir() if path.is_dir() and not path.name.startswith(".")]
    return [
        *PACKAGE.glob("*.py"), *(path for layer in layers for path in layer.rglob("*.py")),
        *(ROOT / "tests").glob("*.py"), *(ROOT / "docs").glob("*.py"),
    ]


def one_letter_names(code: str) -> list[tuple[int, str]]:
    """Line and name of each variable, argument or import alias made of one letter. `_` is the translation function."""
    found = []
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            name = node.id
        elif isinstance(node, ast.arg):
            name = node.arg
        elif isinstance(node, ast.ExceptHandler):
            name = node.name
        elif isinstance(node, ast.alias):
            name = node.asname
        else:
            continue
        if name and len(name) == 1 and name != "_":
            found.append((node.lineno, name))
    return found


def test_python_names_are_whole_words():
    found = [
        f"{path.relative_to(ROOT).as_posix()}:{line}: {name}"
        for path in python_files() for line, name in one_letter_names(path.read_text(encoding="utf-8"))
    ]
    assert found == []


def test_page_names_are_whole_words():
    found = [
        f"{page.name}: {name}"
        for page in (PACKAGE / "web" / "templates").glob("*.html")
        for names in LOOP_OR_SET.findall(page.read_text(encoding="utf-8"))
        for name in re.split(r"[\s,]+", names) if len(name) == 1 and name != "_"
    ]
    assert found == []


def test_the_check_finds_one_letter_names():
    code = "active = [c for c in candidates if c.active]\nkey = lambda e: e.score\ntry:\n    pass\nexcept OSError as x:\n    pass\n"
    assert sorted(one_letter_names(code)) == [(1, "c"), (2, "e"), (5, "x")]
    assert one_letter_names("active = [candidate for candidate in candidates]\n_ = translate\n") == []
    assert LOOP_OR_SET.findall("{% for s in summaries %}{% set u = user %}{% for key, value in rows %}") == ["s", "u", "key, value"]
