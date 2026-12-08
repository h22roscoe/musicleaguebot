from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def _utcnow():
    return datetime.now(UTC)


class League(Base):
    __tablename__ = "leagues"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(120), nullable=False)
    description = Column(String(1000), nullable=True)
    channel_id = Column(String(32), nullable=False)
    creator_user_id = Column(String(32), nullable=False)
    rounds_count = Column(Integer, nullable=False)
    votes_per_player = Column(Integer, nullable=False)
    submission_duration_minutes = Column(Integer, nullable=True)
    voting_duration_minutes = Column(Integer, nullable=True)
    start_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), nullable=False, default="active")
    paused_at = Column(DateTime(timezone=True), nullable=True)
    announce_prompts_up_front = Column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    kickoff_ts = Column(String(40), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    rounds = relationship(
        "Round", back_populates="league", cascade="all, delete-orphan"
    )


class Round(Base):
    __tablename__ = "rounds"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    league_id = Column(String(36), ForeignKey("leagues.id"), nullable=False)
    number = Column(Integer, nullable=False)
    prompt = Column(String(500), nullable=False)
    status = Column(String(20), nullable=False, default="scheduled")
    submission_start_at = Column(DateTime(timezone=True), nullable=False)
    submission_end_at = Column(DateTime(timezone=True), nullable=False)
    voting_start_at = Column(DateTime(timezone=True), nullable=False)
    voting_end_at = Column(DateTime(timezone=True), nullable=False)
    announcement_ts = Column(String(40), nullable=True)
    voting_ts = Column(String(40), nullable=True)
    results_ts = Column(String(40), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    league = relationship("League", back_populates="rounds")
    submissions = relationship(
        "Submission", back_populates="round", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("league_id", "number"),)


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    round_id = Column(String(36), ForeignKey("rounds.id"), nullable=False)
    user_id = Column(String(32), nullable=False)
    link = Column(String(500), nullable=False)
    title = Column(String(200), nullable=True)
    artist = Column(String(200), nullable=True)
    description = Column(String(1000), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    round = relationship("Round", back_populates="submissions")
    votes = relationship(
        "Vote", back_populates="submission", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("round_id", "user_id"),)


class Vote(Base):
    __tablename__ = "votes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    round_id = Column(String(36), ForeignKey("rounds.id"), nullable=False)
    submission_id = Column(String(36), ForeignKey("submissions.id"), nullable=False)
    voter_user_id = Column(String(32), nullable=False)
    points = Column(Integer, nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    submission = relationship("Submission", back_populates="votes")

    __table_args__ = (UniqueConstraint("round_id", "submission_id", "voter_user_id"),)


class VoteComment(Base):
    """A voter's note on a song. Separate from Vote because a comment is
    allowed on a song given 0 points, which has no Vote row."""

    __tablename__ = "vote_comments"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    round_id = Column(String(36), ForeignKey("rounds.id"), nullable=False)
    submission_id = Column(String(36), ForeignKey("submissions.id"), nullable=False)
    voter_user_id = Column(String(32), nullable=False)
    text = Column(String(500), nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("round_id", "submission_id", "voter_user_id"),)


class Player(Base):
    __tablename__ = "players"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(32), nullable=False, unique=True)
    display_name = Column(String(200), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
