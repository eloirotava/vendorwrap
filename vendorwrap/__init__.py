"""vendorwrap: compatibility toolkit for unmodified legacy Linux vendor drivers."""

from pathlib import Path

__version__ = "0.1.0"


def repo_root() -> Path:
    """Return the root directory containing include/vendorwrap and template/."""
    return Path(__file__).resolve().parent.parent
