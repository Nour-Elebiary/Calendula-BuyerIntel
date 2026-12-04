"""buyerintel/setup_keys.py - the keys wizard (05_M10 section 17.2's
Keys row + task M10.A.2).

For each provider with a missing key: open its sign-up or key page
with the default browser, prompt with hidden input (`getpass` - the
key is never echoed), test the key with ONE harmless call, write it
to config/secrets.yaml (the file's comments are kept - a text line
edit, not a re-dump), then restrict the file with icacls to the
current user. Enter skips a key.

The four validation calls (each endpoint CONFIRMED LIVE 2026-12-03,
docs/M10_CAPTURE_LOG.md):
- NopeCHA   GET <base>/v1/status   Authorization: Bearer <key>
            -> 200 with a `credit` field; 401 {"error":15,...} invalid
- Webshare  GET <base>/api/v2/proxy/list/?mode=direct&page=1&page_size=1
            Authorization: <key> (raw token - their curl examples;
            a Bearer prefix is NOT sent)
- Brave     GET <base>/res/v1/web/search?q=test&count=1
            X-Subscription-Token: <key>
- Google    GET <base>/customsearch/v1?cx=<id>&q=test&num=1
            X-goog-api-key: <key>  - the HEADER, so the key never
            rides a URL that could land in a log (A3)

A3: the key value appears in NO output, log line or process argument
(getpass for the input; the key rides only in the HTTP header - and
for Google never in the URL).
"""
from __future__ import annotations

import getpass
import logging
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

SECRETS_PATH = PROJECT_ROOT / "config" / "secrets.yaml"

VALIDATION_TIMEOUT = 15.0


def build_providers(base: dict | None = None) -> list[dict]:
    """The providers setup-keys serves (the task's four). `base`
    overrides the API base URLs (the tests point them at a local fake
    server; A7)."""
    base = base or {}
    return [
        {"name": "nopecha", "kind": "nopecha",
         "keys": ["nopecha_api_key"],
         "signup": "https://dashboard.nopecha.com/",
         "base": base.get("nopecha", "https://api.nopecha.com")},
        {"name": "webshare", "kind": "webshare",
         "keys": ["webshare_api_key"],
         "signup": "https://proxy.webshare.io/dashboard/api/keys",
         "base": base.get("webshare", "https://proxy.webshare.io")},
        {"name": "brave", "kind": "brave",
         "keys": ["brave_api_key"],
         "signup": "https://api-dashboard.search.brave.com/app/keys",
         "base": base.get("brave", "https://api.search.brave.com")},
        {"name": "google", "kind": "google",
         "keys": ["google_cse_api_key", "google_cse_id"],
         "signup": ("https://programmablesearchengine.google.com"
                    "/controlpanel/all"),
         "base": base.get("google", "https://www.googleapis.com")},
    ]


def _probe(provider: dict, keys: dict) -> tuple[str, dict]:
    """(url, headers) of the one harmless validation call - the key
    rides in a HEADER only (never a URL, A3)."""
    b = provider["base"]
    if provider["kind"] == "nopecha":
        return (f"{b}/v1/status",
                {"Authorization": f"Bearer {keys['nopecha_api_key']}"})
    if provider["kind"] == "webshare":
        return (f"{b}/api/v2/proxy/list/"
                f"?mode=direct&page=1&page_size=1",
                {"Authorization": f"Token {keys['webshare_api_key']}"})
    if provider["kind"] == "brave":
        return (f"{b}/res/v1/web/search?q=test&count=1",
                {"X-Subscription-Token": keys["brave_api_key"]})
    # google: the key in the X-goog-api-key header (verified live)
    return (f"{b}/customsearch/v1?cx="
            f"{urllib.parse.quote(keys['google_cse_id'])}&q=test&num=1",
            {"X-goog-api-key": keys["google_cse_api_key"]})


def _http_get(url: str, headers: dict, timeout: float) -> httpx.Response:
    return httpx.get(url, headers=headers, timeout=timeout)


def validate_key(provider: dict, keys: dict, *,
                 timeout: float = VALIDATION_TIMEOUT) -> tuple[bool, str]:
    """The one harmless call. (ok, detail) - the detail carries NO key
    value (A3)."""
    url, headers = _probe(provider, keys)
    try:
        resp = _http_get(url, headers, timeout)
    except Exception as exc:    # noqa: BLE001 - network is a state
        log.info("key validation could not connect: %s",
                 type(exc).__name__)
        return False, "network error (the provider did not answer)"
    if resp.status_code != 200:
        # the provider's own message says WHAT was wrong, never the key
        return False, f"rejected (HTTP {resp.status_code})"
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if provider["kind"] == "nopecha" and "credit" in data:
        return True, f"valid (credit remaining: {data['credit']})"
    return True, "valid"


