"""Optional Rust engine bridge for F-Clipper.

The editor can use this package without a compiled extension. In that case the
same small diagnostic benchmark runs in Python and the UI remains unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass
from pkgutil import extend_path
from time import perf_counter
from typing import Any

__version__ = "0.1.0"
DEFAULT_BENCHMARK_ITERATIONS = 100_000
MAX_BENCHMARK_ITERATIONS = 10_000_000

# The source facade and a staged extension can live in separate directories
# during PyInstaller builds. Keep both package locations visible to imports.
__path__ = extend_path(__path__, __name__)

try:
    from . import _native as _loaded_native
except (ImportError, OSError):
    _loaded_native = None


@dataclass(frozen=True)
class BenchmarkResult:
    """Result from the interop smoke benchmark; it does not process media."""

    backend: str
    iterations: int
    elapsed_ms: float
    checksum: int
    fallback_reason: str | None = None


class Engine:
    """Stable Python facade that hides whether the optional Rust module loaded."""

    def __init__(self) -> None:
        self._native: Any = _loaded_native
        self._last_error: str | None = None

    def is_available(self) -> bool:
        """Return whether the compiled Rust extension imported successfully."""
        return self._native is not None

    def get_version(self) -> str:
        """Return the Rust version or a clear Python-fallback identifier."""
        if self._native is not None:
            try:
                return f"rust/{self._native.get_version()}"
            except Exception as error:
                self._last_error = _format_error(error)
        return f"python-fallback/{__version__}"

    def initialize(self) -> bool:
        """Initialize the optional engine, returning False on any extension error."""
        if self._native is None:
            return False
        try:
            initialized = bool(self._native.initialize())
            self._last_error = None
            return initialized
        except Exception as error:
            self._last_error = _format_error(error)
            self._native = None
            return False

    def run_benchmark(self, iterations: int = DEFAULT_BENCHMARK_ITERATIONS) -> BenchmarkResult:
        """Run a tiny deterministic bridge benchmark (not a media benchmark)."""
        _validate_iterations(iterations)

        fallback_reason = None
        if self._native is not None:
            try:
                result = self._native.run_benchmark(iterations)
                native_iterations, elapsed_seconds, checksum = result
                if int(native_iterations) != iterations:
                    raise RuntimeError("Rust benchmark returned an unexpected iteration count")
                self._last_error = None
                return BenchmarkResult(
                    backend="rust",
                    iterations=iterations,
                    elapsed_ms=max(0.0, float(elapsed_seconds) * 1000.0),
                    checksum=int(checksum),
                )
            except Exception as error:
                fallback_reason = _format_error(error)
                self._last_error = fallback_reason

        start = perf_counter()
        checksum = _python_benchmark(iterations)
        elapsed_ms = (perf_counter() - start) * 1000.0
        return BenchmarkResult(
            backend="python",
            iterations=iterations,
            elapsed_ms=elapsed_ms,
            checksum=checksum,
            fallback_reason=fallback_reason,
        )

    @property
    def last_error(self) -> str | None:
        """Most recent native error, when a native operation had to fall back."""
        return self._last_error


def _validate_iterations(iterations: int) -> None:
    if isinstance(iterations, bool) or not isinstance(iterations, int):
        raise TypeError("iterations must be an integer")
    if not 1 <= iterations <= MAX_BENCHMARK_ITERATIONS:
        raise ValueError(f"iterations must be between 1 and {MAX_BENCHMARK_ITERATIONS}")


def _python_benchmark(iterations: int) -> int:
    value = 0xFC1199012026
    for _ in range(iterations):
        value = (value * 6_364_136_223_846_793_005 + 1_442_695_040_888_963_407) & 0xFFFFFFFFFFFFFFFF
    return value


def _format_error(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


__all__ = ["BenchmarkResult", "Engine", "__version__"]
