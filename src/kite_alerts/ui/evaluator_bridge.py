"""Single import point for the signal evaluator, so UI alert profiles can
inject a stub in tests without patching the strategy package globally.
"""

from __future__ import annotations

from ..strategy.evaluator import evaluate

__all__ = ["evaluate"]
