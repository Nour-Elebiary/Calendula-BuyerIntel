"""The unverified adapters (04_M9 s8.2, task M9.5.4).

s8.2 + R3: until a real response fixture exists, an adapter is registered,
DISABLED in engines.yaml, its status is `unverified`, and NO parser is
invented - search() raises EngineError and selftest() reports the truth
without touching the network. Each engine's detail records what actually
happened at capture time (2026-11-28).
"""

from __future__ import annotations

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)


class UnverifiedAdapter:
    """Base for engines with no fixture: truthful status, no network."""

    name = ""
    _detail = "no response fixture captured (R3)"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        raise EngineError(self.name, f"unverified: {self._detail}")

    def selftest(self) -> SelftestResult:
        return SelftestResult(
            engine=self.name,
            ok=False,
            detail=f"unverified: {self._detail}",
            status="unverified",
        )
