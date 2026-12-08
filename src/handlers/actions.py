from __future__ import annotations

from slack_bolt import App

from ..db import session_scope
from ..models import Round
from ..services.league_service import (
    get_user_comments,
    get_user_submission,
    get_user_votes,
    list_votable_submissions,
)
from ..views.blocks import build_submission_modal, build_vote_modal


def register(app: App, session_factory):
    @app.action("submit_song")
    def open_submission_modal(ack, body, client):
        ack()
        round_id = body["actions"][0]["value"]
        user_id = body["user"]["id"]
        with session_scope(session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            existing = get_user_submission(session, round_id, user_id)
            view = build_submission_modal(
                round_item.id,
                round_item.prompt,
                link=existing.link if existing else None,
                title=existing.title if existing else None,
                artist=existing.artist if existing else None,
                description=existing.description if existing else None,
            )
        client.views_open(trigger_id=body["trigger_id"], view=view)

    @app.action("vote_round")
    def open_vote_modal(ack, body, client):
        ack()
        round_id = body["actions"][0]["value"]
        user_id = body["user"]["id"]
        channel_id = body.get("channel", {}).get("id")
        with session_scope(session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            league = round_item.league
            submissions = list_votable_submissions(session, round_id, user_id)
            if not submissions:
                if channel_id:
                    client.chat_postEphemeral(
                        channel=channel_id,
                        user=user_id,
                        text="No submissions to vote on yet.",
                    )
                return
            existing_votes = get_user_votes(session, round_id, user_id)
            view = build_vote_modal(
                round_item,
                submissions,
                league.votes_per_player,
                existing_votes=existing_votes,
                existing_comments=get_user_comments(session, round_id, user_id),
            )
        client.views_open(trigger_id=body["trigger_id"], view=view)
