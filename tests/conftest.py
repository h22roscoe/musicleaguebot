from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.models import Base
from src.services import league_service

# A Monday, so default schedules don't touch weekend handling unless a test wants it
MONDAY_9AM = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, future=True)()
    yield session
    session.close()
    engine.dispose()


@dataclass
class Clock:
    now: datetime

    def advance(self, delta: timedelta):
        self.now += delta

    def set(self, when: datetime):
        self.now = when


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(MONDAY_9AM)
    monkeypatch.setattr(league_service, "_now", lambda: clock.now)
    return clock


def make_league(
    session,
    *,
    start: datetime = MONDAY_9AM,
    rounds: int = 2,
    votes_per_player: int = 3,
    submission_days: int = 2,
    voting_days: int = 1,
    channel_id: str = "C123",
    creator: str = "U_CREATOR",
):
    """Create a league whose rounds each take submission_days + voting_days."""
    round_data = []
    cursor = start
    for idx in range(1, rounds + 1):
        if idx > 1:
            cursor += timedelta(minutes=league_service.ROUND_GAP_MINUTES)
        submission_end = cursor + timedelta(days=submission_days)
        voting_end = submission_end + timedelta(days=voting_days)
        round_data.append(
            {
                "prompt": f"Prompt {idx}",
                "submission_end_at": submission_end,
                "voting_end_at": voting_end,
            }
        )
        cursor = voting_end
    league = league_service.create_league(
        session,
        channel_id=channel_id,
        creator_user_id=creator,
        name="Test League",
        rounds_count=rounds,
        votes_per_player=votes_per_player,
        round1_start_at=start,
        round_data=round_data,
    )
    session.commit()
    return league


def rounds_of(league):
    return sorted(league.rounds, key=lambda r: r.number)


def aware(dt: datetime) -> datetime:
    """SQLite drops tzinfo on read; treat stored values as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
