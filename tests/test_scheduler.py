from __future__ import annotations

import json

from sqlalchemy.orm import sessionmaker

from src.models import League
from src.services.scheduler import LeagueScheduler

from .conftest import make_league


class FakeSlack:
    def __init__(self):
        self.posts = []

    def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)
        return {"ts": f"100.{len(self.posts)}"}


def _scheduler(session, slack):
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    return LeagueScheduler(session_factory, slack)


def test_kickoff_is_posted_once_and_its_ts_saved(session):
    league = make_league(session, rounds=2)
    slack = FakeSlack()
    scheduler = _scheduler(session, slack)

    scheduler.post_kickoff(league.id)
    scheduler.post_kickoff(league.id)

    assert len(slack.posts) == 1
    post = slack.posts[0]
    assert post["channel"] == "C123"
    rendered = json.dumps(post["blocks"])
    assert "Test League is starting!" in rendered
    assert "Prompt 1" in rendered and "Prompt 2" in rendered
    session.expire_all()
    assert session.get(League, league.id).kickoff_ts == "100.1"


def test_kickoff_for_unknown_league_posts_nothing(session):
    slack = FakeSlack()
    _scheduler(session, slack).post_kickoff("missing")
    assert slack.posts == []
