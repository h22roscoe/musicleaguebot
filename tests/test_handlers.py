from __future__ import annotations

import json
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from src.handlers import views as view_handlers

from .conftest import make_league, rounds_of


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
