"""Offline Admin rendering and backward compatibility for the alert queue."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from features.alerts import deliveries as D

NOW = datetime(2026, 12, 28, 22, 12, tzinfo=timezone.utc)
TEMPLATES = Path(__file__).resolve().parents[1] / "app/templates"
PANEL = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True,
                    undefined=StrictUndefined).get_template("alerts/_delivery_health.html")


def test_health_panel_shows_batch_and_queue_independently(monkeypatch):
    batch = dict(batch_at="2026-12-28T22:08:00Z", intended=19, queued=0, sending=0, retrying=9,
                 accepted=10, delivered=0, retried=0, failed=0, uncertain=0, deferred=0, skipped=0,
                 outstanding=10, oldest="2026-12-28T22:07:00Z", throttled_24h=9, review_24h=0)

    def read(table, params):
        assert table == "alert_delivery_health" and params["limit"] == "1"
        return [batch]

    monkeypatch.setattr(D.sb, "select", read)
    panel = PANEL.render(delivery_health=D.delivery_health(NOW))
    assert "2:08 PM Pacific" in panel and "19 intended" in panel
    assert "Retrying</dt><dd>9" in panel and "Accepted</dt><dd>10" in panel
    assert "10 outstanding" in panel and "oldest 5 min" in panel
    assert 'role="status"' in panel
    batch.update(retrying=0, accepted=0, delivered=19, retried=9, outstanding=0, oldest=None)
    panel = PANEL.render(delivery_health=D.delivery_health(NOW))
    assert "Delivered</dt><dd>19" in panel and "9 retried" in panel
    assert "9 rate-limit responses" in panel and 'role="status"' not in panel


def test_admin_without_a_queue_or_before_the_migration(monkeypatch):
    def read(table, params):
        if table == "alert_delivery_health":
            raise D.sb.SupabaseError("missing view")
        assert table == "alert_deliveries" and params["channel"] == "eq.email"
        if "send_state" in params["select"]:
            raise D.sb.SupabaseError("42703")
        assert "subject" in params["select"] and "html_body" not in params["select"]
        return [{"http_status": 201}]

    monkeypatch.setattr(D.sb, "select", read)
    assert "unavailable" in PANEL.render(delivery_health=D.delivery_health(NOW))
    assert "No automatic" in PANEL.render(delivery_health={"batch_at": None})
    assert D.status_of(D.select_status({"channel": "eq.email"}, "subject,")[0])[0] == "accepted"


@pytest.mark.parametrize("send_state,expected", [
    ("queued", "queued"), ("sending", "pending"), ("retrying", "retrying"),
    ("expired", "expired"), ("cancelled", "cancelled"), ("failed", "failed"),
    ("unknown", "unknown"),
])
def test_delivery_states_take_precedence_over_last_http_failure(send_state, expected):
    row = dict(send_state=send_state, http_status=429, next_attempt_at="2026-12-28T22:13:00Z",
               attempt_count=1, error="<untrusted>")
    assert D.status_of(row, NOW)[0] == expected
    summary = D.summarize([row], NOW)
    assert summary[expected] == 1 and summary["messages"] == 1
    event = {"log": {"event_type": "batch_delivery"}, "deliveries": [row]}
    markup = D.render_section({"summary": summary, "events": [event]}, NOW)
    assert "1 of 4 attempts" in markup and "<untrusted>" not in markup
    if send_state == "retrying":
        assert "2:13 PM" in markup and not summary["failed"]
    assert D.status_of({**row, "delivery_state": "delivered"}, NOW)[0] == "delivered"


def test_attention_list_is_independent_of_recent_log_limit(monkeypatch):
    # The problem email is in the oldest of 19 logs, outside the last 12.
    health = dict(batch_at=NOW.isoformat(), intended=19, queued=0, sending=0, retrying=0,
                  accepted=18, delivered=0, retried=0, failed=0, uncertain=1, deferred=0,
                  skipped=0, outstanding=0, oldest=None, throttled_24h=0, review_24h=1)

    def read(table, params):
        if table == "alert_delivery_health":
            return [health]
        assert table == "alert_delivery_review"
        return [dict(id=1, send_state="unknown", attempt_count=1, recipient="test-1@example.invalid",
                     sent_at=NOW.isoformat(), subject="<unsafe>", error="No response")]

    monkeypatch.setattr(D.sb, "select", read)
    panel = PANEL.render(delivery_health=D.delivery_health(NOW))
    assert "test-1@example.invalid" in panel and "No response" in panel
    assert "bwtf-delivery-1" in panel and "surfrider?message=1" in panel
    assert "&lt;unsafe&gt;" in panel and "<unsafe>" not in panel

    def unavailable(table, params):
        if table == "alert_delivery_review":
            raise D.sb.SupabaseError("sensitive details")
        return [health]

    monkeypatch.setattr(D.sb, "select", unavailable)
    panel = PANEL.render(delivery_health=D.delivery_health(NOW))
    assert "temporarily unavailable" in panel and "sensitive details" not in panel
    assert "19 intended" in panel


def test_later_bounce_is_processed_before_500_unopened_deliveries(monkeypatch):
    pages, writes, calls = [], [], []
    rows = [dict(id=i, sent_at=NOW.isoformat(), message_id=f"mid-{i}", opened_at=None,
                 delivery_state="delivered" if i <= 500 else None) for i in range(1, 502)]

    def read(table, params):
        assert table == "alert_deliveries" and params["order"] == "id.asc"
        pages.append(params.get("id"))
        after = int(params.get("id", "gt.0").split(".")[1])
        return [row for row in rows if row["id"] > after][:int(params["limit"])]

    def events(key, days):
        calls.append(days)
        return [dict(messageId="mid-1", event="opened", date=NOW.isoformat()),
                dict(messageId="mid-501", event="hardBounces", date=NOW.isoformat())]

    monkeypatch.setattr(D.sb, "select", read)
    monkeypatch.setattr(D.sb, "update", lambda table, filters, patch: writes.append((filters, patch)))
    monkeypatch.setattr(D, "brevo_key", lambda: "synthetic")
    monkeypatch.setattr(D, "_fetch_brevo_events", events)
    result = D.poll_brevo(now=NOW)
    assert pages == [None, "gt.500"] and len(calls) == 1
    assert result["candidates"] == 501 and result["updated"] == 2
    assert writes[0][0] == {"id": "eq.501"} and writes[0][1]["delivery_state"] == "hard_bounce"
    assert writes[1][0] == {"id": "eq.1"} and "opened_at" in writes[1][1]


def test_admin_lists_every_page_and_identifies_delayed_requests(monkeypatch):
    def read(table, params):
        if table == "alert_delivery_health":
            return [dict(batch_at=NOW.isoformat(), review_24h=501)]
        assert table == "alert_delivery_review"
        start = 501 if params.get("id") else 1
        return [dict(id=i, send_state="sending", sent_at=NOW.isoformat())
                for i in range(start, min(start + 500, 502))]

    monkeypatch.setattr(D.sb, "select", read)
    issues = D.delivery_health(NOW)["issues"]
    assert len(issues) == 501 and issues[0]["id"] == 501 and issues[-1]["id"] == 1
    assert "do not resend" in issues[0]["detail"]
