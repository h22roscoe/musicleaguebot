from __future__ import annotations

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
    submission_duration_minutes: int,
    voting_duration_minutes: int,
    start_at: datetime,
    prompts: list[str],
) -> League:
    if rounds_count <= 0:
        raise ValueError("Rounds count must be positive.")
    if len(prompts) != rounds_count:
        raise ValueError("Prompts count must match rounds count.")

    league = League(
        name=name,
        channel_id=channel_id,
        creator_user_id=creator_user_id,
        rounds_count=rounds_count,
        votes_per_player=votes_per_player,
        submission_duration_minutes=submission_duration_minutes,
        voting_duration_minutes=voting_duration_minutes,
        start_at=start_at,
    )
    session.add(league)

    current_start = start_at
    for idx, prompt in enumerate(prompts, start=1):
        submission_end = current_start + timedelta(minutes=submission_duration_minutes)
        voting_start = submission_end
        voting_end = voting_start + timedelta(minutes=voting_duration_minutes)
        round_item = Round(
            league=league,
            number=idx,
            prompt=prompt,
            submission_start_at=current_start,
            submission_end_at=submission_end,
            voting_start_at=voting_start,
            voting_end_at=voting_end,
        )
        session.add(round_item)
        current_start = voting_end + timedelta(minutes=ROUND_GAP_MINUTES)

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


def list_votable_submissions(session, round_id: str, voter_user_id: str):
    return (
        session.execute(
            select(Submission).where(
                Submission.round_id == round_id, Submission.user_id != voter_user_id
            )
        )
        .scalars()
        .all()
    )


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
        .join(Vote, Vote.submission_id == Submission.id)
        .join(Round, Round.id == Submission.round_id)
        .where(Round.league_id == league_id)
        .group_by(Submission.user_id)
        .order_by(func.coalesce(func.sum(Vote.points), 0).desc())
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
    current_start = start_time
    for round_item in rounds:
        submission_end = current_start + timedelta(
            minutes=league.submission_duration_minutes
        )
        voting_start = submission_end
        voting_end = voting_start + timedelta(minutes=league.voting_duration_minutes)
        round_item.submission_start_at = current_start
        round_item.submission_end_at = submission_end
        round_item.voting_start_at = voting_start
        round_item.voting_end_at = voting_end
        round_item.status = "scheduled"
        current_start = voting_end + timedelta(minutes=ROUND_GAP_MINUTES)


def pause_league(league: League):
    if league.status == "paused":
        raise ValueError("League is already paused.")
    league.status = "paused"
    league.paused_at = _now()


def resume_league(session, league: League):
    if league.status != "paused":
        raise ValueError("League is not paused.")
    if league.paused_at:
        delta = _now() - league.paused_at
        shift_future_rounds(session, league.id, 1, delta)
    league.status = "active"
    league.paused_at = None


def extend_submission_deadline(
    session, league: League, round_item: Round, minutes: int
):
    if round_item.status != "submission":
        raise ValueError("Submission is not currently active.")
    delta = timedelta(minutes=minutes)
    round_item.submission_end_at += delta
    round_item.voting_start_at += delta
    round_item.voting_end_at += delta
    shift_future_rounds(session, league.id, round_item.number + 1, delta)


def extend_voting_deadline(session, league: League, round_item: Round, minutes: int):
    if round_item.status != "voting":
        raise ValueError("Voting is not currently active.")
    delta = timedelta(minutes=minutes)
    round_item.voting_end_at += delta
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

    start_time = _now() if was_active else round_item.submission_start_at
    reschedule_from_round(session, league, next_round.number, start_time)


def update_round_prompt(round_item: Round, prompt: str):
    if round_item.status in {"closed", "skipped"}:
        raise ValueError("Round is closed.")
    round_item.prompt = prompt
