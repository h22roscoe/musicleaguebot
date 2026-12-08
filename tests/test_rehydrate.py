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
    # The fixture league is in March 2026, so every deadline is in the past:
    # as if the bot was down when round 1's voting closed.
    league = make_league(session, rounds=2)
    r1, r2 = rounds_of(league)
    r1.status = "voting"
    session.commit()
    assert r1.voting_end_at.replace(tzinfo=UTC) < datetime.now(UTC)

    slack = FakeSlack()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    LeagueScheduler(session_factory, slack).rehydrate()

    session.expire_all()
    assert session.get(Round, r1.id).status == "closed"
    assert "Round results" in [post["text"] for post in slack.posts]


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
