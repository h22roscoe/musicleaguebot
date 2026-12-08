from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from ..models import League, Round, Submission, Vote

ROUND_GAP_MINUTES = 5


def _now():
    return datetime.now(UTC)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _is_weekend(dt: datetime) -> bool:
    return dt.weekday() >= 5


def _next_business_time(dt: datetime) -> datetime:
    dt = _ensure_aware(dt)
    if not _is_weekend(dt):
        return dt
    days_to_monday = 7 - dt.weekday()
    return dt + timedelta(days=days_to_monday)


def _add_minutes(start: datetime, minutes: int) -> datetime:
    """Add minutes using simple timedelta, bumping any weekend landing to Monday."""
    if minutes < 0:
        raise ValueError("Minutes must be non-negative.")
    dt = _ensure_aware(start) + timedelta(minutes=minutes)
    return _next_business_time(dt)


def _add_weekday_minutes(start: datetime, minutes: int) -> datetime:
    """Legacy function used only by reschedule_from_round for duration-based leagues."""
    if minutes < 0:
        raise ValueError("Minutes must be non-negative.")
    dt = _next_business_time(start)
    remaining = minutes

    while remaining > 0:
        dt = _next_business_time(dt)
        next_midnight = (dt + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        minutes_until_midnight = int((next_midnight - dt).total_seconds() // 60)
        step = min(remaining, minutes_until_midnight)
        dt += timedelta(minutes=step)
        remaining -= step

    return _next_business_time(dt)


def parse_start_at(raw_value: str | None) -> datetime:
    if not raw_value:
        return _now()
    value = raw_value.strip()
    if value.endswith("Z"):
        value = value.replace("Z", "+00:00")
    return datetime.fromisoformat(value).astimezone(UTC)


def create_league(
    session,
    *,
    channel_id: str,
    creator_user_id: str,
    name: str,
    rounds_count: int,
    votes_per_player: int,
    round1_start_at: datetime | None,
    round_data: list[dict],
) -> League:
    if rounds_count <= 0:
        raise ValueError("Rounds count must be positive.")
    if len(round_data) != rounds_count:
        raise ValueError("round_data length must match rounds_count.")

    effective_start = _ensure_aware(round1_start_at) if round1_start_at else _now()

    league = League(
        name=name,
        channel_id=channel_id,
        creator_user_id=creator_user_id,
        rounds_count=rounds_count,
        votes_per_player=votes_per_player,
        submission_duration_minutes=None,
        voting_duration_minutes=None,
        start_at=effective_start,
    )
    session.add(league)

    prev_voting_end = None
    for idx, rd in enumerate(round_data, start=1):
        if idx == 1:
            submission_start = effective_start
        else:
            submission_start = prev_voting_end + timedelta(minutes=ROUND_GAP_MINUTES)

        submission_end = _ensure_aware(rd["submission_end_at"])
        voting_start = submission_end
        voting_end = _ensure_aware(rd["voting_end_at"])

        if submission_end <= submission_start:
            raise ValueError(
                f"Round {idx}: submission deadline must be after submission start."
            )
        if voting_end <= voting_start:
            raise ValueError(
                f"Round {idx}: voting deadline must be after submission deadline."
            )

        round_item = Round(
            league=league,
            number=idx,
            prompt=rd["prompt"],
            submission_start_at=submission_start,
            submission_end_at=submission_end,
            voting_start_at=voting_start,
            voting_end_at=voting_end,
        )
        session.add(round_item)
        prev_voting_end = voting_end

    session.flush()

    return league


def get_round(session, round_id: str) -> Round | None:
    return session.get(Round, round_id)


def list_round_submissions(session, round_id: str):
    return (
        session.execute(select(Submission).where(Submission.round_id == round_id))
        .scalars()
        .all()
    )


def get_user_submission(session, round_id: str, user_id: str) -> Submission | None:
    return (
        session.execute(
            select(Submission).where(
                Submission.round_id == round_id, Submission.user_id == user_id
            )
        )
        .scalars()
        .first()
    )


def list_pending_voters(session, round_id: str):
    submitters = (
        session.execute(
            select(Submission.user_id).where(Submission.round_id == round_id)
        )
        .scalars()
        .all()
    )
    voters = set(
        session.execute(
            select(Vote.voter_user_id).distinct().where(Vote.round_id == round_id)
        )
        .scalars()
        .all()
    )
    return [user_id for user_id in submitters if user_id not in voters]


def get_user_votes(session, round_id: str, voter_user_id: str):
    votes = (
        session.execute(
            select(Vote).where(
                Vote.round_id == round_id, Vote.voter_user_id == voter_user_id
            )
        )
        .scalars()
        .all()
    )
    return {vote.submission_id: vote.points for vote in votes}


def create_submission(
    session,
    *,
    round_id: str,
    user_id: str,
    link: str,
    title: str | None,
    artist: str | None,
    description: str | None,
) -> Submission:
    round_item = get_round(session, round_id)
    if not round_item:
        raise ValueError("Round not found.")
    if round_item.league.status == "paused":
        raise ValueError("League is paused.")
    now = _now()
    submission_end_at = _ensure_aware(round_item.submission_end_at)
    submission_start_at = _ensure_aware(round_item.submission_start_at)
    if now > submission_end_at:
        raise ValueError("Submission window has closed.")
    if now < submission_start_at:
        raise ValueError("Submission window has not opened yet.")

    existing = get_user_submission(session, round_id, user_id)
    if existing:
        existing.link = link
        existing.title = title
        existing.artist = artist
        existing.description = description
        return existing

    submission = Submission(
        round_id=round_id,
        user_id=user_id,
        link=link,
        title=title,
        artist=artist,
        description=description,
    )
    session.add(submission)
    return submission


def list_submissions_for_voting(session, round_id: str) -> list[Submission]:
    """Return a round's submissions in a stable shuffled order.

    Database order is submission order, which would hint at who submitted what.
    Sorting by id and shuffling with the round id as the seed gives an order that
    is unrelated to submission time but identical on every call, so the voting
    post and every vote modal list the songs the same way.
    """
    submissions = sorted(list_round_submissions(session, round_id), key=lambda s: s.id)
    random.Random(round_id).shuffle(submissions)
    return submissions


def list_votable_submissions(session, round_id: str, voter_user_id: str):
    return [
        submission
        for submission in list_submissions_for_voting(session, round_id)
        if submission.user_id != voter_user_id
    ]


def record_votes(
    session,
    *,
    round_id: str,
    voter_user_id: str,
    votes_by_submission: dict[str, int],
    votes_per_player: int,
):
    round_item = get_round(session, round_id)
    if not round_item:
        raise ValueError("Round not found.")
    if round_item.league.status == "paused":
        raise ValueError("League is paused.")
    now = _now()
    voting_end_at = _ensure_aware(round_item.voting_end_at)
    voting_start_at = _ensure_aware(round_item.voting_start_at)
    if now > voting_end_at:
        raise ValueError("Voting window has closed.")
    if now < voting_start_at:
        raise ValueError("Voting window has not opened yet.")

    total_points = sum(votes_by_submission.values())
    if total_points != votes_per_player:
        raise ValueError(f"Total points must equal {votes_per_player}.")

    submissions = (
        session.execute(select(Submission).where(Submission.round_id == round_id))
        .scalars()
        .all()
    )
    submissions_by_id = {sub.id: sub for sub in submissions}

    votes_to_add = []
    for submission_id, points in votes_by_submission.items():
        if points <= 0:
            continue
        submission = submissions_by_id.get(submission_id)
        if not submission:
            raise ValueError("Invalid submission selection.")
        if submission.user_id == voter_user_id:
            raise ValueError("You cannot vote for your own submission.")
        votes_to_add.append((submission_id, points))

    session.execute(
        delete(Vote).where(
            Vote.round_id == round_id, Vote.voter_user_id == voter_user_id
        )
    )

    for submission_id, points in votes_to_add:
        session.add(
            Vote(
                round_id=round_id,
                submission_id=submission_id,
                voter_user_id=voter_user_id,
                points=points,
            )
        )


def compute_round_scores(session, round_id: str):
    rows = session.execute(
        select(
            Submission.id,
            Submission.title,
            Submission.artist,
            Submission.link,
            Submission.user_id,
            func.coalesce(func.sum(Vote.points), 0).label("points"),
        )
        .join(Vote, Vote.submission_id == Submission.id, isouter=True)
        .where(Submission.round_id == round_id)
        .group_by(Submission.id)
        .order_by(func.coalesce(func.sum(Vote.points), 0).desc())
    ).all()

    return [
        {
            "submission_id": row.id,
            "title": row.title or "Unknown title",
            "artist": row.artist or "Unknown artist",
            "link": row.link,
            "user_id": row.user_id,
            "points": int(row.points),
        }
        for row in rows
    ]


def compute_leaderboard(session, league_id: str):
    rows = session.execute(
        select(
            Submission.user_id,
            func.coalesce(func.sum(Vote.points), 0).label("points"),
        )
        .join(Round, Round.id == Submission.round_id)
        .join(Vote, Vote.submission_id == Submission.id, isouter=True)
        .where(Round.league_id == league_id)
        .group_by(Submission.user_id)
        .order_by(func.coalesce(func.sum(Vote.points), 0).desc(), Submission.user_id)
    ).all()

    return [{"user_id": row.user_id, "points": int(row.points)} for row in rows]


def get_league_for_channel(session, channel_id: str) -> League | None:
    return (
        session.execute(
            select(League)
            .where(League.channel_id == channel_id)
            .order_by(League.created_at.desc())
        )
        .scalars()
        .first()
    )


def get_active_round(session, league: League) -> Round | None:
    for status in ("submission", "voting", "scheduled"):
        round_item = (
            session.execute(
                select(Round)
                .where(Round.league_id == league.id, Round.status == status)
                .order_by(Round.number)
            )
            .scalars()
            .first()
        )
        if round_item:
            return round_item
    return None


def _shift_round_times(round_item: Round, delta: timedelta):
    round_item.submission_start_at += delta
    round_item.submission_end_at += delta
    round_item.voting_start_at += delta
    round_item.voting_end_at += delta


def shift_future_rounds(session, league_id: str, start_number: int, delta: timedelta):
    rounds = (
        session.execute(
            select(Round)
            .where(Round.league_id == league_id, Round.number >= start_number)
            .where(~Round.status.in_({"closed", "skipped"}))
            .order_by(Round.number)
        )
        .scalars()
        .all()
    )
    for round_item in rounds:
        _shift_round_times(round_item, delta)


def reschedule_from_round(
    session, league: League, start_number: int, start_time: datetime
):
    if (
        league.submission_duration_minutes is None
        or league.voting_duration_minutes is None
    ):
        raise ValueError(
            "Cannot reschedule: this league was created with explicit deadlines. "
            "Adjust round times manually via the admin panel."
        )
    rounds = (
        session.execute(
            select(Round)
            .where(Round.league_id == league.id, Round.number >= start_number)
            .where(~Round.status.in_({"closed", "skipped"}))
            .order_by(Round.number)
        )
        .scalars()
        .all()
    )
    current_start = _next_business_time(start_time)
    for round_item in rounds:
        submission_end = _add_weekday_minutes(
            current_start, league.submission_duration_minutes
        )
        voting_start = submission_end
        voting_end = _add_weekday_minutes(voting_start, league.voting_duration_minutes)
        round_item.submission_start_at = current_start
        round_item.submission_end_at = submission_end
        round_item.voting_start_at = voting_start
        round_item.voting_end_at = voting_end
        round_item.status = "scheduled"
        current_start = _add_weekday_minutes(voting_end, ROUND_GAP_MINUTES)


def pause_league(league: League):
    if league.status == "paused":
        raise ValueError("League is already paused.")
    league.status = "paused"
    league.paused_at = _now()


def resume_league(session, league: League):
    if league.status != "paused":
        raise ValueError("League is not paused.")
    if league.paused_at:
        delta = _now() - _ensure_aware(league.paused_at)
        shift_future_rounds(session, league.id, 1, delta)
    league.status = "active"
    league.paused_at = None


def extend_submission_deadline(
    session, league: League, round_item: Round, minutes: int
):
    if round_item.status != "submission":
        raise ValueError("Submission is not currently active.")
    old_submission_end = _ensure_aware(round_item.submission_end_at)
    old_voting_start = _ensure_aware(round_item.voting_start_at)
    old_voting_end = _ensure_aware(round_item.voting_end_at)

    round_item.submission_end_at = _add_minutes(old_submission_end, minutes)
    round_item.voting_start_at = _add_minutes(old_voting_start, minutes)
    round_item.voting_end_at = _add_minutes(old_voting_end, minutes)

    delta = round_item.voting_end_at - old_voting_end
    shift_future_rounds(session, league.id, round_item.number + 1, delta)


def extend_voting_deadline(session, league: League, round_item: Round, minutes: int):
    if round_item.status != "voting":
        raise ValueError("Voting is not currently active.")
    old_voting_end = _ensure_aware(round_item.voting_end_at)
    round_item.voting_end_at = _add_minutes(old_voting_end, minutes)
    delta = round_item.voting_end_at - old_voting_end
    shift_future_rounds(session, league.id, round_item.number + 1, delta)


def skip_round(session, league: League, round_item: Round):
    if round_item.status in {"closed", "skipped"}:
        raise ValueError("Round is already closed.")
    was_active = round_item.status in {"submission", "voting"}
    round_item.status = "skipped"

    next_round = (
        session.execute(
            select(Round)
            .where(Round.league_id == league.id, Round.number > round_item.number)
            .where(~Round.status.in_({"closed", "skipped"}))
            .order_by(Round.number)
        )
        .scalars()
        .first()
    )
    if not next_round:
        return

    start_time = _now() if was_active else _ensure_aware(round_item.submission_start_at)
    if (
        league.submission_duration_minutes is None
        or league.voting_duration_minutes is None
    ):
        # Explicit-deadline league: keep each round's own durations and the gaps
        # between rounds, and pull the remaining rounds forward as a block.
        delta = start_time - _ensure_aware(next_round.submission_start_at)
        shift_future_rounds(session, league.id, next_round.number, delta)
        return
    reschedule_from_round(session, league, next_round.number, start_time)


def update_round_prompt(round_item: Round, prompt: str):
    if round_item.status in {"closed", "skipped"}:
        raise ValueError("Round is closed.")
    round_item.prompt = prompt
