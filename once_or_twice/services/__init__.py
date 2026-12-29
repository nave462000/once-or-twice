"""Fake services. Each file in this folder describes one, and is found by itself."""

from __future__ import annotations

import importlib
import pkgutil

from ..service import Service


def all_services() -> dict[str, type[Service]]:
    """File name -> service class, for every file in this folder."""
    found = {}
    for module in pkgutil.iter_modules(__path__):
        file = importlib.import_module(f"{__name__}.{module.name}")
        found[module.name] = next(
            thing
            for thing in vars(file).values()
            if isinstance(thing, type) and issubclass(thing, Service) and thing is not Service
        )
    return found
