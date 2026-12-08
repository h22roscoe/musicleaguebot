from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from src.handlers import views as view_handlers
from src.models import League
from src.services import league_service
from src.views import blocks

from .conftest import MONDAY_9AM, aware, make_league, rounds_of


class StubApp:
    """Collects handlers registered with ``@app.view(callback_id)``."""

    def __init__(self):
        self.views = {}

    def view(self, callback_id):
        def decorator(func):
            self.views[callback_id] = func
            return func

        return decorator


class RecordingClient:
    def __init__(self, events):
        self.events = events
        self.updates = []

    def chat_update(self, **kwargs):
        self.events.append("chat_update")
        self.updates.append(kwargs)

    def chat_postEphemeral(self, **kwargs):
        self.events.append("ephemeral")


def _admin_body(league_id, action, prompt=None):
    values = {"admin_action": {"value": {"selected_option": {"value": action}}}}
    if prompt is not None:
        values["prompt"] = {"value": {"value": prompt}}
    return {
        "user": {"id": "U_CREATOR"},
        "view": {
            "state": {"values": values},
            "private_metadata": json.dumps(
                {"league_id": league_id, "channel_id": "C123"}
            ),
        },
    }


def test_update_prompt_acks_before_fetching_gif(session, monkeypatch):
    league = make_league(session, rounds=1)
    r1 = rounds_of(league)[0]
    r1.status = "submission"
    r1.announcement_ts = "111.222"
    session.commit()

    events = []

    def fake_fetch_gif_url(prompt, api_key, logger=None):
        events.append(("gif", prompt))
        return "https://gif.example/new.gif"

    monkeypatch.setattr(view_handlers, "fetch_gif_url", fake_fetch_gif_url)

    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    scheduler = SimpleNamespace(giphy_api_key="key", reset_jobs=lambda: None)
    view_handlers.register(app, session_factory, scheduler)

    def ack(**kwargs):
        events.append(("ack", kwargs))

    client = RecordingClient(events)
    app.views["league_admin"](
        ack=ack,
        body=_admin_body(league.id, "update_prompt", "Songs about trains"),
        client=client,
    )

    assert events[0] == ("ack", {})
    assert events.index(("gif", "Songs about trains")) > 0
    assert len(client.updates) == 1
    update = client.updates[0]
    assert update["channel"] == "C123"
    assert update["ts"] == "111.222"
    rendered = json.dumps(update["blocks"])
    assert "Songs about trains" in rendered
    assert "https://gif.example/new.gif" in rendered


def _config_body(*, description=None, checked=True):
    values = {
        "league_name": {"value": {"value": "Office League"}},
        "rounds_count": {"value": {"value": "2"}},
        "votes_per_player": {"value": {"value": "3"}},
        "league_description": {"value": {"value": description}},
        "kickoff_options": {
            "value": {
                "selected_options": (
                    [blocks.PROMPTS_UP_FRONT_OPTION] if checked else []
                )
            }
        },
    }
    return {
        "view": {
            "state": {"values": values},
            "private_metadata": json.dumps(
                {"channel_id": "C123", "creator_user_id": "U_CREATOR"}
            ),
        }
    }


def _run_config_step(session, body):
    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    view_handlers.register(app, session_factory, SimpleNamespace())
    acks = []
    app.views["league_create"](ack=lambda **kw: acks.append(kw), body=body)
    assert acks[0]["response_action"] == "push"
    return json.loads(acks[0]["view"]["private_metadata"])


def test_config_modal_defaults_to_announcing_prompts_up_front():
    modal = blocks.build_league_config_modal({})
    kickoff = next(b for b in modal["blocks"] if b["block_id"] == "kickoff_options")
    assert kickoff["element"]["initial_options"] == [blocks.PROMPTS_UP_FRONT_OPTION]


def test_config_step_carries_description_and_kickoff_setting(session):
    metadata = _run_config_step(
        session, _config_body(description="  Songs from films \n", checked=True)
    )
    assert metadata["league_description"] == "Songs from films"
    assert metadata["announce_prompts_up_front"] is True


def test_config_step_unchecked_box_turns_off_prompts_up_front(session):
    metadata = _run_config_step(session, _config_body(checked=False))
    assert metadata["league_description"] is None
    assert metadata["announce_prompts_up_front"] is False


