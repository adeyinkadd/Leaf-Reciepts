"""Evidence-aware research agent over a Relate single-file graph store."""
from .core import (Graph, Hop, Path, Refusal, TAGS, STRENGTH, TAG_STYLE,
                   DEFAULT_STORE)

__version__ = "1.0.0"
__all__ = ["Graph", "Hop", "Path", "Refusal", "TAGS", "STRENGTH", "TAG_STYLE",
           "DEFAULT_STORE", "__version__"]
