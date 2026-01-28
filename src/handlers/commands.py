from __future__ import annotations

from slack_bolt import App

from ..db import session_scope
from ..services.league_service import get_active_round, get_league_for_channel
from ..views.blocks import build_admin_modal, build_league_config_modal


def register(app: App, session_factory):
    @app.command("/league_create")
    def league_create(ack, body, client):
        ack()
        client.views_open(
            trigger_id=body["trigger_id"],
            view=build_league_config_modal(
                {
                    "channel_id": body["channel_id"],
                    "creator_user_id": body["user_id"],
                }
            ),
        )

    @app.command("/league_admin")
    def league_admin(ack, body, client):
        ack()
        channel_id = body["channel_id"]
        user_id = body["user_id"]
        with session_scope(session_factory) as session:
            league = get_league_for_channel(session, channel_id)
            if not league:
                client.chat_postEphemeral(
                    channel=channel_id,
                    user=user_id,
                    text="No league found for this channel.",
                )
                return
            if league.creator_user_id != user_id:
                client.chat_postEphemeral(
                    channel=channel_id,
                    user=user_id,
                    text="Only the league creator can use admin controls.",
                )
                return
            round_item = get_active_round(session, league)
            modal = build_admin_modal(
                league,
                round_item,
                {"league_id": league.id, "channel_id": channel_id},
            )
        client.views_open(trigger_id=body["trigger_id"], view=modal)
