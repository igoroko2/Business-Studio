"""#213: a transient SMTP failure before delivery is retried by the durable queue,
while an unknown outcome after DATA is not. SQLite and PostgreSQL 16."""

from __future__ import annotations

from datetime import timedelta

from runtime.smtp_integrations import SmtpIntegrationError, SmtpTransientError, _not_performed
from tests import test_workflow_unknown_effects as base
from tests.test_workflow_unknown_effects import _effect_rows, _Mailer, _setup

engine = base.engine
blueprint = base.blueprint


def test_transient_smtp_failure_is_retried_with_backoff(blueprint, engine):
    failure = _not_performed(SmtpTransientError("Wysyłka SMTP nie powiodła się (TimeoutError)."))
    mailer = _Mailer(failures=[failure])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    assert executor.run_next_job(now=now)["status"] == "pending"
    assert _effect_rows(engine) == []
    assert executor.run_next_job(now=now + timedelta(hours=2))["status"] == "completed"
    assert len(mailer.calls) == 2


def test_smtp_failure_after_data_is_unknown_and_not_retried(blueprint, engine):
    mailer = _Mailer(
        failures=[SmtpIntegrationError("Wysyłka SMTP nie powiodła się (TimeoutError).")]
    )
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    assert executor.run_next_job(now=now)["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert job["unknown_effects"] == 1
    assert executor.run_next_job(now=now + timedelta(hours=2)) is None
    assert len(mailer.calls) == 1


def test_permanent_smtp_refusal_before_content_fails_without_retry(blueprint, engine):
    # #230: e.g. 5xx to the DATA command; nothing was sent, but retrying cannot help.
    failure = _not_performed(SmtpIntegrationError("Serwer SMTP odrzucił wiadomość (554)."))
    mailer = _Mailer(failures=[failure])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    assert executor.run_next_job(now=now)["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert not job["unknown_effects"]
    assert _effect_rows(engine) == []
    assert executor.run_next_job(now=now + timedelta(hours=2)) is None
    assert len(mailer.calls) == 1
