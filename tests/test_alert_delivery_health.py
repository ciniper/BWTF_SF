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
