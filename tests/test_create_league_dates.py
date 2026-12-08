from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from src.handlers import views as view_handlers
from src.models import League

from .conftest import MONDAY_9AM
from .test_handlers import StubApp

DAY = timedelta(days=1)
SATURDAY_9AM = MONDAY_9AM + 5 * DAY


def _picker(when):
    return {"value": {"selected_date_time": int(when.timestamp())}} if when else {}


def _submit(session, rounds, start=MONDAY_9AM):
    """Submit the round-prompts modal. rounds is [(submission_end, voting_end)]."""
    values = {"start_at_1": _picker(start)}
    for idx, (sub_end, vote_end) in enumerate(rounds, start=1):
        values[f"prompt_{idx}"] = {"value": {"value": f"Prompt {idx}"}}
        values[f"sub_end_at_{idx}"] = _picker(sub_end)
        values[f"vote_end_at_{idx}"] = _picker(vote_end)
    metadata = {
        "channel_id": "C123",
        "creator_user_id": "U_CREATOR",
        "league_name": "Office League",
        "rounds_count": len(rounds),
        "votes_per_player": 3,
    }
    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    scheduler = SimpleNamespace(
        post_kickoff=lambda league_id: None, schedule_league=lambda league_id: None
    )
    view_handlers.register(app, session_factory, scheduler)
    acks = []
    app.views["league_prompts"](
        ack=lambda **kw: acks.append(kw),
        body={
            "view": {
                "state": {"values": values},
                "private_metadata": json.dumps(metadata),
            }
        },
        client=SimpleNamespace(chat_postEphemeral=lambda **kw: None),
    )
    return acks[0]


def test_weekday_schedule_is_accepted(session):
    ack = _submit(session, [(MONDAY_9AM + 2 * DAY, MONDAY_9AM + 3 * DAY)])
    assert ack == {"response_action": "clear"}
    assert session.query(League).count() == 1


def test_weekend_deadlines_are_rejected(session):
    ack = _submit(
        session,
        [
            (MONDAY_9AM + 2 * DAY, MONDAY_9AM + 3 * DAY),
            (MONDAY_9AM + 4 * DAY, SATURDAY_9AM),
            (SATURDAY_9AM + 2 * DAY, SATURDAY_9AM + 3 * DAY),
        ],
    )
    assert ack["response_action"] == "errors"
    assert set(ack["errors"]) == {"vote_end_at_2"}
    assert "weekday" in ack["errors"]["vote_end_at_2"]
    assert session.query(League).count() == 0


def test_weekend_start_is_rejected(session):
    ack = _submit(
        session,
        [(SATURDAY_9AM + 3 * DAY, SATURDAY_9AM + 4 * DAY)],
        start=SATURDAY_9AM,
    )
    assert set(ack["errors"]) == {"start_at_1"}


def test_no_start_time_at_the_weekend_is_rejected(session, monkeypatch):
    class SaturdayDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return SATURDAY_9AM

    monkeypatch.setattr(view_handlers, "datetime", SaturdayDatetime)
    ack = _submit(
        session, [(SATURDAY_9AM + 3 * DAY, SATURDAY_9AM + 4 * DAY)], start=None
    )
    assert "weekday start time" in ack["errors"]["start_at_1"]


def test_voting_close_late_friday_is_rejected_when_another_round_follows(session):
    friday_late = datetime(2026, 3, 6, 23, 58, tzinfo=UTC)
    ack = _submit(
        session,
        [
            (MONDAY_9AM + 2 * DAY, friday_late),
            (friday_late + 4 * DAY, friday_late + 5 * DAY),
        ],
    )
    assert set(ack["errors"]) == {"vote_end_at_1"}
    assert "next round would open on a weekend" in ack["errors"]["vote_end_at_1"]


def test_voting_close_late_friday_is_fine_for_the_last_round(session):
    friday_late = datetime(2026, 3, 6, 23, 58, tzinfo=UTC)
    ack = _submit(session, [(MONDAY_9AM + 2 * DAY, friday_late)])
    assert ack == {"response_action": "clear"}
