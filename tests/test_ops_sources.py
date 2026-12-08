"""The daily look at inputs that keep failing (app/ops.py). 2026-11-13: X had refused
every read with "402 Payment Required" for a week and nothing told the owner."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import delete

from app import ops
from app.db.models import DataSource, LLMCall
from app.db.session import new_session
from app.ops import describe_failing, failing_sources, sources_alert
from tests.test_data_layer import needs_db

NOW = datetime(2026, 11, 13, 15, 0, tzinfo=UTC)


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def clean() -> None:
        with new_session() as s:
            s.execute(delete(DataSource).where(DataSource.name.like("t.%")))
            s.execute(delete(LLMCall).where(LLMCall.provider.like("t-%")))
            s.commit()

    monkeypatch.setattr(ops, "_last_alert", None)
    clean()
    yield
    clean()


def call(provider: str, hours_ago: float, ok: bool, error: str | None = None) -> None:
    with new_session() as s:
        s.add(
            LLMCall(
                ts=NOW - timedelta(hours=hours_ago),
                task="pm_2",
                provider=provider,
                model="test-model",
                prompt_name="pm",
                prompt_version=1,
                input_chars=10,
                images=0,
                input_tokens=0,
                output_tokens=0,
                cached_input_tokens=0,
                cost_usd=D(0),
                latency_ms=1,
                attempts=2,
                ok=ok,
                error=error,
            )
        )
        s.commit()


def source(name: str, *, ok_hours_ago: float | None, errors: int, error_hours_ago: float) -> None:
    with new_session() as s:
        s.add(
            DataSource(
                name=name,
                last_success_at=NOW - timedelta(hours=ok_hours_ago) if ok_hours_ago else None,
                last_error_at=NOW - timedelta(hours=error_hours_ago),
                last_error="/tweets/search/recent: HTTP 402: Payment Required",
                consecutive_errors=errors,
            )
        )
        s.commit()


@needs_db
def test_an_input_failing_for_hours_is_reported_once_a_day_and_grouped(
    db: None, _no_mail: list[tuple[str, str]]
) -> None:
    for n in range(3):  # three numbered queries of one source: one line
        source(f"t.curated.q{n}", ok_hours_ago=180 + n, errors=3632, error_hours_ago=0.05)
    source("t.hiccup", ok_hours_ago=1, errors=5, error_hours_ago=0.1)  # worked an hour ago
    source("t.retired", ok_hours_ago=400, errors=0, error_hours_ago=400)  # nobody asks any more
    source("t.gone", ok_hours_ago=900, errors=40, error_hours_ago=72)  # stopped trying
    source("t.never", ok_hours_ago=None, errors=9, error_hours_ago=0.2)  # has never worked
    with new_session() as s:
        failing = [f for f in failing_sources(s, NOW) if f["source"].startswith("t.")]
    assert [f["source"] for f in failing] == ["t.curated", "t.never"]
    curated, never = failing
    assert curated["parts"] == 3 and curated["errors_in_a_row"] == 3632
    assert curated["since"] == "2026-11-06 01:00"  # the oldest of the three
    lines = describe_failing(failing)
    assert lines[0] == (
        "t.curated (3 queries): no success since 2026-11-06 01:00 UTC, 3632 errors in a row; "
        "last answer: /tweets/search/recent: HTTP 402: Payment Required"
    )
    assert lines[1].startswith("t.never: never succeeded, 9 errors in a row")
    reported = sources_alert(NOW)
    assert {f["source"] for f in reported} >= {"t.curated", "t.never"}
    (subject, body) = _no_mail[-1]
    assert subject == "dorkbot: an input has been failing for hours"
    assert "t.curated (3 queries)" in body and "402: Payment Required" in body
    assert "t.hiccup" not in body and "t.retired" not in body and "t.gone" not in body


@needs_db
def test_no_mail_when_every_input_answers(db: None, _no_mail: list[tuple[str, str]]) -> None:
    with new_session() as s:
        s.execute(delete(DataSource))  # the test database's own leftovers
        s.execute(delete(LLMCall))
        s.commit()
    source("t.hiccup", ok_hours_ago=1, errors=5, error_hours_ago=0.1)
    assert sources_alert(NOW) == [] and _no_mail == []


CREDIT = "LLMError: openai gpt-6-astra: RateLimitError: Error code: 429 - credit_balance_exhausted"


@needs_db
def test_a_provider_out_of_credit_is_reported_after_three_refusals(
    db: None, _no_mail: list[tuple[str, str]]
) -> None:
    """2026-12-08: the OpenAI credit ran out and two agents were missing from every cycle
    for ten hours. An answer about the account does not wait six hours to be reported."""
    call("t-openai", 5, ok=True)
    call("t-openai", 2, ok=False, error=CREDIT)
    call("t-openai", 1, ok=False, error=CREDIT)
    call("t-flaky", 3, ok=False, error="LLMError: unparsable output")  # an ordinary failure,
    call("t-flaky", 2, ok=False, error="LLMError: unparsable output")  # not six hours old,
    call("t-flaky", 1, ok=False, error="LLMError: unparsable output")  # says nothing yet
    call("t-fine", 2, ok=False, error=CREDIT)
    call("t-fine", 1, ok=True)  # it answered since: nothing to report
    with new_session() as s:
        assert [f for f in failing_sources(s, NOW) if "t-" in f["source"]] == []  # two is not three
    call("t-openai", 0.5, ok=False, error=CREDIT)
    with new_session() as s:
        (f,) = [f for f in failing_sources(s, NOW) if "t-" in f["source"]]
    assert f["source"] == "model calls to t-openai (pm_2)" and f["errors_in_a_row"] == 3
    assert f["since"] == "2026-11-13 10:00" and "credit_balance_exhausted" in f["last_error"]
    sources_alert(NOW)
    assert "model calls to t-openai (pm_2)" in _no_mail[-1][1]
    # hourly checks: the same failure is mailed once a day, a new one at once
    mails = len(_no_mail)
    sources_alert(NOW + timedelta(hours=1))
    assert len(_no_mail) == mails
    for h in (8, 7.5, 7):
        call("t-slow", h, ok=False, error="LLMError: TimeoutError")  # six hours of plain failures
    sources_alert(NOW + timedelta(hours=1))
    assert len(_no_mail) == mails + 1 and "t-slow" in _no_mail[-1][1]
    call("t-openai", -25.5, ok=False, error=CREDIT)  # the bot keeps trying, it keeps being refused
    sources_alert(NOW + timedelta(hours=26))  # still out a day later: told again
    assert len(_no_mail) == mails + 2 and "t-openai" in _no_mail[-1][1]
