from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.models import Round, Submission
from src.services import league_service as ls

from .conftest import MONDAY_9AM, aware, make_league, rounds_of


def submit(session, round_item, user, link="https://example.com/song", **kw):
    sub = ls.create_submission(
        session,
        round_id=round_item.id,
        user_id=user,
        link=link,
        title=kw.get("title", f"{user} song"),
        artist=kw.get("artist", f"{user} artist"),
        description=kw.get("description"),
    )
    session.commit()
    return sub


def vote(session, round_item, voter, votes, per_player=3, comments=None):
    ls.record_votes(
        session,
        round_id=round_item.id,
        voter_user_id=voter,
        votes_by_submission=votes,
        votes_per_player=per_player,
        comments_by_submission=comments,
    )
    session.commit()


# --- league creation -------------------------------------------------------


def test_create_league_schedules_rounds_back_to_back(session):
    league = make_league(session, rounds=3)
    r1, r2, r3 = rounds_of(league)

    assert [r.number for r in (r1, r2, r3)] == [1, 2, 3]
    assert all(r.status == "scheduled" for r in (r1, r2, r3))
    assert aware(r1.submission_start_at) == MONDAY_9AM
    gap = timedelta(minutes=ls.ROUND_GAP_MINUTES)
    assert aware(r2.submission_start_at) == aware(r1.voting_end_at) + gap
    assert aware(r3.submission_start_at) == aware(r2.voting_end_at) + gap
    # Voting opens as soon as submissions close
    assert aware(r1.voting_start_at) == aware(r1.submission_end_at)


def test_create_league_stores_description_and_kickoff_setting(session):
    league = make_league(session)
    assert league.description is None
    assert league.announce_prompts_up_front is True

    other = ls.create_league(
        session,
        channel_id="C999",
        creator_user_id="U1",
        name="Themed",
        rounds_count=1,
        votes_per_player=3,
        round1_start_at=MONDAY_9AM,
        round_data=[
            {
                "prompt": "Covers",
                "submission_end_at": MONDAY_9AM + timedelta(days=1),
                "voting_end_at": MONDAY_9AM + timedelta(days=2),
            }
        ],
        description="Only covers this time",
        announce_prompts_up_front=False,
    )
    session.commit()
    session.refresh(other)
    assert other.description == "Only covers this time"
    assert other.announce_prompts_up_front is False


def test_create_league_rejects_voting_deadline_before_submission_deadline(session):
    with pytest.raises(ValueError, match="voting deadline"):
        ls.create_league(
            session,
            channel_id="C1",
            creator_user_id="U1",
            name="Bad",
            rounds_count=1,
            votes_per_player=3,
            round1_start_at=MONDAY_9AM,
            round_data=[
                {
                    "prompt": "p",
                    "submission_end_at": MONDAY_9AM + timedelta(days=2),
                    "voting_end_at": MONDAY_9AM + timedelta(days=1),
                }
            ],
        )


def test_create_league_rejects_round2_deadline_before_round1_ends(session):
    with pytest.raises(ValueError, match="Round 2"):
        ls.create_league(
            session,
            channel_id="C1",
            creator_user_id="U1",
            name="Bad",
            rounds_count=2,
            votes_per_player=3,
            round1_start_at=MONDAY_9AM,
            round_data=[
                {
                    "prompt": "p1",
                    "submission_end_at": MONDAY_9AM + timedelta(days=2),
                    "voting_end_at": MONDAY_9AM + timedelta(days=3),
                },
                {
                    "prompt": "p2",
                    "submission_end_at": MONDAY_9AM + timedelta(days=1),
                    "voting_end_at": MONDAY_9AM + timedelta(days=4),
                },
            ],
        )


def test_create_league_requires_round_data_for_every_round(session):
    with pytest.raises(ValueError, match="round_data"):
        ls.create_league(
            session,
            channel_id="C1",
            creator_user_id="U1",
            name="Bad",
            rounds_count=2,
            votes_per_player=3,
            round1_start_at=MONDAY_9AM,
            round_data=[],
        )


# --- submissions -------------------------------------------------------------


def test_submission_only_allowed_while_window_open(session, clock):
    league = make_league(session)
    r1 = rounds_of(league)[0]

    clock.set(MONDAY_9AM - timedelta(minutes=1))
    with pytest.raises(ValueError, match="not opened"):
        submit(session, r1, "U1")

    clock.set(aware(r1.submission_end_at) + timedelta(minutes=1))
    with pytest.raises(ValueError, match="closed"):
        submit(session, r1, "U1")


