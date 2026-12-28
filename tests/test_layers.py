"""The layers of the package (docs/ARCHITECTURE.md): which one may import which."""
import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

import ausbildung_bot

PACKAGE = Path(ausbildung_bot.__file__).parent
ALLOWED = {
    "core": {"core", "config"},
    "integrations": {"integrations", "core", "config"},
    "storage": {"storage", "core", "config"},
    "services": {"services", "integrations", "storage", "core", "config"},
    "worker": {"worker", "services", "integrations", "storage", "core", "config"},
    "web": {"web", "services", "integrations", "storage", "core", "config"},
}


def imported_layers(path: Path) -> set[str]:
    package = ".".join(("ausbildung_bot", *path.relative_to(PACKAGE).parent.parts))
    layers = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package) if node.level else node.module
            names = [f"{module}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        layers |= {name.split(".")[1] for name in names if name.startswith("ausbildung_bot.")}
    return layers


@pytest.mark.parametrize("layer", ALLOWED)
def test_a_layer_imports_only_the_ones_below_it(layer):
    files = sorted((PACKAGE / layer).rglob("*.py"))
    assert files
    wrong = {path.name: extra for path in files if (extra := imported_layers(path) - ALLOWED[layer])}
    assert not wrong
