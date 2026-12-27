import importlib
import pkgutil

import sections

from .pages import Section


def load_sections() -> dict[str, Section]:
    """Every section in the order of sections/__init__.py, with its pages."""
    loaded = {}
    for name in sections.TABS:
        package = importlib.import_module(f"sections.{name}")
        for module in pkgutil.iter_modules(package.__path__):
            importlib.import_module(f"sections.{name}.{module.name}")
        loaded[name] = package.section
    return loaded