def test_submission_rejected_while_league_paused(session, clock):
    league = make_league(session)
    r1 = rounds_of(league)[0]
    clock.advance(timedelta(hours=1))
    ls.pause_league(league)
    session.commit()

    with pytest.raises(ValueError, match="League is paused"):
        submit(session, r1, "U1")


def test_resubmitting_replaces_previous_submission(session, clock):
    league = make_league(session)
    r1 = rounds_of(league)[0]
    clock.advance(timedelta(hours=1))

    submit(session, r1, "U1", link="https://example.com/first")
    submit(session, r1, "U1", link="https://example.com/second")

    subs = ls.list_round_submissions(session, r1.id)
    assert [s.link for s in subs] == ["https://example.com/second"]


# --- votes --------------------------------------------------------------------


@pytest.fixture
def voting_round(session, clock):
    """Round 1 with submissions from U1, U2, U3 and the clock in voting."""
    league = make_league(session)
    r1 = rounds_of(league)[0]
    clock.advance(timedelta(hours=1))
    subs = {u: submit(session, r1, u) for u in ("U1", "U2", "U3")}
    clock.set(aware(r1.voting_start_at) + timedelta(hours=1))
    return league, r1, subs


def test_votes_must_add_up_to_points_per_player(session, voting_round):
    _, r1, subs = voting_round
    with pytest.raises(ValueError, match="must equal 3"):
        vote(session, r1, "U1", {subs["U2"].id: 1})


def test_cannot_vote_for_own_submission(session, voting_round):
    _, r1, subs = voting_round
    with pytest.raises(ValueError, match="own submission"):
        vote(session, r1, "U1", {subs["U1"].id: 1, subs["U2"].id: 2})


def test_revoting_replaces_previous_votes(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3})
    vote(session, r1, "U1", {subs["U2"].id: 1, subs["U3"].id: 2, subs["U1"].id: 0})

    assert ls.get_user_votes(session, r1.id, "U1") == {
        subs["U2"].id: 1,
        subs["U3"].id: 2,
    }


def test_voting_closed_after_deadline(session, voting_round, clock):
    _, r1, subs = voting_round
    clock.set(aware(r1.voting_end_at) + timedelta(seconds=1))
    with pytest.raises(ValueError, match="closed"):
        vote(session, r1, "U1", {subs["U2"].id: 3})


def test_votes_rejected_while_league_paused(session, voting_round):
    league, r1, subs = voting_round
    ls.pause_league(league)
    session.commit()

    with pytest.raises(ValueError, match="League is paused"):
        vote(session, r1, "U1", {subs["U2"].id: 3})
    assert ls.get_user_votes(session, r1.id, "U1") == {}


def test_comments_are_saved_even_on_zero_point_songs(session, voting_round):
    _, r1, subs = voting_round
    vote(
        session,
        r1,
        "U1",
        {subs["U2"].id: 3, subs["U3"].id: 0},
        comments={subs["U2"].id: " Banger ", subs["U3"].id: "Not for me"},
    )

    assert ls.get_user_comments(session, r1.id, "U1") == {
        subs["U2"].id: "Banger",
        subs["U3"].id: "Not for me",
    }


def test_revoting_replaces_comments_and_drops_blank_ones(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3}, comments={subs["U2"].id: "First"})
    vote(
        session,
        r1,
        "U1",
        {subs["U3"].id: 3},
        comments={subs["U2"].id: "  ", subs["U3"].id: "Second"},
    )

    assert ls.get_user_comments(session, r1.id, "U1") == {subs["U3"].id: "Second"}


def test_votes_without_comments_leave_comments_alone(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3}, comments={subs["U2"].id: "Keep"})
    vote(session, r1, "U1", {subs["U3"].id: 3})

    assert ls.get_user_comments(session, r1.id, "U1") == {subs["U2"].id: "Keep"}


def test_cannot_comment_on_own_submission(session, voting_round):
    _, r1, subs = voting_round
    with pytest.raises(ValueError, match="own submission"):
        vote(session, r1, "U1", {subs["U2"].id: 3}, comments={subs["U1"].id: "Me!"})


def test_comment_length_is_capped(session, voting_round):
    _, r1, subs = voting_round
    with pytest.raises(ValueError, match="at most 500"):
        vote(
            session,
            r1,
            "U1",
            {subs["U2"].id: 3},
            comments={subs["U2"].id: "x" * 501},
        )


