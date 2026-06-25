from __future__ import annotations

import logging
import os

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .config import get_settings
from .db import create_engine_from_settings, get_session_factory
from .handlers import actions, commands, views
from .models import Base
from .services.scheduler import LeagueScheduler


def create_app():
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)

    app = App(
        token=settings.slack_bot_token, signing_secret=settings.slack_signing_secret
    )

    engine = create_engine_from_settings(settings)
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)

    scheduler = LeagueScheduler(
        session_factory,
        app.client,
        giphy_api_key=settings.giphy_api_key,
        logger=logging.getLogger("scheduler"),
    )
    scheduler.start()
    scheduler.rehydrate()

    commands.register(app, session_factory)
    actions.register(app, session_factory)
    views.register(app, session_factory, scheduler)

    return app, settings


def main():
    app, settings = create_app()
    if settings.slack_app_token:
        handler = SocketModeHandler(app, settings.slack_app_token)
        handler.start()
    else:
        port = int(os.environ.get("PORT", "3000"))
        app.start(port=port)


if __name__ == "__main__":
    main()