def _prompts_body():
    start = int(MONDAY_9AM.timestamp())
    values = {
        "start_at_1": {"value": {"selected_date_time": start}},
        "prompt_1": {"value": {"value": "Openers"}},
        "sub_end_at_1": {"value": {"selected_date_time": start + 86400}},
        "vote_end_at_1": {"value": {"selected_date_time": start + 2 * 86400}},
    }
    metadata = {
        "channel_id": "C123",
        "creator_user_id": "U_CREATOR",
        "league_name": "Office League",
        "league_description": "Films",
        "announce_prompts_up_front": False,
        "rounds_count": 1,
        "votes_per_player": 3,
    }
    return {
        "view": {
            "state": {"values": values},
            "private_metadata": json.dumps(metadata),
        }
    }


class OrderScheduler:
    def __init__(self, events, fail_kickoff=False):
        self.events = events
        self.fail_kickoff = fail_kickoff

    def post_kickoff(self, league_id):
        self.events.append("kickoff")
        if self.fail_kickoff:
            raise RuntimeError("slack down")

    def schedule_league(self, league_id):
        self.events.append("schedule")


def _create_league_via_modal(session, scheduler, events):
    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    view_handlers.register(app, session_factory, scheduler)
    app.views["league_prompts"](
        ack=lambda **kw: events.append("ack"),
        body=_prompts_body(),
        client=RecordingClient(events),
    )


def test_create_posts_kickoff_before_scheduling_rounds(session):
    events = []
    _create_league_via_modal(session, OrderScheduler(events), events)

    assert events == ["ack", "kickoff", "schedule", "ephemeral"]
    league = session.query(League).one()
    assert league.description == "Films"
    assert league.announce_prompts_up_front is False


def test_failed_kickoff_still_schedules_rounds(session):
    events = []
    _create_league_via_modal(session, OrderScheduler(events, fail_kickoff=True), events)
    assert events == ["ack", "kickoff", "schedule", "ephemeral"]


def test_submitting_votes_saves_comments(session, clock):
    league = make_league(session, rounds=1)
    r1 = rounds_of(league)[0]
    clock.advance(timedelta(hours=1))
    subs = {
        user: league_service.create_submission(
            session,
            round_id=r1.id,
            user_id=user,
            link=f"https://x/{user}",
            title=None,
            artist=None,
            description=None,
        )
        for user in ("U1", "U2", "U3")
    }
    session.commit()
    clock.set(aware(r1.voting_start_at) + timedelta(hours=1))

    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    view_handlers.register(app, session_factory, SimpleNamespace())
    values = {
        subs["U2"].id: {"points": {"value": "3"}},
        subs["U3"].id: {"points": {"value": "0"}},
        f"comment:{subs['U2'].id}": {"comment": {"value": "Loved it"}},
        f"comment:{subs['U3'].id}": {"comment": {"value": "Fun pick"}},
    }
    acks = []
    app.views["submit_votes"](
        ack=lambda **kw: acks.append(kw),
        body={
            "user": {"id": "U1"},
            "view": {"state": {"values": values}, "private_metadata": r1.id},
        },
        client=RecordingClient([]),
    )

    assert acks == [{}]
    assert league_service.get_user_comments(session, r1.id, "U1") == {
        subs["U2"].id: "Loved it",
        subs["U3"].id: "Fun pick",
    }
    assert league_service.get_user_votes(session, r1.id, "U1") == {subs["U2"].id: 3}


def test_skipping_the_last_round_asks_for_the_finale(session):
    league = make_league(session, rounds=1)
    rounds_of(league)[0].status = "submission"
    session.commit()
    events = []

    app = StubApp()
    session_factory = sessionmaker(bind=session.get_bind(), future=True)
    scheduler = SimpleNamespace(
        reset_jobs=lambda: events.append("reset"),
        post_finale=lambda league_id: events.append(("finale", league_id)),
    )
    view_handlers.register(app, session_factory, scheduler)
    app.views["league_admin"](
        ack=lambda **kw: events.append("ack"),
        body=_admin_body(league.id, "skip_round"),
        client=RecordingClient(events),
    )

    assert events[:3] == ["ack", "reset", ("finale", league.id)]
