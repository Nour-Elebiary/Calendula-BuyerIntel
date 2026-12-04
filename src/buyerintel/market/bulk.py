"""The bulk-dataset connector (M10.9.11.4, the owner's adoption).

Published bulk CSV/TSV files - USDA GATS bulk downloads, FAOSTAT bulk,
any agency's dataset file - fetched over HTTP through the egress
plumbing and imported into trade_flow by DELEGATING to the tested
trademap importer (the delimiter sniff, the preamble skip, the broad
column aliases, the idempotent upserts). No new parsing lives here:
one fetch seam + the honest error handling.

The plan layer (docs/14_BOL_FULL_REACH.md layer 2): bulk datasets are
the no-quota alternative where an API is missing - one polite download
per dataset, the importer does the rest.

A7: the fetch is faked in the tests; no network in the suite.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024  # 50 MB - a bulk file, not a mirror


@dataclass
class BulkStats:
    rows_read: int = 0
    flows_created: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"bulk rows={self.rows_read} "
                f"flows_created={self.flows_created}")


def _default_fetch(url: str) -> bytes:
    from buyerintel.market.common import polite_get

    return polite_get(url).content


def import_bulk_csv(
    session,
    url: str,
    *,
    source: str = "bulk",
    default_reporter: str = "EGY",
    max_bytes: int = MAX_BYTES,
    fetch=None,
) -> BulkStats:
    """One bulk CSV/TSV download -> trade_flow, via the trademap
    importer. A fetch failure, an oversized body, or a non-CSV body is
    an honest error entry, never a crash."""
    from buyerintel.market.trademap import import_trademap_csv

    stats = BulkStats()
    fetch = fetch or _default_fetch
    try:
        data = fetch(url)
    except Exception as exc:  # noqa: BLE001 - honest, recorded
        stats.errors.append(f"fetch {url}: {str(exc)[:120]}")
        return stats
    if len(data) > max_bytes:
        stats.errors.append(f"fetch {url}: {len(data)} bytes exceeds "
                            f"the {max_bytes} budget")
        return stats
    # the importer reads a path (read_text_any handles the encodings) -
    # delegate through a temp file, reusing ALL of its tested machinery
    tmp = Path(tempfile.gettempdir()) / f"buyerintel_bulk_{abs(hash(url))}.csv"
    try:
        tmp.write_bytes(data)
        inner = import_trademap_csv(
            session, tmp, default_reporter=default_reporter, source=source)
        stats.rows_read = inner.rows_read
        stats.flows_created = inner.flows_created
        if not inner.rows_read:
            stats.errors.append(f"parse {url}: 0 rows (not a CSV/TSV "
                                "body or empty)")
        for skip in inner.skipped[:5]:
            stats.errors.append(f"parse {url}: skipped {skip}")
    except ValueError as exc:  # no CSV header found - the importer's raise
        stats.errors.append(f"parse {url}: {str(exc)[:120]}")
    except Exception as exc:  # noqa: BLE001 - corrupt body, honest
        stats.errors.append(f"parse {url}: {str(exc)[:120]}")
    finally:
        tmp.unlink(missing_ok=True)
    session.flush()
    return stats
