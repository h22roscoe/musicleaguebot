from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from ..models import League, Round, Submission, Vote, VoteComment

ROUND_GAP_MINUTES = 5
COMMENT_MAX_LENGTH = 500


def _now():
    return datetime.now(UTC)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def is_weekend(dt: datetime) -> bool:
    return dt.weekday() >= 5


def _next_business_time(dt: datetime) -> datetime:
    dt = _ensure_aware(dt)
    if not is_weekend(dt):
        return dt
    days_to_monday = 7 - dt.weekday()
    return dt + timedelta(days=days_to_monday)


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
    description: str | None = None,
    announce_prompts_up_front: bool = True,
) -> League:
    if rounds_count <= 0:
        raise ValueError("Rounds count must be positive.")
    if len(round_data) != rounds_count:
        raise ValueError("round_data length must match rounds_count.")

    effective_start = _ensure_aware(round1_start_at) if round1_start_at else _now()

    league = League(
        name=name,
        description=description,
        announce_prompts_up_front=announce_prompts_up_front,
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


def get_user_comments(session, round_id: str, voter_user_id: str) -> dict[str, str]:
    comments = (
        session.execute(
            select(VoteComment).where(
                VoteComment.round_id == round_id,
                VoteComment.voter_user_id == voter_user_id,
            )
        )
        .scalars()
        .all()
    )
    return {comment.submission_id: comment.text for comment in comments}


def list_round_comments(session, round_id: str) -> dict[str, list[str]]:
    """Comment texts per submission id, without voters, in a shuffled order
    that's stable for the round so it can't hint at who wrote what."""
    comments = (
        session.execute(
            select(VoteComment)
            .where(VoteComment.round_id == round_id)
            .order_by(VoteComment.id)
        )
        .scalars()
        .all()
    )
    random.Random(round_id).shuffle(comments)
    by_submission: dict[str, list[str]] = {}
    for comment in comments:
        by_submission.setdefault(comment.submission_id, []).append(comment.text)
    return by_submission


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
    comments_by_submission: dict[str, str] | None = None,
):
    """Replace a voter's votes for a round. When comments_by_submission is
    given, it also replaces their comments; blank comments are dropped."""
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

    comments_to_add = []
    for submission_id, text in (comments_by_submission or {}).items():
        text = (text or "").strip()
        if not text:
            continue
        submission = submissions_by_id.get(submission_id)
        if not submission:
            raise ValueError("Invalid submission selection.")
        if submission.user_id == voter_user_id:
            raise ValueError("You cannot comment on your own submission.")
        if len(text) > COMMENT_MAX_LENGTH:
            raise ValueError(
                f"Comments can be at most {COMMENT_MAX_LENGTH} characters."
            )
        comments_to_add.append((submission_id, text))

    session.execute(
        delete(Vote).where(
            Vote.round_id == round_id, Vote.voter_user_id == voter_user_id
        )
    )
    if comments_by_submission is not None:
        session.execute(
            delete(VoteComment).where(
                VoteComment.round_id == round_id,
                VoteComment.voter_user_id == voter_user_id,
            )
        )
        for submission_id, text in comments_to_add:
            session.add(
                VoteComment(
                    round_id=round_id,
                    submission_id=submission_id,
                    voter_user_id=voter_user_id,
                    text=text,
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


def league_is_complete(session, league_id: str) -> bool:
    """True once every round is closed or skipped."""
    remaining = session.execute(
        select(func.count())
        .select_from(Round)
        .where(Round.league_id == league_id)
        .where(~Round.status.in_({"closed", "skipped"}))
    ).scalar_one()
    return remaining == 0


def finish_league(league: League):
    if league.status == "finished":
        raise ValueError("League has already finished.")
    league.status = "finished"


def compute_league_stats(session, league_id: str) -> dict:
    """Highlights for the finale, from the league's closed rounds."""
    closed_rounds = (
        session.execute(
            select(Round)
            .where(Round.league_id == league_id, Round.status == "closed")
            .order_by(Round.number)
        )
        .scalars()
        .all()
    )
    songs = 0
    players = set()
    top_song = None
    round_wins: dict[str, int] = {}
    for round_item in closed_rounds:
        scores = compute_round_scores(session, round_item.id)
        songs += len(scores)
        players.update(row["user_id"] for row in scores)
        best = max((row["points"] for row in scores), default=0)
        if best <= 0:
            continue
        for row in scores:
            if row["points"] == best:
                round_wins[row["user_id"]] = round_wins.get(row["user_id"], 0) + 1
            if top_song is None or row["points"] > top_song["points"]:
                top_song = {**row, "round_number": round_item.number}

    most_wins = max(round_wins.values(), default=0)
    most_discussed = None
    comment_counts = session.execute(
        select(VoteComment.submission_id, func.count().label("comments"))
        .join(Round, Round.id == VoteComment.round_id)
        .where(Round.league_id == league_id, Round.status == "closed")
        .group_by(VoteComment.submission_id)
        .order_by(func.count().desc(), VoteComment.submission_id)
    ).first()
    if comment_counts:
        submission = session.get(Submission, comment_counts.submission_id)
        most_discussed = {
            "title": submission.title or "Unknown title",
            "artist": submission.artist or "Unknown artist",
            "user_id": submission.user_id,
            "comments": int(comment_counts.comments),
        }

    return {
        "rounds_played": len(closed_rounds),
        "songs": songs,
        "players": len(players),
        "top_song": top_song,
        "most_round_wins": {
            "wins": most_wins,
            "user_ids": sorted(u for u, w in round_wins.items() if w == most_wins),
        }
        if most_wins
        else None,
        "most_discussed": most_discussed,
    }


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


# Each round's deadlines in order. voting_start_at always equals
# submission_end_at, so it follows it rather than being moved on its own.
_ROUND_TIMES = ("submission_start_at", "submission_end_at", "voting_end_at")

# The times still ahead of a round in each status; earlier ones have passed.
_UPCOMING_TIMES = {
    "scheduled": _ROUND_TIMES,
    "submission": ("submission_end_at", "voting_end_at"),
    "voting": ("voting_end_at",),
}


def _shift_times(times: list[tuple[Round, str]], delta: timedelta):
    """Move each (round, attribute) time by delta, in order, avoiding weekends.

    A time that lands on Saturday or Sunday rolls to Monday at the same time of
    day, and every later time moves by the same extra amount. That keeps each
    phase's length and the gaps between rounds, so times never overlap.
    """
    extra = timedelta(0)
    for round_item, attr in times:
        moved = _ensure_aware(getattr(round_item, attr)) + delta + extra
        landed = _next_business_time(moved)
        extra += landed - moved
        setattr(round_item, attr, landed)
        if attr == "submission_end_at":
            round_item.voting_start_at = landed


def _remaining_rounds(session, league_id: str, start_number: int) -> list[Round]:
    return (
        session.execute(
            select(Round)
            .where(Round.league_id == league_id, Round.number >= start_number)
            .where(~Round.status.in_({"closed", "skipped"}))
            .order_by(Round.number)
        )
        .scalars()
        .all()
    )


def shift_future_rounds(session, league_id: str, start_number: int, delta: timedelta):
    """Shift the remaining rounds by delta. Times that have already passed in
    a running round move by delta as before; upcoming ones avoid weekends."""
    upcoming = []
    for round_item in _remaining_rounds(session, league_id, start_number):
        upcoming_attrs = _UPCOMING_TIMES.get(round_item.status, _ROUND_TIMES)
        for attr in _ROUND_TIMES:
            if attr in upcoming_attrs:
                upcoming.append((round_item, attr))
            else:
                setattr(
                    round_item, attr, _ensure_aware(getattr(round_item, attr)) + delta
                )
        if "submission_end_at" not in upcoming_attrs:
            round_item.voting_start_at = round_item.submission_end_at
    _shift_times(upcoming, delta)


def pause_league(league: League):
    if league.status == "finished":
        raise ValueError("League has finished.")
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


def _extend(session, league: League, round_item: Round, minutes: int, attrs):
    if minutes < 0:
        raise ValueError("Minutes must be non-negative.")
    later = [
        (later_round, attr)
        for later_round in _remaining_rounds(session, league.id, round_item.number + 1)
        for attr in _ROUND_TIMES
    ]
    _shift_times(
        [(round_item, attr) for attr in attrs] + later, timedelta(minutes=minutes)
    )


def extend_submission_deadline(
    session, league: League, round_item: Round, minutes: int
):
    if round_item.status != "submission":
        raise ValueError("Submission is not currently active.")
    _extend(
        session, league, round_item, minutes, ("submission_end_at", "voting_end_at")
    )


def extend_voting_deadline(session, league: League, round_item: Round, minutes: int):
    if round_item.status != "voting":
        raise ValueError("Voting is not currently active.")
    _extend(session, league, round_item, minutes, ("voting_end_at",))


def skip_round(session, league: League, round_item: Round):
    """Drop a round. Later rounds keep their original dates, so the next round
    is announced when it was always going to be."""
    if round_item.status in {"closed", "skipped"}:
        raise ValueError("Round is already closed.")
    round_item.status = "skipped"


def update_round_prompt(round_item: Round, prompt: str):
    if round_item.status in {"closed", "skipped"}:
        raise ValueError("Round is closed.")
    round_item.prompt = prompt
