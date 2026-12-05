"""Bug detectors.

Adding one means a class and a registry entry; the loop does not change (NFR-12)."""

from collections.abc import Callable, Iterable

from bughunter_agent.detectors.base import (
    BaseDetector,
    Detector,
    DetectorConfig,
    RunContext,
    StepContext,
)
from bughunter_agent.detectors.console import ConsoleErrorDetector
from bughunter_agent.detectors.layout import LayoutDetector
from bughunter_agent.detectors.network import BrokenLinkDetector, NetworkErrorDetector
from bughunter_agent.detectors.performance import PerformanceDetector
from bughunter_agent.detectors.validation import ValidationDetector
from bughunter_agent.detectors.visual import VisualDetector
from bughunter_agent.models import BugCategory

REGISTRY: dict[BugCategory, list[Callable[[], Detector]]] = {
    BugCategory.CONSOLE: [ConsoleErrorDetector],
    BugCategory.NETWORK: [NetworkErrorDetector, BrokenLinkDetector],
    BugCategory.PERFORMANCE: [PerformanceDetector],
    BugCategory.VISUAL: [LayoutDetector, VisualDetector],
    BugCategory.VALIDATION: [ValidationDetector],
}


def build(categories: Iterable[BugCategory | str]) -> list[Detector]:
    """Fresh detector instances for the selected categories (detectors keep per-run state)."""
    return [factory() for c in categories for factory in REGISTRY[BugCategory(c)]]


__all__ = [
    "REGISTRY",
    "BaseDetector",
    "Detector",
    "DetectorConfig",
    "RunContext",
    "StepContext",
    "build",
]