def test_round_comments_are_grouped_by_song_without_voters(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3}, comments={subs["U2"].id: "from U1"})
    vote(session, r1, "U3", {subs["U2"].id: 3}, comments={subs["U2"].id: "from U3"})
    vote(session, r1, "U2", {subs["U3"].id: 3}, comments={subs["U3"].id: "from U2"})

    comments = ls.list_round_comments(session, r1.id)
    assert sorted(comments[subs["U2"].id]) == ["from U1", "from U3"]
    assert comments[subs["U3"].id] == ["from U2"]
    assert subs["U1"].id not in comments
    assert ls.list_round_comments(session, r1.id) == comments


def test_pending_voters_are_submitters_who_have_not_voted(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3})
    assert sorted(ls.list_pending_voters(session, r1.id)) == ["U2", "U3"]


# --- voting order ---------------------------------------------------------------


def _round_with_fixed_ids(session):
    """A round and five submissions with fixed ids, inserted in user order."""
    league = make_league(session, rounds=1)
    r1 = rounds_of(league)[0]
    fixed = Round(
        id="R1",
        league=league,
        number=2,
        prompt="Fixed",
        submission_start_at=r1.submission_start_at,
        submission_end_at=r1.submission_end_at,
        voting_start_at=r1.voting_start_at,
        voting_end_at=r1.voting_end_at,
    )
    session.add(fixed)
    for idx in range(1, 6):
        session.add(
            Submission(
                id=f"s{idx}",
                round_id="R1",
                user_id=f"U{idx}",
                link=f"https://example.com/{idx}",
            )
        )
    session.commit()
    return fixed


def test_voting_order_is_not_submission_order(session):
    round_item = _round_with_fixed_ids(session)
    inserted = [s.user_id for s in ls.list_round_submissions(session, round_item.id)]
    assert inserted == ["U1", "U2", "U3", "U4", "U5"]

    order = [s.user_id for s in ls.list_submissions_for_voting(session, "R1")]

    assert sorted(order) == inserted
    assert order != inserted


def test_voting_order_is_stable_across_calls(session):
    _round_with_fixed_ids(session)
    first = [s.id for s in ls.list_submissions_for_voting(session, "R1")]
    session.expire_all()
    second = [s.id for s in ls.list_submissions_for_voting(session, "R1")]
    assert first == second


def test_vote_modal_order_is_post_order_without_own_song(session):
    _round_with_fixed_ids(session)
    post_order = [s.id for s in ls.list_submissions_for_voting(session, "R1")]

    modal_order = [s.id for s in ls.list_votable_submissions(session, "R1", "U3")]

    assert modal_order == [sid for sid in post_order if sid != "s3"]


# --- scoring -----------------------------------------------------------------


def test_round_scores_rank_by_points_and_include_unvoted_songs(session, voting_round):
    _, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3})
    vote(session, r1, "U3", {subs["U2"].id: 2, subs["U1"].id: 1})

    scores = ls.compute_round_scores(session, r1.id)
    assert [(s["user_id"], s["points"]) for s in scores] == [
        ("U2", 5),
        ("U1", 1),
        ("U3", 0),
    ]


def test_leaderboard_sums_points_across_rounds(session, clock):
    league = make_league(session, rounds=2)
    r1, r2 = rounds_of(league)

    for round_item, votes in (
        (r1, {"U1": ("U2", 3), "U2": ("U1", 3)}),
        (r2, {"U1": ("U2", 3), "U2": ("U1", 3), "U3": ("U1", 3)}),
    ):
        clock.set(aware(round_item.submission_start_at) + timedelta(minutes=1))
        subs = {u: submit(session, round_item, u) for u in ("U1", "U2", "U3")}
        clock.set(aware(round_item.voting_start_at) + timedelta(minutes=1))
        for voter, (target, pts) in votes.items():
            vote(session, round_item, voter, {subs[target].id: pts})

    board = ls.compute_leaderboard(session, league.id)
    assert [(row["user_id"], row["points"]) for row in board] == [
        ("U1", 9),
        ("U2", 6),
        ("U3", 0),
    ]


def test_leaderboard_includes_submitters_with_no_points(session, voting_round):
    league, r1, subs = voting_round
    vote(session, r1, "U1", {subs["U2"].id: 3})

    board = ls.compute_leaderboard(session, league.id)
    assert [(row["user_id"], row["points"]) for row in board] == [
        ("U2", 3),
        ("U1", 0),
        ("U3", 0),
    ]


# --- admin -------------------------------------------------------------------


def test_extending_submission_shifts_voting_and_later_rounds(session):
    league = make_league(session, rounds=2)
    r1, r2 = rounds_of(league)
    r1.status = "submission"
    before = {
        "r1_vote_end": aware(r1.voting_end_at),
        "r2_start": aware(r2.submission_start_at),
    }

    ls.extend_submission_deadline(session, league, r1, minutes=60)

    hour = timedelta(hours=1)
    assert aware(r1.voting_end_at) == before["r1_vote_end"] + hour
    assert aware(r2.submission_start_at) == before["r2_start"] + hour


