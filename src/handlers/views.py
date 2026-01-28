from __future__ import annotations

import json

from slack_bolt import App

from ..db import session_scope
from ..models import League, Round
from ..services.league_service import (
    create_league,
    create_submission,
    extend_submission_deadline,
    extend_voting_deadline,
    get_active_round,
    parse_start_at,
    pause_league,
    record_votes,
    resume_league,
    skip_round,
    update_round_prompt,
)
from ..views.blocks import build_round_announcement_blocks, build_round_prompts_modal


def _get_view_value(values, block_id: str) -> str | None:
    block = values.get(block_id, {})
    for action_item in block.values():
        if isinstance(action_item, dict):
            if "value" in action_item:
                return action_item["value"]
            if "selected_option" in action_item and action_item["selected_option"]:
                return action_item["selected_option"].get("value")
    return None


def register(app: App, session_factory, scheduler):
    @app.view("league_create")
    def league_create_view(ack, body):
        values = body["view"]["state"]["values"]
        metadata = json.loads(body["view"]["private_metadata"])
        rounds_count = int(_get_view_value(values, "rounds_count") or 0)
        votes_per_player = int(_get_view_value(values, "votes_per_player") or 0)
        submission_duration = int(_get_view_value(values, "submission_duration") or 0)
        voting_duration = int(_get_view_value(values, "voting_duration") or 0)

        errors = {}
        if rounds_count <= 0:
            errors["rounds_count"] = "Enter at least 1 round."
        if votes_per_player <= 0:
            errors["votes_per_player"] = "Enter a positive number."
        if submission_duration <= 0:
            errors["submission_duration"] = "Enter a positive number."
        if voting_duration <= 0:
            errors["voting_duration"] = "Enter a positive number."
        if errors:
            ack(response_action="errors", errors=errors)
            return
        metadata.update(
            {
                "league_name": _get_view_value(values, "league_name") or "Music League",
                "rounds_count": rounds_count,
                "votes_per_player": votes_per_player,
                "submission_duration": submission_duration,
                "voting_duration": voting_duration,
                "start_at": _get_view_value(values, "start_at"),
            }
        )
        modal = build_round_prompts_modal(rounds_count, metadata)
        ack(response_action="push", view=modal)

    @app.view("league_prompts")
    def league_prompts_view(ack, body, client):
        values = body["view"]["state"]["values"]
        metadata = json.loads(body["view"]["private_metadata"])
        prompts = []
        for idx in range(1, metadata["rounds_count"] + 1):
            prompt = _get_view_value(values, f"prompt_{idx}") or f"Round {idx}"
            prompts.append(prompt)

        with session_scope(session_factory) as session:
            try:
                league = create_league(
                    session,
                    channel_id=metadata["channel_id"],
                    creator_user_id=metadata["creator_user_id"],
                    name=metadata["league_name"],
                    rounds_count=metadata["rounds_count"],
                    votes_per_player=metadata["votes_per_player"],
                    submission_duration_minutes=metadata["submission_duration"],
                    voting_duration_minutes=metadata["voting_duration"],
                    start_at=parse_start_at(metadata.get("start_at")),
                    prompts=prompts,
                )
                league_id = league.id
            except Exception as exc:
                ack(
                    response_action="errors",
                    errors={"prompt_1": str(exc)},
                )
                return

        ack(response_action="clear")
        scheduler.schedule_league(league_id)
        client.chat_postEphemeral(
            channel=metadata["channel_id"],
            user=metadata["creator_user_id"],
            text="League created and rounds scheduled.",
        )

    @app.view("submit_song")
    def submit_song_view(ack, body, client):
        values = body["view"]["state"]["values"]
        round_id = body["view"]["private_metadata"]
        user_id = body["user"]["id"]
        link = _get_view_value(values, "link") or ""
        title = _get_view_value(values, "title")
        artist = _get_view_value(values, "artist")
        description = _get_view_value(values, "description")
        if not link.strip():
            ack(response_action="errors", errors={"link": "Link is required."})
            return

        channel_id = None
        try:
            with session_scope(session_factory) as session:
                round_item = session.get(Round, round_id)
                if not round_item:
                    raise ValueError("Round not found.")
                channel_id = round_item.league.channel_id
                create_submission(
                    session,
                    round_id=round_id,
                    user_id=user_id,
                    link=link,
                    title=title,
                    artist=artist,
                    description=description,
                )
        except Exception as exc:
            ack(
                response_action="errors",
                errors={"link": str(exc)},
            )
            return

        ack()
        if channel_id:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="Submission received!",
            )

    @app.view("submit_votes")
    def submit_votes_view(ack, body, client):
        round_id = body["view"]["private_metadata"]
        user_id = body["user"]["id"]
        values = body["view"]["state"]["values"]
        votes_by_submission = {}
        for block_id, action_values in values.items():
            action = action_values.get("points")
            if not action:
                continue
            raw_value = action.get("value", "0").strip()
            try:
                points = int(raw_value)
            except ValueError:
                ack(response_action="errors", errors={block_id: "Use a number."})
                return
            if points < 0:
                ack(response_action="errors", errors={block_id: "Use 0 or more."})
                return
            votes_by_submission[block_id] = points

        channel_id = None
        try:
            with session_scope(session_factory) as session:
                round_item = session.get(Round, round_id)
                if not round_item:
                    raise ValueError("Round not found.")
                channel_id = round_item.league.channel_id
                record_votes(
                    session,
                    round_id=round_id,
                    voter_user_id=user_id,
                    votes_by_submission=votes_by_submission,
                    votes_per_player=round_item.league.votes_per_player,
                )
        except Exception as exc:
            error_block = next(iter(values.keys()), "points")
            ack(response_action="errors", errors={error_block: str(exc)})
            return

        ack()
        if channel_id:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="Thanks for voting!",
            )

    @app.view("league_admin")
    def league_admin_view(ack, body, client):
        values = body["view"]["state"]["values"]
        metadata = json.loads(body["view"]["private_metadata"])
        action = _get_view_value(values, "admin_action")
        minutes_raw = _get_view_value(values, "minutes")
        prompt = _get_view_value(values, "prompt")

        if not action:
            ack(response_action="errors", errors={"admin_action": "Pick an action."})
            return

        minutes = None
        if minutes_raw:
            try:
                minutes = int(minutes_raw.strip())
            except ValueError:
                ack(response_action="errors", errors={"minutes": "Use a number."})
                return
            if minutes <= 0:
                ack(
                    response_action="errors",
                    errors={"minutes": "Use a positive number."},
                )
                return

        channel_id = metadata.get("channel_id")
        user_id = body["user"]["id"]

        message = None
        announcement_ts = None
        announcement_blocks = None
        try:
            with session_scope(session_factory) as session:
                league = session.get(League, metadata.get("league_id"))
                if not league:
                    raise ValueError("League not found.")
                if league.creator_user_id != user_id:
                    raise ValueError("Only the league creator can use admin controls.")

                round_item = get_active_round(session, league)

                if action == "pause":
                    pause_league(league)
                    message = "League paused."
                elif action == "resume":
                    resume_league(session, league)
                    message = "League resumed."
                elif action == "extend_submission":
                    if not round_item:
                        raise ValueError("No active round to extend.")
                    if minutes is None:
                        raise ValueError("Minutes are required for extension.")
                    extend_submission_deadline(session, league, round_item, minutes)
                    message = f"Extended submission deadline by {minutes} minutes."
                elif action == "extend_voting":
                    if not round_item:
                        raise ValueError("No active round to extend.")
                    if minutes is None:
                        raise ValueError("Minutes are required for extension.")
                    extend_voting_deadline(session, league, round_item, minutes)
                    message = f"Extended voting deadline by {minutes} minutes."
                elif action == "skip_round":
                    if not round_item:
                        raise ValueError("No active round to skip.")
                    skip_round(session, league, round_item)
                    message = f"Skipped round {round_item.number}."
                elif action == "update_prompt":
                    if not round_item:
                        raise ValueError("No active round to update.")
                    if not prompt:
                        raise ValueError("Prompt text is required.")
                    update_round_prompt(round_item, prompt.strip())
                    message = f"Updated prompt for round {round_item.number}."
                    if round_item.announcement_ts:
                        announcement_ts = round_item.announcement_ts
                        announcement_blocks = build_round_announcement_blocks(round_item)
                else:
                    raise ValueError("Unknown admin action.")
        except Exception as exc:
            ack(response_action="errors", errors={"admin_action": str(exc)})
            return

        ack()
        if action in {
            "pause",
            "resume",
            "extend_submission",
            "extend_voting",
            "skip_round",
        }:
            scheduler.reset_jobs()
        if channel_id and announcement_ts and announcement_blocks:
            client.chat_update(
                channel=channel_id,
                ts=announcement_ts,
                text="Round announcement",
                blocks=announcement_blocks,
            )
        if channel_id and message:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text=message,
            )
