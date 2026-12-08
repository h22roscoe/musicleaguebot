from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from slack_bolt import App

from ..db import session_scope
from ..models import League, Round
from ..services.giphy import fetch_gif_url
from ..services.league_service import (
    ROUND_GAP_MINUTES,
    create_league,
    create_submission,
    extend_submission_deadline,
    extend_voting_deadline,
    get_active_round,
    is_weekend,
    pause_league,
    record_votes,
    resume_league,
    skip_round,
    update_round_prompt,
)
from ..views.blocks import (
    COMMENT_BLOCK_PREFIX,
    build_round_announcement_blocks,
    build_round_prompts_modal,
)

WEEKEND_ERROR = "Pick a weekday: rounds don't start or end at weekends."


def _get_view_value(values, block_id: str) -> str | None:
    block = values.get(block_id, {})
    for action_item in block.values():
        if isinstance(action_item, dict):
            if "value" in action_item:
                return action_item["value"]
            if "selected_option" in action_item and action_item["selected_option"]:
                return action_item["selected_option"].get("value")
            if "selected_date_time" in action_item:
                return action_item["selected_date_time"]
    return None


def _get_checked_values(values, block_id: str) -> set[str]:
    block = values.get(block_id, {})
    for action_item in block.values():
        if isinstance(action_item, dict) and "selected_options" in action_item:
            return {opt["value"] for opt in action_item["selected_options"] or []}
    return set()


def _parse_epoch(val) -> datetime | None:
    if val is None:
        return None
    return datetime.fromtimestamp(int(val), tz=UTC)


def register(app: App, session_factory, scheduler):
    @app.view("league_create")
    def league_create_view(ack, body):
        values = body["view"]["state"]["values"]
        metadata = json.loads(body["view"]["private_metadata"])
        rounds_count = int(_get_view_value(values, "rounds_count") or 0)
        votes_per_player = int(_get_view_value(values, "votes_per_player") or 0)

        errors = {}
        if rounds_count <= 0:
            errors["rounds_count"] = "Enter at least 1 round."
        if rounds_count > 15:
            errors["rounds_count"] = "Maximum 15 rounds."
        if votes_per_player <= 0:
            errors["votes_per_player"] = "Enter a positive number."
        if errors:
            ack(response_action="errors", errors=errors)
            return
        metadata.update(
            {
                "league_name": _get_view_value(values, "league_name") or "Music League",
                "league_description": (
                    _get_view_value(values, "league_description") or ""
                ).strip()
                or None,
                "announce_prompts_up_front": "announce_prompts_up_front"
                in _get_checked_values(values, "kickoff_options"),
                "rounds_count": rounds_count,
                "votes_per_player": votes_per_player,
            }
        )
        modal = build_round_prompts_modal(rounds_count, metadata)
        ack(response_action="push", view=modal)

    @app.view("league_prompts")
    def league_prompts_view(ack, body, client):
        values = body["view"]["state"]["values"]
        metadata = json.loads(body["view"]["private_metadata"])
        rounds_count = metadata["rounds_count"]

        errors = {}
        round_data = []

        round1_start_at = _parse_epoch(_get_view_value(values, "start_at_1"))
        if is_weekend(round1_start_at or datetime.now(UTC)):
            errors["start_at_1"] = (
                WEEKEND_ERROR
                if round1_start_at
                else "It's the weekend, so pick a weekday start time."
            )

        for idx in range(1, rounds_count + 1):
            prompt = _get_view_value(values, f"prompt_{idx}") or f"Round {idx}"
            sub_end = _parse_epoch(_get_view_value(values, f"sub_end_at_{idx}"))
            vote_end = _parse_epoch(_get_view_value(values, f"vote_end_at_{idx}"))

            if sub_end is None:
                errors[f"sub_end_at_{idx}"] = "Required."
            if vote_end is None:
                errors[f"vote_end_at_{idx}"] = "Required."
            if sub_end and vote_end and vote_end <= sub_end:
                errors[f"vote_end_at_{idx}"] = "Must be after submission deadline."
            for block_id, when in (
                (f"sub_end_at_{idx}", sub_end),
                (f"vote_end_at_{idx}", vote_end),
            ):
                if when and is_weekend(when) and block_id not in errors:
                    errors[block_id] = WEEKEND_ERROR
            # Later rounds open ROUND_GAP_MINUTES after this one's voting closes.
            if (
                idx < rounds_count
                and vote_end
                and f"vote_end_at_{idx}" not in errors
                and is_weekend(vote_end + timedelta(minutes=ROUND_GAP_MINUTES))
            ):
                errors[f"vote_end_at_{idx}"] = (
                    "The next round would open on a weekend. Pick an earlier time."
                )

            round_data.append(
                {
                    "prompt": prompt,
                    "submission_end_at": sub_end,
                    "voting_end_at": vote_end,
                }
            )

        if errors:
            ack(response_action="errors", errors=errors)
            return

        with session_scope(session_factory) as session:
            try:
                league = create_league(
                    session,
                    channel_id=metadata["channel_id"],
                    creator_user_id=metadata["creator_user_id"],
                    name=metadata["league_name"],
                    description=metadata.get("league_description"),
                    announce_prompts_up_front=metadata.get(
                        "announce_prompts_up_front", True
                    ),
                    rounds_count=rounds_count,
                    votes_per_player=metadata["votes_per_player"],
                    round1_start_at=round1_start_at,
                    round_data=round_data,
                )
                league_id = league.id
            except Exception as exc:
                ack(
                    response_action="errors",
                    errors={"prompt_1": str(exc)},
                )
                return

        ack(response_action="clear")
        # Kickoff goes first: schedule_league announces round 1 straight away
        # if it has already started.
        try:
            scheduler.post_kickoff(league_id)
        except Exception:
            logging.getLogger(__name__).exception("Kickoff post failed")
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
        comments_by_submission = {}
        for block_id, action_values in values.items():
            if block_id.startswith(COMMENT_BLOCK_PREFIX):
                comment = (action_values.get("comment") or {}).get("value")
                submission_id = block_id.removeprefix(COMMENT_BLOCK_PREFIX)
                comments_by_submission[submission_id] = comment or ""
                continue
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
                    comments_by_submission=comments_by_submission,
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
        announcement_round_id = None
        announcement_prompt = None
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
                        announcement_round_id = round_item.id
                        announcement_prompt = round_item.prompt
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
        if action == "skip_round":
            try:
                scheduler.post_finale(metadata.get("league_id"))
            except Exception:
                logging.getLogger(__name__).exception("Finale after skip failed")
        if channel_id and announcement_ts and announcement_round_id:
            # Giphy can take up to 3s, so only call it after ack() to stay
            # inside Slack's 3-second acknowledgement window.
            gif_url = fetch_gif_url(announcement_prompt, scheduler.giphy_api_key)
            announcement_blocks = None
            with session_scope(session_factory) as session:
                round_item = session.get(Round, announcement_round_id)
                if round_item:
                    announcement_blocks = build_round_announcement_blocks(
                        round_item, gif_url
                    )
            if announcement_blocks:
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
