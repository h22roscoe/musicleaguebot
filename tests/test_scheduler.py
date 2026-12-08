from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy.orm import sessionmaker

from src.models import League, Round
from src.services import league_service as ls
from src.services.scheduler import LeagueScheduler

from .conftest import aware, make_league, rounds_of


class FakeSlack:
    def __init__(self, fail_threads=False):
        self.posts = []
        self.fail_threads = fail_threads

    def chat_postMessage(self, **kwargs):
        if self.fail_threads and "thread_ts" in kwargs:
            raise RuntimeError("slack down")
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


def _closed_round_with_comments(session, clock):
    # Two rounds, so ending round 1 doesn't also post the finale.
    league = make_league(session, rounds=2)
    r1 = rounds_of(league)[0]
    clock.advance(timedelta(hours=1))
    subs = {
        user: ls.create_submission(
            session,
            round_id=r1.id,
            user_id=user,
            link=f"https://x/{user}",
            title=f"{user} song",
            artist=f"{user} artist",
            description=None,
        )
        for user in ("U1", "U2", "U3")
    }
    session.commit()
    clock.set(aware(r1.voting_start_at) + timedelta(hours=1))
    # U3's song wins; U2's song gets no points but does get a comment.
    for voter, comments in (
        ("U1", {"U2": "Cheeky", "U3": "Winner"}),
        ("U2", {"U3": "Agreed"}),
    ):
        ls.record_votes(
            session,
            round_id=r1.id,
            voter_user_id=voter,
            votes_by_submission={subs["U3"].id: 3},
            votes_per_player=3,
            comments_by_submission={subs[u].id: c for u, c in comments.items()},
        )
    r1.status = "voting"
    session.commit()
    return r1


def test_end_round_threads_anonymous_comments_under_results(session, clock):
    r1 = _closed_round_with_comments(session, clock)
    slack = FakeSlack()

    _scheduler(session, slack)._end_round(r1.id)

    results, *replies = slack.posts
    assert "thread_ts" not in results
    assert [r["thread_ts"] for r in replies] == ["100.1", "100.1"]
    first, second = (json.dumps(r["blocks"]) for r in replies)
    assert "U3 song" in first and "Winner" in first and "Agreed" in first
    assert "U2 song" in second and "Cheeky" in second
    for reply in replies:
        for voter in ("U1", "U2"):
            assert f"<@{voter}>" not in json.dumps(reply["blocks"])
    session.expire_all()
    assert session.get(Round, r1.id).status == "closed"


def test_round_still_closes_when_comment_thread_fails(session, clock):
    r1 = _closed_round_with_comments(session, clock)
    slack = FakeSlack(fail_threads=True)

    _scheduler(session, slack)._end_round(r1.id)

    assert len(slack.posts) == 1
    session.expire_all()
    closed = session.get(Round, r1.id)
    assert closed.status == "closed"
    assert closed.results_ts == "100.1"


def test_end_round_without_comments_posts_no_thread(session, clock):
    league = make_league(session, rounds=2)
    r1 = rounds_of(league)[0]
    r1.status = "voting"
    session.commit()
    slack = FakeSlack()

    _scheduler(session, slack)._end_round(r1.id)

    assert len(slack.posts) == 1


class FailingFinaleSlack(FakeSlack):
    def chat_postMessage(self, **kwargs):
        if kwargs.get("text", "").endswith("is over!"):
            raise RuntimeError("slack down")
        return super().chat_postMessage(**kwargs)


def _league_with_last_round_voting(session, rounds=2):
    league = make_league(session, rounds=rounds)
    *earlier, last = rounds_of(league)
    for round_item in earlier:
        round_item.status = "closed"
    last.status = "voting"
    session.commit()
    return league, last


def test_ending_the_last_round_posts_finale_and_finishes_league(session):
    league, last = _league_with_last_round_voting(session)
    slack = FakeSlack()

    _scheduler(session, slack)._end_round(last.id)

    assert [p["text"] for p in slack.posts] == [
        "Round results",
        "Test League is over!",
    ]
    session.expire_all()
    assert session.get(League, league.id).status == "finished"


def test_ending_an_earlier_round_does_not_finish_league(session):
    league = make_league(session, rounds=2)
    r1 = rounds_of(league)[0]
    r1.status = "voting"
    session.commit()
    slack = FakeSlack()

    _scheduler(session, slack)._end_round(r1.id)

    assert [p["text"] for p in slack.posts] == ["Round results"]
    session.expire_all()
    assert session.get(League, league.id).status == "active"


def test_finale_after_skipping_the_last_round(session):
    league, last = _league_with_last_round_voting(session)
    last.status = "skipped"
    session.commit()
    slack = FakeSlack()
    scheduler = _scheduler(session, slack)

    scheduler.post_finale(league.id)
    scheduler.post_finale(league.id)

    assert [p["text"] for p in slack.posts] == ["Test League is over!"]
    session.expire_all()
    assert session.get(League, league.id).status == "finished"


def test_league_finishes_even_if_finale_post_fails(session):
    league, last = _league_with_last_round_voting(session)
    slack = FailingFinaleSlack()

    _scheduler(session, slack)._end_round(last.id)

    assert [p["text"] for p in slack.posts] == ["Round results"]
    session.expire_all()
    assert session.get(League, league.id).status == "finished"
    assert session.get(Round, last.id).status == "closed"
