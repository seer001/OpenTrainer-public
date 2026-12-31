"""Architecture contracts for the analysis service compatibility facade."""

from __future__ import annotations

from datetime import date
from typing import Any

from opentrainer.api.services import analysis
from opentrainer.api.services import performance as performance_domain
from opentrainer.api.services import recovery as recovery_domain
from opentrainer.config import Config


def test_facade_reexports_performance_and_recovery_services() -> None:
    assert analysis.performance_shape is performance_domain.performance_shape
    assert analysis.performance_curves is performance_domain.performance_curves
    assert analysis.prognosis is performance_domain.prognosis
    assert analysis.recovery is recovery_domain.recovery
    assert analysis.recovery_history is recovery_domain.recovery_history


def test_dashboard_resolves_facade_dependencies_at_call_time(
    cfg: Config,
    monkeypatch: Any,
) -> None:
    shape = lambda config, days=90, as_of=None: {"domain": "shape"}  # noqa: E731
    prognosis = lambda config, as_of=None: {"domain": "prognosis"}  # noqa: E731
    recovery = lambda config, as_of: {"domain": "recovery"}  # noqa: E731
    captured: dict[str, Any] = {}

    def fake_build_dashboard(
        config: Config,
        from_date: date | None,
        to_date: date | None,
        **services: Any,
    ) -> dict[str, Any]:
        captured.update(services)
        return {"from": from_date, "to": to_date}

    monkeypatch.setattr(analysis, "performance_shape", shape)
    monkeypatch.setattr(analysis, "prognosis", prognosis)
    monkeypatch.setattr(analysis, "recovery", recovery)
    monkeypatch.setattr(analysis, "build_dashboard", fake_build_dashboard)

    result = analysis.dashboard(cfg, date(2026, 7, 1), date(2026, 7, 10))

    assert result == {"from": date(2026, 7, 1), "to": date(2026, 7, 10)}
    assert captured == {
        "performance_shape_service": shape,
        "prognosis_service": prognosis,
        "recovery_service": recovery,
    }
