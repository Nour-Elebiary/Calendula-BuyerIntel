"""The local_ocr solver rung (the owner's adoption, 2026-12-04):
ddddocr as the FIRST solver in the chain - a fully-local CAPTCHA
solver, no vendor, no key, no quota. The surface is introspected on
the installed wheel (capture log, 2026-12-04): DdddOcr(show_ad=False),
.classification(img) -> str for text CAPTCHAs, .detection(img) for
click targets, .slide_match(target, background) for sliders.

The answer validation mirrors llm_vision exactly (min/max length +
charset) - an implausible answer is a SolverError, never submitted.
A7: no network and no real ONNX inference in the suite - the tests
fake the ddddocr instance (the _import_dddd seam).
"""

from __future__ import annotations

import base64

import pytest

from buyerintel.access.types import Challenge, SolverError


def _challenge(image_b64: str | None = "QUJD", kind: str =
               "generic_image_captcha") -> Challenge:
    extra = {"image_b64": image_b64} if image_b64 else None
    return Challenge(kind=kind, page_url="https://acme.example/captcha",
                     extra=extra)


class _FakeDddd:
    """The ddddocr instance stand-in (the introspected surface)."""

    def __init__(self, answer: str = "AB12"):
        self.answer = answer

    def classification(self, img):
        return self.answer


def _solver(monkeypatch, fake=None):
    import buyerintel.access.solvers.local_ocr as mod

    monkeypatch.setattr(mod, "_import_dddd",
                        lambda: type("M", (), {"DdddOcr": lambda *a, **kw:
                                               fake or _FakeDddd()})())
    from buyerintel.access.solvers.local_ocr import LocalOcrSolver

    return LocalOcrSolver()


def test_supports_only_generic_image_captcha(monkeypatch):
    solver = _solver(monkeypatch)
    assert solver.supports(_challenge()) is True
    assert solver.supports(_challenge(kind="image_grid")) is False
    assert solver.supports(_challenge(kind="slider")) is False


def test_solve_returns_the_local_answer(monkeypatch):
    solver = _solver(monkeypatch)
    out = solver.solve(_challenge(), ctx=None)
    assert out.kind == "text"
    assert out.value == "AB12"
    assert out.provider == "local_ocr"
    assert out.ms >= 0


def test_solve_rejects_an_implausible_answer(monkeypatch):
    solver = _solver(monkeypatch, fake=_FakeDddd(answer="AB-12!"))  # charset violation
    with pytest.raises(SolverError):
        solver.solve(_challenge(), ctx=None)
    solver = _solver(monkeypatch, fake=_FakeDddd(answer=""))  # empty read
    with pytest.raises(SolverError):
        solver.solve(_challenge(), ctx=None)


def test_solve_needs_the_image(monkeypatch):
    solver = _solver(monkeypatch)
    with pytest.raises(SolverError):
        solver.solve(_challenge(image_b64=None), ctx=None)


def test_the_real_image_bytes_flow_through(monkeypatch):
    import buyerintel.access.solvers.local_ocr as mod

    seen = {}

    class _Fake(_FakeDddd):
        def classification(self, img):
            seen["img"] = img
            return "XY7"

    monkeypatch.setattr(mod, "_import_dddd",
                        lambda: type("M", (), {"DdddOcr": lambda *a, **kw:
                                               _Fake()})())
    solver = _solver(monkeypatch, fake=_Fake())
    out = solver.solve(_challenge(image_b64=base64.b64encode(
        b"\x89PNG-fake").decode()), ctx=None)
    assert out.value == "XY7"
    assert seen["img"] == b"\x89PNG-fake"


def test_build_solvers_skips_the_rung_without_the_package(monkeypatch):
    """A missing ddddocr (the captcha-local extra) = the rung stays
    unbuilt - an honest skip in the chain's details, never a crash."""
    import buyerintel.access.solvers.local_ocr as mod

    def boom():
        raise ModuleNotFoundError("No module named 'ddddocr'")

    monkeypatch.setattr(mod, "_import_dddd", boom)
    cfg = {"order": ["local_ocr", "llm_vision"],
           "providers": {"local_ocr": {"kind": "local_ocr"}}}
    from buyerintel.access.solvers.chain import build_solvers

    solvers = build_solvers(cfg, session=None)
    assert "local_ocr" not in solvers
    # and the chain walks it as an unbuilt rung (an honest skip row)
    from buyerintel.access.solvers.chain import solve as chain_solve

    out = chain_solve(None, _challenge(), cfg=cfg, solvers=solvers)
    assert out.retry_at is None
    assert "local_ocr" in out.details


def test_the_config_puts_local_ocr_first():
    """The owner's adoption: the FREE, LOCAL, quota-free solver runs
    before every vendor rung."""
    from buyerintel.config import load_yaml

    cfg = (load_yaml("access.yaml").get("captcha") or {})
    assert cfg["order"][0] == "local_ocr"
    assert "key_secret" not in (cfg["providers"].get("local_ocr") or {})
    bounds = cfg["local_ocr"]
    assert bounds["min_len"] == 1 and bounds["max_len"] >= 4
