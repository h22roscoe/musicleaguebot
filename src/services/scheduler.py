from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from ..db import session_scope
from ..models import League, Round
from ..views.blocks import (
    build_finale_blocks,
    build_kickoff_blocks,
    build_results_blocks,
    build_round_announcement_blocks,
    build_song_comment_blocks,
    build_voting_post_blocks,
)
from .giphy import fetch_gif_url
from .league_service import (
    compute_leaderboard,
    compute_league_stats,
    compute_round_scores,
    finish_league,
    league_is_complete,
    list_pending_voters,
    list_round_comments,
    list_submissions_for_voting,
)

REMINDER_OFFSETS = [timedelta(hours=24), timedelta(hours=1)]

# On restart, only catch up rounds whose voting ended this recently. Older ones
# are left over from abandoned leagues, and posting their results now would
# only confuse a channel that moved on long ago.
CATCH_UP_WINDOW = timedelta(days=2)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class LeagueScheduler:
    def __init__(self, session_factory, slack_client, giphy_api_key=None, logger=None):
        self.session_factory = session_factory
        self.slack_client = slack_client
        self.giphy_api_key = giphy_api_key
        self.scheduler = BackgroundScheduler(timezone=UTC)
        self.logger = logger or logging.getLogger(__name__)

    def start(self):
        if not self.scheduler.running:
            self.scheduler.start()

    def shutdown(self):
        if self.scheduler.running:
            self.scheduler.shutdown()

    def schedule_league(self, league_id: str):
        if not league_id:
            return
        with session_scope(self.session_factory) as session:
            league = session.get(League, league_id)
            if not league:
                return
            if league.status != "active":
                return
            for round_item in league.rounds:
                self.schedule_round(round_item)

    def post_kickoff(self, league_id: str):
        """Post the league's kickoff message once, before any round is announced."""
        with session_scope(self.session_factory) as session:
            league = session.get(League, league_id)
            if not league or league.kickoff_ts:
                return
            blocks = build_kickoff_blocks(league, league.rounds)
            result = self.slack_client.chat_postMessage(
                channel=league.channel_id,
                text=f"{league.name} is starting!",
                blocks=blocks,
            )
            league.kickoff_ts = result.get("ts")

    def schedule_round(self, round_item: Round):
        if round_item.status in {"closed", "skipped"}:
            return
        self._schedule_job(
            f"round-{round_item.id}-announce",
            round_item.submission_start_at,
            self._announce_round,
            round_item.id,
        )
        self._schedule_job(
            f"round-{round_item.id}-voting",
            round_item.voting_start_at,
            self._start_voting,
            round_item.id,
        )
        self._schedule_job(
            f"round-{round_item.id}-end",
            round_item.voting_end_at,
            self._end_round,
            round_item.id,
        )
        self._schedule_reminders(round_item)

    def rehydrate(self):
        with session_scope(self.session_factory) as session:
            rounds = (
                session.execute(
                    select(Round)
                    .join(League)
                    .where(League.status == "active")
                    .where(~Round.status.in_({"closed", "skipped"}))
                    .order_by(Round.league_id, Round.number)
                )
                .scalars()
                .all()
            )
            # Include rounds whose deadlines passed while the bot was down:
            # schedule_round runs overdue steps straight away, so a round
            # whose voting closed during a restart still gets its results.
            # Rounds that ended before CATCH_UP_WINDOW are left alone.
            cutoff = datetime.now(UTC) - CATCH_UP_WINDOW
            for round_item in rounds:
                if _ensure_aware(round_item.voting_end_at) < cutoff:
                    self.logger.warning(
                        "Not catching up round %s (league %s): voting ended %s",
                        round_item.id,
                        round_item.league_id,
                        round_item.voting_end_at,
                    )
                    continue
                self.schedule_round(round_item)

    def reset_jobs(self):
        self.scheduler.remove_all_jobs()
        self.rehydrate()

    def _schedule_job(
        self, job_id: str, run_at: datetime, func, *args, allow_immediate: bool = True
    ):
        run_at = _ensure_aware(run_at)
        if run_at <= datetime.now(UTC):
            if allow_immediate:
                try:
                    func(*args)
                except Exception:
                    self.logger.exception("Immediate job %s failed", job_id)
            return
        if self.scheduler.get_job(job_id):
            return
        self.scheduler.add_job(func, "date", run_date=run_at, id=job_id, args=args)

    def _schedule_reminders(self, round_item: Round):
        for offset in REMINDER_OFFSETS:
            submission_remind_at = _ensure_aware(round_item.submission_end_at) - offset
            self._schedule_job(
                f"round-{round_item.id}-submission-reminder-{int(offset.total_seconds())}",
                submission_remind_at,
                self._send_reminder,
                round_item.id,
                "submission",
                offset,
                allow_immediate=False,
            )
            voting_remind_at = _ensure_aware(round_item.voting_end_at) - offset
            self._schedule_job(
                f"round-{round_item.id}-voting-reminder-{int(offset.total_seconds())}",
                voting_remind_at,
                self._send_reminder,
                round_item.id,
                "voting",
                offset,
                allow_immediate=False,
            )

    def _announce_round(self, round_id: str):
        with session_scope(self.session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            if round_item.status not in {"scheduled"}:
                return
            league = round_item.league
            if league.status != "active":
                return
            if _ensure_aware(round_item.submission_start_at) > datetime.now(UTC):
                return
            gif_url = fetch_gif_url(
                round_item.prompt, self.giphy_api_key, logger=self.logger
            )
            blocks = build_round_announcement_blocks(round_item, gif_url)
            result = self.slack_client.chat_postMessage(
                channel=league.channel_id, text="Round announcement", blocks=blocks
            )
            round_item.status = "submission"
            round_item.announcement_ts = result.get("ts")

    def _start_voting(self, round_id: str):
        with session_scope(self.session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            if round_item.status not in {"submission"}:
                return
            league = round_item.league
            if league.status != "active":
                return
            if _ensure_aware(round_item.voting_start_at) > datetime.now(UTC):
                return
            submissions = list_submissions_for_voting(session, round_id)
            blocks = build_voting_post_blocks(round_item, submissions)
            result = self.slack_client.chat_postMessage(
                channel=league.channel_id, text="Voting is open", blocks=blocks
            )
            round_item.status = "voting"
            round_item.voting_ts = result.get("ts")

    def _end_round(self, round_id: str):
        with session_scope(self.session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            if round_item.status not in {"voting"}:
                return
            league = round_item.league
            if league.status != "active":
                return
            if _ensure_aware(round_item.voting_end_at) > datetime.now(UTC):
                return
            round_scores = compute_round_scores(session, round_id)
            leaderboard = compute_leaderboard(session, league.id)
            blocks = build_results_blocks(round_item, round_scores, leaderboard)
            result = self.slack_client.chat_postMessage(
                channel=league.channel_id, text="Round results", blocks=blocks
            )
            round_item.status = "closed"
            round_item.results_ts = result.get("ts")
            if round_item.results_ts:
                try:
                    self._post_comment_thread(
                        league.channel_id,
                        round_item.results_ts,
                        round_scores,
                        list_round_comments(session, round_id),
                    )
                except Exception:
                    # The round is closed and its results are up either way.
                    self.logger.exception("Posting comments for %s failed", round_id)
            self._finish_if_complete(session, league)

    def post_finale(self, league_id: str):
        """End the league with a finale post if no rounds are left, e.g. after
        the admin skips the last round."""
        with session_scope(self.session_factory) as session:
            league = session.get(League, league_id)
            if league:
                self._finish_if_complete(session, league)

    def _finish_if_complete(self, session, league: League):
        if league.status not in {"active", "paused"}:
            return
        session.flush()
        if not league_is_complete(session, league.id):
            return
        leaderboard = compute_leaderboard(session, league.id)
        stats = compute_league_stats(session, league.id)
        try:
            self.slack_client.chat_postMessage(
                channel=league.channel_id,
                text=f"{league.name} is over!",
                blocks=build_finale_blocks(league, leaderboard, stats),
            )
        except Exception:
            # Nothing would retry it, so finish the league anyway.
            self.logger.exception("Finale post for %s failed", league.id)
        finish_league(league)

    def _post_comment_thread(self, channel_id, results_ts, round_scores, comments):
        """Reply under the results with each song's comments, in results order."""
        for song in round_scores:
            song_comments = comments.get(song["submission_id"])
            if not song_comments:
                continue
            self.slack_client.chat_postMessage(
                channel=channel_id,
                thread_ts=results_ts,
                text=f"Comments on {song['title']}",
                blocks=build_song_comment_blocks(song, song_comments),
            )

    def _send_reminder(self, round_id: str, phase: str, offset: timedelta):
        with session_scope(self.session_factory) as session:
            round_item = session.get(Round, round_id)
            if not round_item:
                return
            league = round_item.league
            if league.status != "active":
                return
            hours = int(offset.total_seconds() // 3600)
            message = (
                f"Reminder: Round {round_item.number} {phase} closes in ~{hours}h."
            )
            self.slack_client.chat_postMessage(channel=league.channel_id, text=message)
            if phase == "voting":
                pending = list_pending_voters(session, round_id)
                if pending:
                    mentions = " ".join(f"<@{user_id}>" for user_id in pending)
                    self.slack_client.chat_postMessage(
                        channel=league.channel_id,
                        text=f"{mentions} don't forget to vote!",
                    )
