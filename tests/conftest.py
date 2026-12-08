"""Make the HA-independent modules importable without Home Assistant.

The package __init__ imports Home Assistant; register a bare package object instead so that
``stromnetzgraz.api``, ``.const`` and ``.processing`` (which have no HA imports) can be tested.
"""
import sys
import types
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "stromnetzgraz"

pkg = types.ModuleType("stromnetzgraz")
pkg.__path__ = [str(COMPONENT)]
sys.modules.setdefault("stromnetzgraz", pkg)
