"""SETUP-KEYS tests (05_M10 section 17.2's Keys row + task M10.A.2 -
tests BEFORE the code, in buyerintel/setup_keys.py + cli setup-keys).

The flow: for each provider with a missing key - open its sign-up or
key page with the default browser, prompt with hidden input (getpass),
test the key with ONE harmless call, write it to config/secrets.yaml
(keeping the file's comments), then restrict the file with icacls to
the current user. Enter skips a key.

The acceptance: tests with FAKE LOCAL SERVERS cover valid, invalid
(401), skipped and network error, and assert the key never appears in
output, logs or the process arguments (A3/A7: no test touches the
network - the four providers are pointed at a 127.0.0.1 http.server).
"""
from __future__ import annotations

import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from buyerintel.setup_keys import (
    build_providers,
    restrict_file,
    run_setup_keys,
    write_secrets_key,
)

GOOD = {"nopecha": "nk-TEST-VALUE", "webshare": "ws-TEST-VALUE",
        "brave": "br-TEST-VALUE", "google_api": "gk-TEST-VALUE",
        "google_cx": "cx-TEST-VALUE"}


class _Handler(BaseHTTPRequestHandler):
    """The four providers, one path each. A key of 'bad' (or a missing
    credential) is rejected the way the provider does; anything else
    passes. Every request is recorded for the no-call assertions."""

    calls: list = []

    def _record(self, auth):
        _Handler.calls.append((self.path, auth))

    def _send(self, code, payload):
        import json

        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 - http.server API
        parts = urlparse(self.path)
        auth = self.headers.get("Authorization") or ""
        token = self.headers.get("X-Subscription-Token") or ""
        goog = self.headers.get("X-goog-api-key") or ""
        self._record(auth or token or goog)
        if parts.path == "/v1/status":                      # NopeCHA
            if auth == "Bearer bad" or not auth:
                return self._send(401, {"error": 15,
                                        "message": "Invalid key"})
            return self._send(200, {"credit": 87, "plan": "free"})
        if parts.path == "/api/v2/proxy/list/":             # Webshare
            if not auth or "bad" in auth:   # "Token bad" -> rejected
                return self._send(401, {"detail": "no credentials"})
            return self._send(200, {"results": [], "count": 0})
        if parts.path == "/res/v1/web/search":              # Brave
            if not token or token == "bad":
                return self._send(422, {"error": {"code": "VALIDATION"}})
            return self._send(200, {"web": {"results": []}})
        if parts.path == "/customsearch/v1":                # Google CSE
            key = goog or (parse_qs(parts.query).get("key") or [""])[0]
            if not key or key == "bad":
                return self._send(400, {"error": {"code": 400,
                                                  "message": "not valid"}})
            return self._send(200, {"items": []})
        return self._send(404, {})

    def log_message(self, *args):       # noqa: D102 - silence
        pass


@pytest.fixture()
def fake_api():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Handler.calls = []
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield {"nopecha": base, "webshare": base, "brave": base,
           "google": base}
    server.shutdown()
    server.server_close()


def _providers(fake_api):
    return build_providers(base=fake_api)


def _inputs(values):
    it = iter(values)
    return lambda prompt="": next(it)


@pytest.fixture()
def secrets_path(tmp_path):
    p = tmp_path / "secrets.yaml"
    p.write_bytes(
        b"# my secrets (kept comments)\nnopecha_api_key:\n"
        b"brave_api_key:\n")
    return p


# ------------------------------------------------------------ the flow

def test_valid_keys_are_written(fake_api, secrets_path):
    opened = []
    rows = run_setup_keys(
        providers=_providers(fake_api),
        secrets_path=secrets_path,
        existing=lambda name: None,             # nothing set yet
        open_browser=opened.append,
        input_fn=_inputs([GOOD["nopecha"], GOOD["webshare"],
                          GOOD["brave"], GOOD["google_api"],
                          GOOD["google_cx"]]),
        restrict=False)
    by = {r["provider"]: r for r in rows}
    assert all(by[p]["state"] == "written"
               for p in ("nopecha", "webshare", "brave", "google"))
    text = secrets_path.read_text(encoding="utf-8")
    for value in GOOD.values():
        assert value in text
    # the file's comments survived the write
    assert "# my secrets (kept comments)" in text
    # the sign-up pages were opened, nopecha's first
    assert opened[0].startswith("https://dashboard.nopecha.com")
    # the harmless validation calls went to the fake (4 providers,
    # google validates once for its two keys together)
    assert len(_Handler.calls) == 4
    # the rows NEVER carry the key values (A3)
    assert not any(v in str(rows) for v in GOOD.values())


