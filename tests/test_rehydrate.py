from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import sessionmaker

from src.models import Round
from src.services.scheduler import LeagueScheduler

from .conftest import make_league, rounds_of


class FakeSlack:
    def __init__(self):
        self.posts = []

    def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)
        return {"ts": f"100.{len(self.posts)}"}


def test_restart_closes_a_round_whose_voting_ended_while_down(session):
    # Round 1's voting ended an hour ago, while the bot was down.
    league = make_league(session, rounds=2)
    r1, r2 = rounds_of(league)
    r1.status = "voting"
    r1.voting_end_at = datetime.now(UTC) - timedelta(hours=1)
    session.commit()

    slack = FakeSlack()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    LeagueScheduler(session_factory, slack).rehydrate()

    session.expire_all()
    assert session.get(Round, r1.id).status == "closed"
    assert "Round results" in [post["text"] for post in slack.posts]


def test_restart_ignores_rounds_that_ended_long_ago(session):
    # The fixture league is in March 2026, like a round abandoned months ago:
    # catching it up now would post a burst of stale messages to its channel.
    league = make_league(session, rounds=2)
    assert rounds_of(league)[0].voting_end_at.replace(tzinfo=UTC) < datetime.now(
        UTC
    ) - timedelta(days=30)

    slack = FakeSlack()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    scheduler = LeagueScheduler(session_factory, slack)
    scheduler.rehydrate()

    assert slack.posts == []
    assert scheduler.scheduler.get_jobs() == []
    session.expire_all()
    assert [session.get(Round, r.id).status for r in rounds_of(league)] == [
        "scheduled",
        "scheduled",
    ]


def test_restart_leaves_future_rounds_to_their_scheduled_times(session):
    tomorrow = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    league = make_league(session, rounds=2, start=tomorrow)

    slack = FakeSlack()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    scheduler = LeagueScheduler(session_factory, slack)
    scheduler.rehydrate()

    assert slack.posts == []
    session.expire_all()
    assert [session.get(Round, r.id).status for r in rounds_of(league)] == [
        "scheduled",
        "scheduled",
    ]
    r1 = rounds_of(league)[0]
    assert scheduler.scheduler.get_job(f"round-{r1.id}-announce") is not None