def test_extension_landing_on_weekend_rolls_to_monday(session):
    friday = datetime(2026, 3, 6, 9, 0, tzinfo=UTC)
    league = make_league(session, rounds=1, start=friday - timedelta(days=1))
    r1 = rounds_of(league)[0]
    r1.status = "voting"
    r1.voting_end_at = friday

    ls.extend_voting_deadline(session, league, r1, minutes=24 * 60)

    assert aware(r1.voting_end_at).weekday() == 0  # Monday


def test_pause_and_resume_shifts_remaining_rounds_by_pause_length(session, clock):
    league = make_league(session, rounds=2)
    r2 = rounds_of(league)[1]
    r2_start = aware(r2.submission_start_at)

    ls.pause_league(league)
    session.commit()
    clock.advance(timedelta(hours=5))
    ls.resume_league(session, league)

    assert league.status == "active"
    assert aware(r2.submission_start_at) == r2_start + timedelta(hours=5)


def test_resume_rolls_weekend_deadlines_to_monday_and_keeps_later_gaps(session, clock):
    # Round 2 runs Thu 09:05 -> Sat 09:05 -> Sun 09:05.
    league = make_league(session, rounds=3)
    _, r2, r3 = rounds_of(league)
    r2_start, r3_before = aware(r2.submission_start_at), _times(r3)

    ls.pause_league(league)
    session.commit()
    clock.advance(timedelta(hours=5))
    ls.resume_league(session, league)

    five_hours, weekend = timedelta(hours=5), timedelta(days=2)
    assert aware(r2.submission_start_at) == r2_start + five_hours
    # Sat 14:05 lands on a weekend: Mon 14:05 at the same time of day.
    assert aware(r2.submission_end_at) == datetime(2026, 3, 9, 14, 5, tzinfo=UTC)
    assert aware(r2.voting_start_at) == aware(r2.submission_end_at)
    # Voting keeps its one-day length, so it closes Tue 14:05.
    assert aware(r2.voting_end_at) == datetime(2026, 3, 10, 14, 5, tzinfo=UTC)
    # Round 3 keeps its gap after round 2 and lands on weekdays.
    assert _times(r3) == tuple(t + five_hours + weekend for t in r3_before)
    for round_item in (r2, r3):
        assert all(t.weekday() < 5 for t in _times(round_item))


def test_extension_onto_weekend_keeps_voting_length(session):
    wednesday = datetime(2026, 3, 4, 9, 0, tzinfo=UTC)
    # Submissions close Fri 09:00, voting closes Sat 09:00.
    league = make_league(session, rounds=1, start=wednesday)
    r1 = rounds_of(league)[0]
    r1.status = "submission"

    ls.extend_submission_deadline(session, league, r1, minutes=24 * 60)

    assert aware(r1.submission_end_at) == datetime(2026, 3, 9, 9, tzinfo=UTC)
    assert aware(r1.voting_start_at) == aware(r1.submission_end_at)
    assert aware(r1.voting_end_at) == datetime(2026, 3, 10, 9, tzinfo=UTC)


def test_resume_does_not_move_times_that_have_passed_off_weekends(session, clock):
    saturday = datetime(2026, 3, 7, 9, 0, tzinfo=UTC)
    clock.set(saturday)
    league = make_league(session, rounds=1, start=saturday)
    r1 = rounds_of(league)[0]
    r1.status = "submission"
    session.commit()

    ls.pause_league(league)
    session.commit()
    clock.advance(timedelta(hours=5))
    ls.resume_league(session, league)

    # The round already opened on Saturday, so its start just moves by 5h.
    assert aware(r1.submission_start_at) == saturday + timedelta(hours=5)
    assert aware(r1.submission_end_at) == datetime(2026, 3, 9, 14, tzinfo=UTC)


def test_extension_rejects_negative_minutes(session):
    league = make_league(session, rounds=1)
    r1 = rounds_of(league)[0]
    r1.status = "voting"
    with pytest.raises(ValueError):
        ls.extend_voting_deadline(session, league, r1, minutes=-5)


def _times(round_item):
    return (
        aware(round_item.submission_start_at),
        aware(round_item.submission_end_at),
        aware(round_item.voting_start_at),
        aware(round_item.voting_end_at),
    )