# --------------------------------------------------- the secrets writer

def write_secrets_key(path: Path, name: str, value: str) -> None:
    """Set `name: value` in the secrets file KEEPING every other line
    (the comments survive): an existing `name:` line is updated in
    place (an empty value filled), a missing name is appended."""
    lines = (path.read_text(encoding="utf-8").splitlines()
             if path.is_file()
             else ["# config/secrets.yaml (gitignored; A3)"])
    prefix = f"{name}:"
    for i, line in enumerate(lines):
        if line.strip() == prefix or line.startswith(prefix):
            lines[i] = f"{name}: {value}"
            break
    else:
        lines.append(f"{name}: {value}")
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def restrict_file(path: Path, *, _run=subprocess.run) -> str:
    """Restrict the secrets file to the current user (the task's
    icacls step). Windows: icacls /inheritance:r /grant:r USER:F.
    Elsewhere: chmod 600."""
    import os
    import sys

    if sys.platform == "win32":
        cmd = ["icacls", str(path), "/inheritance:r",
               "/grant:r", f"{os.environ.get('USERNAME', '')}:F"]
        proc = _run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            return f"icacls failed (exit {proc.returncode})"
        return f"ok: restricted to the current user ({proc.stdout.strip()})"
    os.chmod(path, 0o600)
    return "ok: chmod 600"


# ------------------------------------------------------------ the flow

def run_setup_keys(*, providers: list[dict] | None = None,
                   secrets_path: Path | None = None,
                   existing=None,
                   open_browser=webbrowser.open,
                   input_fn=None,
                   restrict: bool = True) -> list[dict]:
    """The wizard. `existing(name)` -> the current value of a key
    (secrets.yaml + env); the default reads the repo's config +
    environment. Returns one row per provider:
    {provider, state: written|invalid|skipped|network|already, detail}
    - the detail NEVER carries a key value (A3)."""
    providers = providers if providers is not None else build_providers()
    secrets_path = secrets_path or SECRETS_PATH
    if existing is None:
        from buyerintel.config import get_secret

        existing = get_secret
    if input_fn is None:
        input_fn = getpass.getpass

    rows: list[dict] = []
    for provider in providers:
        names = provider["keys"]
        current = {n: existing(n) for n in names}
        if all(current.values()):
            rows.append({"provider": provider["name"],
                         "state": "already",
                         "detail": "key(s) already set - left alone"})
            continue
        open_browser(provider["signup"])
        # the keys already set are not re-prompted (the repeated-run
        # experience: the signup page re-opening for completed keys)
        values: dict[str, str] = {n: v for n, v in current.items() if v}
        skipped = False
        for n in names:
            if values.get(n):
                continue
            value = input_fn(
                f"{provider['name']} - paste {n} (Enter skips): ").strip()
            if not value:
                skipped = True
                missing = [k for k in names if not values.get(k)]
                # persist the partial progress: the keys entered this
                # session are WRITTEN even when the run is skipped -
                # discarding them made every re-run re-open the same
                # signup pages (the owner's tab-doubling report,
                # 2026-12-04)
                for k, v in values.items():
                    if not current.get(k):
                        write_secrets_key(secrets_path, k, v)
                rows.append({"provider": provider["name"],
                             "state": "skipped",
                             "detail": "Enter - skipped; still missing: "
                                       + ", ".join(missing)})
                break
            values[n] = value
        if skipped:
            continue
        ok, detail = validate_key(provider, values)
        if not ok:
            state = "network" if detail.startswith("network") else "invalid"
            rows.append({"provider": provider["name"], "state": state,
                         "detail": detail})
            continue
        for n, v in values.items():
            write_secrets_key(secrets_path, n, v)
        log.info("setup-keys: %s key written (%s)", provider["name"],
                 "valid")
        rows.append({"provider": provider["name"], "state": "written",
                     "detail": detail})
    if restrict and rows and secrets_path.is_file():
        note = restrict_file(secrets_path)
        log.info("setup-keys: secrets file permissions: %s", note)
    return rows
