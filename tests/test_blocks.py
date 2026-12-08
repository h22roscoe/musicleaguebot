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


def test_vote_modal_has_optional_prefilled_comment_per_song():
    subs = [
        SimpleNamespace(id="s1", title="A", artist="X"),
        SimpleNamespace(id="s2", title="B", artist="Y"),
    ]
    view = blocks.build_vote_modal(ROUND, subs, 3, existing_comments={"s2": "Nice"})
    comments = {
        b["block_id"]: b
        for b in view["blocks"]
        if b.get("block_id", "").startswith(blocks.COMMENT_BLOCK_PREFIX)
    }
    assert set(comments) == {"comment:s1", "comment:s2"}
    assert all(b["optional"] for b in comments.values())
    assert "initial_value" not in comments["comment:s1"]["element"]
    assert comments["comment:s2"]["element"]["initial_value"] == "Nice"


def _kickoff_league(**overrides):
    fields = dict(
        name="Office League",
        description="Songs from films\nNo soundtracks",
        votes_per_player=3,
        announce_prompts_up_front=True,
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


KICKOFF_ROUNDS = [
    SimpleNamespace(
        number=2,
        prompt="Second prompt",
        submission_start_at=datetime(2026, 3, 5, 9, tzinfo=UTC),
        submission_end_at=datetime(2026, 3, 7, 9, tzinfo=UTC),
        voting_end_at=datetime(2026, 3, 8, 9, tzinfo=UTC),
    ),
    SimpleNamespace(
        number=1,
        prompt="First prompt",
        submission_start_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
        submission_end_at=datetime(2026, 3, 4, 9, tzinfo=UTC),
        voting_end_at=datetime(2026, 3, 5, 9, tzinfo=UTC),
    ),
]


def test_kickoff_shows_theme_rules_and_schedule_in_round_order():
    text = _text(blocks.build_kickoff_blocks(_kickoff_league(), KICKOFF_ROUNDS))
    assert "Office League is starting!" in text
    assert "> Songs from films\n> No soundtracks" in text
    assert "*3* points per round" in text
    assert "*Schedule* (2 rounds)" in text
    assert text.index("*Round 1:* *First prompt*") < text.index(
        "*Round 2:* *Second prompt*"
    )
    first_open = int(datetime(2026, 3, 2, 9, tzinfo=UTC).timestamp())
    assert f"<!date^{first_open}^" in text


def test_kickoff_hides_prompts_when_not_announced_up_front():
    league = _kickoff_league(announce_prompts_up_front=False, description=None)
    rendered = blocks.build_kickoff_blocks(league, KICKOFF_ROUNDS)
    text = _text(rendered)
    assert "First prompt" not in text
    assert "Second prompt" not in text
    assert text.count("prompt revealed when the round opens") == 2
    assert not any(b["text"]["text"].startswith(">") for b in rendered if "text" in b)


def test_kickoff_says_point_for_a_single_vote():
    text = _text(blocks.build_kickoff_blocks(_kickoff_league(votes_per_player=1), []))
    assert "*1* point per round" in text
    assert "*Schedule* (0 rounds)" in text


def test_song_comments_are_quoted_and_escaped():
    song = {"title": "A <b>", "artist": "X & Y"}
    rendered = blocks.build_song_comment_blocks(
        song, ["Great\nreally great", "<!channel> listen"]
    )
    text = _text(rendered)
    assert "*A &lt;b&gt;* by *X &amp; Y*" in text
    assert "> Great\n> really great" in text
    assert "> &lt;!channel&gt; listen" in text
    assert "<!channel>" not in text


def test_song_comment_blocks_stay_under_slacks_block_limit():
    rendered = blocks.build_song_comment_blocks(
        {"title": "A", "artist": "X"}, ["hi"] * 80
    )
    assert len(rendered) == 50


FINALE_LEAGUE = SimpleNamespace(name="Office League")
FINALE_STATS = {
    "rounds_played": 3,
    "songs": 9,
    "players": 3,
    "top_song": {
        "title": "Song <A>",
        "artist": "Band",
        "user_id": "U2",
        "points": 6,
        "round_number": 1,
    },
    "most_round_wins": {"wins": 2, "user_ids": ["U2"]},
    "most_discussed": {
        "title": "Song B",
        "artist": "Other",
        "user_id": "U3",
        "comments": 1,
    },
}


def test_finale_names_champion_podium_and_highlights():
    leaderboard = [
        {"user_id": "U2", "points": 9},
        {"user_id": "U3", "points": 5},
        {"user_id": "U1", "points": 5},
        {"user_id": "U4", "points": 1},
    ]
    text = _text(blocks.build_finale_blocks(FINALE_LEAGUE, leaderboard, FINALE_STATS))
    assert "Office League is over!" in text
    assert "*Champion:* <@U2> with *9 points*" in text
    assert ":second_place_medal: <@U3>" in text
    assert ":second_place_medal: <@U1>" in text
    assert "<@U4>" not in text
    assert "3 rounds, 9 songs, 3 players" in text
    assert "*Top song:* *Song &lt;A&gt;* by *Band* (6 pts in round 1" in text
    assert "*Most round wins:* <@U2> (2)" in text
    assert "(1 comment, picked by <@U3>)" in text


def test_finale_shares_the_title_between_tied_champions():
    leaderboard = [
        {"user_id": "U1", "points": 4},
        {"user_id": "U2", "points": 4},
        {"user_id": "U3", "points": 4},
    ]
    text = _text(blocks.build_finale_blocks(FINALE_LEAGUE, leaderboard, FINALE_STATS))
    assert "*Joint champions:* <@U1>, <@U2> and <@U3> with *4 points*" in text


def test_finale_without_points_skips_podium_and_highlights():
    stats = {"rounds_played": 1, "songs": 2, "players": 2}
    leaderboard = [{"user_id": "U1", "points": 0}, {"user_id": "U2", "points": 0}]
    text = _text(blocks.build_finale_blocks(FINALE_LEAGUE, leaderboard, stats))
    assert "No points were scored" in text
    assert "medal" not in text
    assert "Top song" not in text
    assert "1 round, 2 songs, 2 players" in text
