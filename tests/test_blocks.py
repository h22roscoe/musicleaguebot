from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from src.views import blocks

ROUND = SimpleNamespace(
    id="r1",
    number=2,
    prompt="Songs about the weather",
    submission_end_at=datetime(2026, 3, 4, 9, tzinfo=UTC),
    voting_end_at=datetime(2026, 3, 5, 9, tzinfo=UTC),
)


def _text(block_list) -> str:
    parts = []
    for block in block_list:
        if "text" in block:
            parts.append(block["text"]["text"])
        for el in block.get("elements", []):
            parts.append(el.get("text", "") if isinstance(el.get("text"), str) else "")
    return "\n".join(parts)


def test_voting_post_lists_songs_without_revealing_submitters():
    subs = [
        SimpleNamespace(
            user_id="U1",
            title="Here Comes the Sun",
            artist="The Beatles",
            link="https://example.com/1",
            description="classic",
        ),
        SimpleNamespace(
            user_id="U2",
            title=None,
            artist=None,
            link="https://example.com/2",
            description=None,
        ),
    ]
    text = _text(blocks.build_voting_post_blocks(ROUND, subs))
    assert "Here Comes the Sun" in text
    assert "Unknown title" in text
    assert "U1" not in text and "U2" not in text


def test_results_show_medals_points_and_leaderboard():
    scores = [
        {"title": "A", "artist": "X", "points": 5, "user_id": "U1"},
        {"title": "B", "artist": "Y", "points": 2, "user_id": "U2"},
        {"title": "C", "artist": "Z", "points": 0, "user_id": "U3"},
        {"title": "D", "artist": "W", "points": 0, "user_id": "U4"},
    ]
    leaderboard = [{"user_id": "U1", "points": 12}]
    text = _text(blocks.build_results_blocks(ROUND, scores, leaderboard))
    assert ":first_place_medal: *A* by *X* — 5 pts — <@U1>" in text
    assert ":second_place_medal: *B*" in text
    assert "1. <@U1> — 12 pts" in text


def test_results_use_competition_ranking_for_ties():
    scores = [
        {"title": "A", "artist": "X", "points": 5, "user_id": "U1"},
        {"title": "B", "artist": "Y", "points": 5, "user_id": "U2"},
        {"title": "C", "artist": "Z", "points": 2, "user_id": "U3"},
        {"title": "D", "artist": "W", "points": 1, "user_id": "U4"},
        {"title": "E", "artist": "V", "points": 1, "user_id": "U5"},
    ]
    leaderboard = [
        {"user_id": "U1", "points": 9},
        {"user_id": "U2", "points": 9},
        {"user_id": "U3", "points": 4},
        {"user_id": "U4", "points": 0},
    ]
    text = _text(blocks.build_results_blocks(ROUND, scores, leaderboard))
    assert ":first_place_medal: *A*" in text
    assert ":first_place_medal: *B*" in text
    assert ":third_place_medal: *C*" in text
    assert "4. *D*" in text
    assert "4. *E*" in text
    assert ":second_place_medal:" not in text
    assert "1. <@U1> — 9 pts" in text
    assert "1. <@U2> — 9 pts" in text
    assert "3. <@U3> — 4 pts" in text
    assert "4. <@U4> — 0 pts" in text


def test_results_give_equal_medals_to_ties_in_top_three():
    scores = [
        {"title": "A", "artist": "X", "points": 5, "user_id": "U1"},
        {"title": "B", "artist": "Y", "points": 2, "user_id": "U2"},
        {"title": "C", "artist": "Z", "points": 0, "user_id": "U3"},
        {"title": "D", "artist": "W", "points": 0, "user_id": "U4"},
    ]
    text = _text(blocks.build_results_blocks(ROUND, scores, []))
    assert ":third_place_medal: *C*" in text
    assert ":third_place_medal: *D*" in text


def test_announcement_includes_gif_only_when_given():
    without = blocks.build_round_announcement_blocks(ROUND)
    with_gif = blocks.build_round_announcement_blocks(ROUND, "https://gif")
    assert not any(b["type"] == "image" for b in without)
    assert any(b["type"] == "image" for b in with_gif)


def test_vote_modal_prefills_existing_points():
    subs = [SimpleNamespace(id="s1", title="A", artist="X")]
    view = blocks.build_vote_modal(ROUND, subs, 3, existing_votes={"s1": 2})
    inputs = [b for b in view["blocks"] if b["type"] == "input"]
    assert inputs[0]["element"]["initial_value"] == "2"