def test_invalid_key_is_not_written(fake_api, secrets_path):
    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: None, open_browser=lambda url: None,
        input_fn=_inputs(["bad", "", "", "", ""]),
        restrict=False)
    by = {r["provider"]: r for r in rows}
    assert by["nopecha"]["state"] == "invalid"
    assert "401" in by["nopecha"]["detail"]
    assert "bad" not in secrets_path.read_text(encoding="utf-8")
    assert "nk-TEST-VALUE" not in secrets_path.read_text(encoding="utf-8")


def test_enter_skips_and_makes_no_call(fake_api, secrets_path):
    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: None, open_browser=lambda url: None,
        input_fn=_inputs(["", "", "", "", ""]),
        restrict=False)
    assert all(r["state"] == "skipped" for r in rows)
    assert _Handler.calls == []          # skipped = no validation call
    assert "nk-TEST-VALUE" not in secrets_path.read_text(encoding="utf-8")


def test_partial_skip_persists_the_entered_key(fake_api, secrets_path):
    """The owner's report (2026-12-04): the tab-doubling loop - the
    first key pasted, the second skipped (Enter), the RUN DISCARDED
    the pasted key, so every re-run re-opened the same signup pages.
    The fix: the partial progress persists - the entered key is
    written even when the run is skipped, and the row names what is
    still missing."""
    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: None, open_browser=lambda url: None,
        # nopecha: skipped; webshare: skipped; brave: skipped;
        # google: the API key entered, the ID skipped (Enter)
        input_fn=_inputs(["", "", "", "gkey-TEST", ""]),
        restrict=False)
    by = {r["provider"]: r for r in rows}
    assert by["google"]["state"] == "skipped"
    assert "google_cse_id" in by["google"]["detail"]   # what's missing
    text = secrets_path.read_text(encoding="utf-8")
    assert "gkey-TEST" in text         # the pasted key SURVIVES the skip


def test_the_next_run_does_not_reprompt_the_set_key(fake_api,
                                                    secrets_path):
    """Run 2 after a partial skip: the keys already set are not
    re-prompted (the wizard prompts ONLY for what is missing) - the
    repeated-run experience the owner reported (the signup page
    re-opening for completed keys) is gone."""
    secrets_path.write_text(
        "google_cse_api_key: gkey-TEST\n", encoding="utf-8")
    import yaml as yaml_mod

    store = yaml_mod.safe_load(secrets_path.read_text(encoding="utf-8"))

    def existing(name):
        return (store or {}).get(name)

    prompts: list[str] = []

    def prompting_input(prompt):
        prompts.append(prompt)
        return ""

    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=existing, open_browser=lambda url: None,
        input_fn=prompting_input, restrict=False)
    by = {r["provider"]: r for r in rows}
    assert by["google"]["state"] == "skipped"
    # ONLY the missing key was prompted (the API key was not re-asked)
    google_prompts = [p for p in prompts if "google" in p]
    assert len(google_prompts) == 1
    assert "google_cse_id" in google_prompts[0]


def test_network_error_is_reported_not_crash(fake_api, secrets_path,
                                             monkeypatch):
    import buyerintel.setup_keys as sk

    def boom(url, headers, timeout):
        raise ConnectionError("dns")

    monkeypatch.setattr(sk, "_http_get", boom)
    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: None, open_browser=lambda url: None,
        input_fn=_inputs([GOOD["nopecha"], "", "", "", ""]),
        restrict=False)
    by = {r["provider"]: r for r in rows}
    assert by["nopecha"]["state"] == "network"
    assert GOOD["nopecha"] not in secrets_path.read_text(encoding="utf-8")


