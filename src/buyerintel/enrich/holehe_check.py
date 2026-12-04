"""enrich/holehe_check.py - the email-registration OSINT check (the
owner's override, 2026-12-04: holehe ADOPTED - previously skipped; the
risk is recorded in DECISIONS).

holehe checks whether an email is registered on ~120 services by
driving each service's own password-recovery endpoint. It accesses NO
account (no credentials, no reset is completed) - but the services see
recovery attempts for the checked address. The owner accepted that
trade for the accuracy gain: a `registered` email is real active-mail
evidence, far beyond syntax + MX.

The boundary the pipeline keeps (same spirit as the paid-tool gate):
the sweep runs in the ENRICH_DEEP stage (tiers whose deep stage runs),
on the company's UNVERIFIED emails only (published/verified contacts
need no evidence), bounded by `emails_per_run` (the budget guard for
the ~120-requests-per-email cost, NOT a cap on what one email's check
does). A holehe `exists` hit raises the contact's confidence and marks
it `registered`; a miss changes NOTHING (never fake verification).

The package is an OPTIONAL dependency (`osint` extra). Missing ->
`missing_package: True` with zero results - an honest skip, never a
crash and never a silent one (the deep stage's result carries the
counts).

The library surface (introspected on the installed source,
2026-12-04): `holehe.core.import_submodules("holehe.modules")` -> the
module dict; `core.get_functions(modules)` -> the async site
functions; each takes `(email, client, out)` and appends dicts
{name, domain, method, rateLimit, exists, ...}; the client is an
httpx.AsyncClient(timeout=...); the modules run concurrently under
trio.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def _import_holehe():
    """The lazy import seam (monkeypatched in the tests)."""
    import holehe.core  # noqa: F401 - the import IS the check

    return holehe.core


def _site_functions(core, *, only: list[str] | None = None) -> list:
    """holehe's site functions; `only` (service names) narrows the
    sweep when the caller wants a subset."""
    modules = core.import_submodules("holehe.modules")
    functions = core.get_functions(modules)
    if only:
        wanted = {n.casefold() for n in only}
        functions = [f for f in functions
                     if getattr(f, "__name__", "").casefold() in wanted]
    return functions


def check_email_services(email: str, *, site_functions: list | None = None,
                         only: list[str] | None = None,
                         timeout_s: float = 10.0) -> dict:
    """One email against holehe's site list. Returns the summary dict:
    {checked, exists_on (sorted domains), rate_limited, errors,
    missing_package}. A site function that raises is an error row -
    never kills the sweep (the launch_module contract)."""
    summary = {"checked": 0, "exists_on": [], "rate_limited": 0,
               "errors": 0, "missing_package": False}
    try:
        core = _import_holehe()
    except ModuleNotFoundError:
        log.info("holehe not installed (the osint extra) - the email "
                 "sweep is skipped for %s", email)
        summary["missing_package"] = True
        return summary

    functions = site_functions
    if functions is None:
        import httpx
        import trio

        functions = _site_functions(core, only=only)

        async def _real_sweep():
            out: list[dict] = []
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                async with trio.open_nursery() as nursery:
                    for fn in functions:
                        nursery.start_soon(core.launch_module, fn, email,
                                           client, out)
            return out

        rows = trio.run(_real_sweep)
    else:
        # the fake path (tests): the launch_module contract (one bad
        # site is an error row, never a crashed sweep) without holehe's
        # own domain-name lookup (its handler indexes its site dict by
        # the function name - the fake names are not in it)
        import trio

        async def _run_one(fn, email, out):
            try:
                await fn(email, None, out)
            except Exception:  # noqa: BLE001 - mirror launch_module
                out.append({"name": getattr(fn, "__name__", "?"),
                            "domain": None, "method": "register",
                            "frequent_rate_limit": False, "rateLimit": False,
                            "exists": None, "emailrecovery": None,
                            "phoneNumber": None, "others": None})

        async def _fake_sweep():
            out: list[dict] = []
            async with trio.open_nursery() as nursery:
                for fn in functions:
                    nursery.start_soon(_run_one, fn, email, out)
            return out

        rows = trio.run(_fake_sweep)

    summary["checked"] = len(rows)
    domains = []
    for row in rows:
        if row.get("rateLimit"):
            summary["rate_limited"] += 1
        elif row.get("exists") is True and row.get("domain"):
            domains.append(str(row["domain"]).casefold())
        elif row.get("exists") is None and not row.get("rateLimit"):
            summary["errors"] += 1
    summary["exists_on"] = sorted(set(domains))
    return summary


def apply_registration_evidence(session, company, summary: dict,
                                contacts: list) -> int:
    """Raise the checked contacts on a holehe hit: the newest
    `registered` status + the confidence floor of 0.7 (the same floor
    the published contacts carry). A miss changes NOTHING. Returns the
    number of contacts updated."""
    if not summary.get("exists_on"):
        return 0
    updated = 0
    for contact in contacts:
        if contact.kind != "email":
            continue
        if contact.verified_status == "registered":
            continue
        contact.verified_status = "registered"
        contact.confidence = max(float(contact.confidence or 0.0), 0.7)
        updated += 1
    session.flush()
    return updated
