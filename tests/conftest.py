"""Loads the repository root (the plugin package) as `otomime_plugin`, the way Hermes loads it as `hermes_plugins.otomime`,
and gives every test its own HERMES_HOME so nothing touches ~/.hermes."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "otomime_plugin"

sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != ROOT]
sys.path.insert(0, str(ROOT / "tests"))  # test helpers such as fakemac
if PACKAGE not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    if (ROOT / "__init__.py").exists():
        spec.loader.exec_module(module)


def pytest_ignore_collect(collection_path, config):
    # The root is itself a package with relative imports: collect only tests/.
    return collection_path.resolve() != ROOT and ROOT / "tests" not in [collection_path.resolve(), *collection_path.resolve().parents]


@pytest.fixture(autouse=True)
def _hermes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes-home"))
    for name in ("OTOMIME_SOUL_SOCKET", "OTOMIME_HOME_CHANNEL", "OTOMIME_STATUS_SOCKET"):
        monkeypatch.delenv(name, raising=False)