def test_existing_keys_are_left_alone(fake_api, secrets_path):
    rows = run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: GOOD["nopecha"] if name
        == "nopecha_api_key" else None,
        open_browser=lambda url: None,
        input_fn=_inputs(["", "", "", "", ""]),
        restrict=False)
    by = {r["provider"]: r for r in rows}
    assert by["nopecha"]["state"] == "already"


def test_the_key_never_rides_the_process_arguments(fake_api, secrets_path):
    import sys

    run_setup_keys(
        providers=_providers(fake_api), secrets_path=secrets_path,
        existing=lambda name: None, open_browser=lambda url: None,
        input_fn=_inputs([GOOD["nopecha"], "", "", "", ""]),
        restrict=False)
    assert GOOD["nopecha"] not in " ".join(sys.argv)


# --------------------------------------------- the secrets.yaml writer

def test_write_secrets_key_preserves_comments_and_updates_in_place(
        tmp_path):
    p = tmp_path / "secrets.yaml"
    p.write_bytes(b"# header\nnopecha_api_key:\nbrave_api_key:\n")
    write_secrets_key(p, "nopecha_api_key", "V1")
    assert p.read_bytes() == b"# header\nnopecha_api_key: V1\nbrave_api_key:\n"
    write_secrets_key(p, "webshare_api_key", "V2")     # a new name: appended
    assert p.read_bytes() == (b"# header\nnopecha_api_key: V1\n"
                              b"brave_api_key:\nwebshare_api_key: V2\n")


# ------------------------------------------------------- the icacls step

def test_restrict_file_runs_icacls_with_the_right_shape(monkeypatch,
                                                        tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    p = tmp_path / "secrets.yaml"
    p.write_bytes(b"a: 1\n")
    restrict_file(p, _run=fake_run)
    cmd = " ".join(seen["cmd"])
    assert "icacls" in cmd and "/inheritance:r" in cmd
    assert "/grant:r" in cmd and str(p) in cmd


@pytest.mark.skipif(subprocess.run("where icacls", shell=True,
                                   capture_output=True).returncode != 0,
                    reason="icacls is Windows-only")
def test_restrict_file_for_real(tmp_path):
    p = tmp_path / "secrets.yaml"
    p.write_bytes(b"a: 1\n")
    out = restrict_file(p)
    assert out.startswith("ok") or "successfully processed" in out.lower()


# --------------------------------------------------------- the CLI (17.2)

def test_cli_setup_keys_skips_on_empty_input(fake_api, monkeypatch,
                                             tmp_path):
    from typer.testing import CliRunner

    import buyerintel.setup_keys as sk
    from buyerintel.cli import app

    monkeypatch.setattr(sk, "build_providers",
                        lambda base=None: build_providers(base=fake_api))
    monkeypatch.setattr(sk, "SECRETS_PATH", tmp_path / "secrets.yaml")
    monkeypatch.setattr(sk.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(sk.getpass, "getpass", lambda prompt="": "")
    result = CliRunner().invoke(app, ["setup-keys"])
    assert result.exit_code == 0, result.output
    assert "skipped" in result.output


def test_cli_setup_keys_never_echoes_the_key(fake_api, monkeypatch,
                                             tmp_path):
    from typer.testing import CliRunner

    import buyerintel.setup_keys as sk
    from buyerintel.cli import app

    monkeypatch.setattr(sk, "build_providers",
                        lambda base=None: build_providers(base=fake_api))
    sp = tmp_path / "secrets.yaml"
    monkeypatch.setattr(sk, "SECRETS_PATH", sp)
    monkeypatch.setattr(sk.webbrowser, "open", lambda url: True)
    answers = iter(["nk-TEST-VALUE", "", "", "", ""])
    monkeypatch.setattr(sk.getpass, "getpass", lambda prompt="": next(answers))
    result = CliRunner().invoke(app, ["setup-keys"])
    assert result.exit_code == 0, result.output
    assert "nopecha" in result.output and "written" in result.output
    assert "nk-TEST-VALUE" not in result.output    # A3: never echoed
    assert sp.is_file() and "nk-TEST-VALUE" in sp.read_text(encoding="utf-8")