def test_skipping_active_round_leaves_later_rounds_on_schedule(session, clock):
    league = make_league(session, rounds=3)
    r1, r2, r3 = rounds_of(league)
    r1.status = "submission"
    session.commit()
    r1_before, r2_before, r3_before = _times(r1), _times(r2), _times(r3)
    clock.advance(timedelta(hours=3))

    ls.skip_round(session, league, r1)
    session.commit()

    assert r1.status == "skipped"
    assert (_times(r1), _times(r2), _times(r3)) == (r1_before, r2_before, r3_before)
    assert r2.status == r3.status == "scheduled"


def test_skipping_scheduled_round_leaves_a_gap(session, clock):
    league = make_league(session, rounds=3)
    r1, r2, r3 = rounds_of(league)
    r1.status = "closed"
    session.commit()
    r3_before = _times(r3)

    ls.skip_round(session, league, r2)
    session.commit()

    assert r2.status == "skipped"
    assert _times(r3) == r3_before
    assert ls.get_active_round(session, league).id == r3.id


def test_skipping_closed_round_is_rejected(session, clock):
    league = make_league(session, rounds=2)
    r1, _ = rounds_of(league)
    r1.status = "closed"
    session.commit()

    with pytest.raises(ValueError):
        ls.skip_round(session, league, r1)


def test_active_round_prefers_running_over_scheduled(session):
    league = make_league(session, rounds=2)
    r1, r2 = rounds_of(league)
    assert ls.get_active_round(session, league).id == r1.id
    r1.status = "closed"
    r2.status = "voting"
    session.commit()
    assert ls.get_active_round(session, league).id == r2.id


# --- finale ----------------------------------------------------------------


def _play_round(session, clock, round_item, votes_by_voter, comments=None):
    """Submit for U1-U3, apply votes {voter: {submitter: points}}, then close."""
    clock.set(aware(round_item.submission_start_at) + timedelta(hours=1))
    subs = {u: submit(session, round_item, u) for u in ("U1", "U2", "U3")}
    clock.set(aware(round_item.voting_start_at) + timedelta(hours=1))
    for voter, votes in votes_by_voter.items():
        vote(
            session,
            round_item,
            voter,
            {subs[u].id: p for u, p in votes.items()},
            comments={
                subs[u].id: text for u, text in (comments or {}).get(voter, {}).items()
            },
        )
    round_item.status = "closed"
    session.commit()
    return subs


def test_league_is_complete_once_every_round_is_closed_or_skipped(session):
    league = make_league(session, rounds=3)
    r1, r2, r3 = rounds_of(league)
    assert not ls.league_is_complete(session, league.id)
    r1.status, r2.status = "closed", "skipped"
    session.commit()
    assert not ls.league_is_complete(session, league.id)
    r3.status = "closed"
    session.commit()
    assert ls.league_is_complete(session, league.id)


def test_finished_league_cannot_be_paused_or_finished_again(session):
    league = make_league(session, rounds=1)
    ls.finish_league(league)
    with pytest.raises(ValueError, match="finished"):
        ls.pause_league(league)
    with pytest.raises(ValueError, match="already finished"):
        ls.finish_league(league)


def test_league_stats_pick_out_highlights(session, clock):
    league = make_league(session, rounds=3)
    r1, r2, r3 = rounds_of(league)
    # Round 1: U2 wins with 6. Round 2: U2 and U3 tie on 3. Round 3: skipped.
    _play_round(
        session,
        clock,
        r1,
        {"U1": {"U2": 3}, "U3": {"U2": 3}},
        comments={"U1": {"U2": "Tune", "U3": "Fun"}, "U3": {"U2": "Yes"}},
    )
    _play_round(session, clock, r2, {"U1": {"U2": 3}, "U2": {"U3": 3}})
    r3.status = "skipped"
    session.commit()

    stats = ls.compute_league_stats(session, league.id)

    assert stats["rounds_played"] == 2
    assert stats["songs"] == 6
    assert stats["players"] == 3
    assert stats["top_song"]["user_id"] == "U2"
    assert stats["top_song"]["points"] == 6
    assert stats["top_song"]["round_number"] == 1
    assert stats["most_round_wins"] == {"wins": 2, "user_ids": ["U2"]}
    assert stats["most_discussed"]["user_id"] == "U2"
    assert stats["most_discussed"]["comments"] == 2


def test_league_stats_with_no_votes_have_no_highlights(session, clock):
    league = make_league(session, rounds=1)
    _play_round(session, clock, rounds_of(league)[0], {})

    stats = ls.compute_league_stats(session, league.id)

    assert stats["songs"] == 3
    assert stats["top_song"] is None
    assert stats["most_round_wins"] is None
    assert stats["most_discussed"] is None
