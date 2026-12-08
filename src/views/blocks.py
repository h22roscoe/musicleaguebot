from __future__ import annotations

import json
from datetime import UTC, datetime


def _slack_date(dt: datetime, fmt: str = "{date} {time}"):
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    ts = int(dt.timestamp())
    return f"<!date^{ts}^{fmt}|{dt.isoformat()}>"


PROMPTS_UP_FRONT_OPTION = {
    "text": {"type": "plain_text", "text": "Announce all prompts up front"},
    "description": {
        "type": "plain_text",
        "text": "List every round's prompt in the kickoff post",
    },
    "value": "announce_prompts_up_front",
}


def build_league_config_modal(private_metadata: dict | None = None):
    view = {
        "type": "modal",
        "callback_id": "league_create",
        "title": {"type": "plain_text", "text": "Create League"},
        "submit": {"type": "plain_text", "text": "Next"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "league_name",
                "label": {"type": "plain_text", "text": "League name"},
                "element": {"type": "plain_text_input", "action_id": "value"},
            },
            {
                "type": "input",
                "block_id": "league_description",
                "optional": True,
                "label": {"type": "plain_text", "text": "Theme or description"},
                "hint": {
                    "type": "plain_text",
                    "text": "Shown in the kickoff post.",
                },
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "multiline": True,
                    "max_length": 1000,
                },
            },
            {
                "type": "input",
                "block_id": "rounds_count",
                "label": {"type": "plain_text", "text": "Number of rounds"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "initial_value": "3",
                },
            },
            {
                "type": "input",
                "block_id": "votes_per_player",
                "label": {"type": "plain_text", "text": "Votes per player per round"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "initial_value": "3",
                },
            },
            {
                "type": "input",
                "block_id": "kickoff_options",
                "optional": True,
                "label": {"type": "plain_text", "text": "Kickoff"},
                "element": {
                    "type": "checkboxes",
                    "action_id": "value",
                    "options": [PROMPTS_UP_FRONT_OPTION],
                    "initial_options": [PROMPTS_UP_FRONT_OPTION],
                },
            },
        ],
    }
    if private_metadata is not None:
        view["private_metadata"] = json.dumps(private_metadata)
    return view


def build_round_prompts_modal(rounds_count: int, private_metadata: dict):
    blocks = []
    for idx in range(1, rounds_count + 1):
        blocks.append(
            {"type": "header", "text": {"type": "plain_text", "text": f"Round {idx}"}}
        )
        if idx == 1:
            blocks.append(
                {
                    "type": "input",
                    "block_id": "start_at_1",
                    "optional": True,
                    "label": {"type": "plain_text", "text": "Start time (optional)"},
                    "element": {"type": "datetimepicker", "action_id": "value"},
                }
            )
        blocks.append(
            {
                "type": "input",
                "block_id": f"prompt_{idx}",
                "label": {"type": "plain_text", "text": "Prompt"},
                "element": {"type": "plain_text_input", "action_id": "value"},
            }
        )
        blocks.append(
            {
                "type": "input",
                "block_id": f"sub_end_at_{idx}",
                "label": {"type": "plain_text", "text": "Submission deadline"},
                "element": {"type": "datetimepicker", "action_id": "value"},
            }
        )
        blocks.append(
            {
                "type": "input",
                "block_id": f"vote_end_at_{idx}",
                "label": {"type": "plain_text", "text": "Voting deadline"},
                "element": {"type": "datetimepicker", "action_id": "value"},
            }
        )
    return {
        "type": "modal",
        "callback_id": "league_prompts",
        "title": {"type": "plain_text", "text": "Round Prompts"},
        "submit": {"type": "plain_text", "text": "Create"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "private_metadata": json.dumps(private_metadata),
        "blocks": blocks,
    }


def build_admin_modal(league, round_item, private_metadata: dict):
    round_text = (
        f"Current round: {round_item.number} ({round_item.status})"
        if round_item
        else "No active round found."
    )
    return {
        "type": "modal",
        "callback_id": "league_admin",
        "title": {"type": "plain_text", "text": "League Admin"},
        "submit": {"type": "plain_text", "text": "Apply"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "private_metadata": json.dumps(private_metadata),
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{league.name}*\n{round_text}"},
            },
            {
                "type": "input",
                "block_id": "admin_action",
                "label": {"type": "plain_text", "text": "Action"},
                "element": {
                    "type": "static_select",
                    "action_id": "value",
                    "options": [
                        {
                            "text": {"type": "plain_text", "text": "Pause league"},
                            "value": "pause",
                        },
                        {
                            "text": {"type": "plain_text", "text": "Resume league"},
                            "value": "resume",
                        },
                        {
                            "text": {
                                "type": "plain_text",
                                "text": "Extend submission deadline",
                            },
                            "value": "extend_submission",
                        },
                        {
                            "text": {
                                "type": "plain_text",
                                "text": "Extend voting deadline",
                            },
                            "value": "extend_voting",
                        },
                        {
                            "text": {
                                "type": "plain_text",
                                "text": "Skip current round",
                            },
                            "value": "skip_round",
                        },
                        {
                            "text": {
                                "type": "plain_text",
                                "text": "Update current prompt",
                            },
                            "value": "update_prompt",
                        },
                    ],
                },
            },
            {
                "type": "input",
                "block_id": "minutes",
                "optional": True,
                "label": {"type": "plain_text", "text": "Minutes to extend"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "placeholder": {"type": "plain_text", "text": "e.g. 60"},
                },
            },
            {
                "type": "input",
                "block_id": "prompt",
                "optional": True,
                "label": {"type": "plain_text", "text": "New prompt text"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "placeholder": {
                        "type": "plain_text",
                        "text": "Only needed for prompt updates",
                    },
                },
            },
        ],
    }


def build_round_announcement_blocks(round_data, gif_url: str | None = None):
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Round {round_data.number} is live!",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Prompt:* *{round_data.prompt}*",
            },
        },
    ]
    if gif_url:
        blocks.append(
            {
                "type": "image",
                "image_url": gif_url,
                "alt_text": round_data.prompt,
            }
        )
    blocks.extend(
        [
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": (
                            "Submissions open until "
                            f"{_slack_date(round_data.submission_end_at)}"
                        ),
                    }
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Submit song"},
                        "action_id": "submit_song",
                        "value": round_data.id,
                    }
                ],
            },
        ]
    )
    return blocks


def build_kickoff_blocks(league, rounds):
    """The post that opens a league: theme, rules and the full schedule."""
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f":tada: {league.name} is starting!",
                "emoji": True,
            },
        }
    ]
    if league.description:
        quoted = "\n".join(f"> {line}" for line in league.description.splitlines())
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": quoted}})

    points = league.votes_per_player
    rules = "\n".join(
        [
            "*How it works*",
            "• Each round has a prompt. When it opens, hit *Submit song* and pick "
            "one track that fits. You can change it until submissions close.",
            "• When submissions close, every song is posted in a random order "
            "with no names attached, and voting opens.",
            f"• Everyone gets *{points}* point{'s' if points != 1 else ''} per "
            "round to spread across the songs. They must all be used, and you "
            "can't vote for your own.",
            "• When voting closes, the results reveal who picked what and the "
            "overall leaderboard updates.",
            "• Reminders go out 24 hours and 1 hour before each deadline.",
        ]
    )
    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": rules}})
    blocks.append({"type": "divider"})
    blocks.append(
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Schedule* ({len(rounds)} round"
                f"{'s' if len(rounds) != 1 else ''})",
            },
        }
    )
    date_fmt = "{date_short_pretty} {time}"
    for round_item in sorted(rounds, key=lambda r: r.number):
        if league.announce_prompts_up_front:
            prompt = f"*{round_item.prompt}*"
        else:
            prompt = "_prompt revealed when the round opens_"
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Round {round_item.number}:* {prompt}\n"
                        f"Opens {_slack_date(round_item.submission_start_at, date_fmt)}"
                        " · submit by "
                        f"{_slack_date(round_item.submission_end_at, date_fmt)}"
                        " · vote by "
                        f"{_slack_date(round_item.voting_end_at, date_fmt)}"
                    ),
                },
            }
        )
    return blocks


def build_submission_modal(
    round_id: str,
    prompt: str,
    *,
    link: str | None = None,
    title: str | None = None,
    artist: str | None = None,
    description: str | None = None,
):
    link_element = {"type": "plain_text_input", "action_id": "value"}
    if link:
        link_element["initial_value"] = link
    title_element = {"type": "plain_text_input", "action_id": "value"}
    if title:
        title_element["initial_value"] = title
    artist_element = {"type": "plain_text_input", "action_id": "value"}
    if artist:
        artist_element["initial_value"] = artist
    description_element = {
        "type": "plain_text_input",
        "action_id": "value",
        "multiline": True,
    }
    if description:
        description_element["initial_value"] = description
    return {
        "type": "modal",
        "callback_id": "submit_song",
        "title": {"type": "plain_text", "text": "Submit Song"},
        "submit": {"type": "plain_text", "text": "Submit"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "private_metadata": round_id,
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"Prompt: *{prompt}*"},
            },
            {
                "type": "input",
                "block_id": "link",
                "label": {"type": "plain_text", "text": "Song link"},
                "element": link_element,
            },
            {
                "type": "input",
                "block_id": "title",
                "optional": True,
                "label": {"type": "plain_text", "text": "Track title"},
                "element": title_element,
            },
            {
                "type": "input",
                "block_id": "artist",
                "optional": True,
                "label": {"type": "plain_text", "text": "Artist"},
                "element": artist_element,
            },
            {
                "type": "input",
                "block_id": "description",
                "optional": True,
                "label": {"type": "plain_text", "text": "Description"},
                "element": description_element,
            },
        ],
    }


def build_voting_post_blocks(round_data, submissions):
    submission_lines = []
    for idx, submission in enumerate(submissions, start=1):
        title = submission.title or "Unknown title"
        artist = submission.artist or "Unknown artist"
        description = ""
        if getattr(submission, "description", None):
            description = f"\n_{submission.description}_"
        submission_lines.append(
            f"{idx}. *{title}* by *{artist}* — {submission.link}{description}"
        )
    submission_text = "\n".join(submission_lines) or "_No submissions yet._"
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Round {round_data.number} voting is open!*",
            },
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": submission_text},
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"Voting closes {_slack_date(round_data.voting_end_at)}",
                }
            ],
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Vote"},
                    "action_id": "vote_round",
                    "value": round_data.id,
                }
            ],
        },
    ]


COMMENT_BLOCK_PREFIX = "comment:"


def build_vote_modal(
    round_data,
    submissions,
    votes_per_player: int,
    existing_votes=None,
    existing_comments=None,
):
    existing_votes = existing_votes or {}
    existing_comments = existing_comments or {}
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"Allocate *{votes_per_player}* points across submissions.\n"
                    "Comments are optional, allowed on any song, and posted "
                    "anonymously with the results."
                ),
            },
        }
    ]
    for submission in submissions:
        title = submission.title or "Unknown title"
        artist = submission.artist or "Unknown artist"
        initial_value = str(existing_votes.get(submission.id, 0))
        blocks.append(
            {
                "type": "input",
                "block_id": submission.id,
                "label": {"type": "plain_text", "text": f"{title} — {artist}"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "points",
                    "initial_value": initial_value,
                },
            }
        )
        comment_element = {
            "type": "plain_text_input",
            "action_id": "comment",
            "max_length": 500,
            "placeholder": {"type": "plain_text", "text": "Anonymous comment"},
        }
        if existing_comments.get(submission.id):
            comment_element["initial_value"] = existing_comments[submission.id]
        blocks.append(
            {
                "type": "input",
                "block_id": f"{COMMENT_BLOCK_PREFIX}{submission.id}",
                "optional": True,
                "label": {"type": "plain_text", "text": "Comment"},
                "element": comment_element,
            }
        )
    return {
        "type": "modal",
        "callback_id": "submit_votes",
        "title": {"type": "plain_text", "text": "Vote"},
        "submit": {"type": "plain_text", "text": "Submit"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "private_metadata": round_data.id,
        "blocks": blocks,
    }


def _competition_ranks(rows) -> list[int]:
    """Standard competition ranking ("1224") for rows sorted by points desc."""
    ranks = []
    for idx, row in enumerate(rows, start=1):
        if ranks and row["points"] == rows[idx - 2]["points"]:
            ranks.append(ranks[-1])
        else:
            ranks.append(idx)
    return ranks


def build_results_blocks(round_data, round_scores, leaderboard_scores):
    round_lines = []
    for rank, row in zip(_competition_ranks(round_scores), round_scores, strict=True):
        medal = {
            1: ":first_place_medal:",
            2: ":second_place_medal:",
            3: ":third_place_medal:",
        }.get(rank)
        prefix = medal if medal else f"{rank}."
        round_lines.append(
            f"{prefix} *{row['title']}* by *{row['artist']}* — "
            f"{row['points']} pts — <@{row['user_id']}>"
        )
    leaderboard_lines = []
    for rank, row in zip(
        _competition_ranks(leaderboard_scores), leaderboard_scores, strict=True
    ):
        leaderboard_lines.append(f"{rank}. <@{row['user_id']}> — {row['points']} pts")

    round_text = "\n".join(round_lines) or "_No scores yet._"
    leaderboard_text = "\n".join(leaderboard_lines) or "_No leaderboard yet._"

    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Round {round_data.number} results*"},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": round_text}},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*Overall leaderboard*"},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": leaderboard_text}},
    ]


def _escape_mrkdwn(text: str) -> str:
    """Escape user text so it can't form Slack mentions or links."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_song_comment_blocks(song, comments: list[str]):
    """One thread reply under the round results: a song and its anonymous
    comments. Each comment gets its own block to stay under Slack's per-block
    text limit."""
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f":speech_balloon: *{_escape_mrkdwn(song['title'])}* "
                    f"by *{_escape_mrkdwn(song['artist'])}*"
                ),
            },
        }
    ]
    for comment in comments[:49]:
        quoted = "\n".join(f"> {line}" for line in _escape_mrkdwn(comment).splitlines())
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": quoted}})
    return blocks


_MEDALS = {
    1: ":first_place_medal:",
    2: ":second_place_medal:",
    3: ":third_place_medal:",
}


def _mentions(user_ids) -> str:
    names = [f"<@{user_id}>" for user_id in user_ids]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def build_finale_blocks(league, leaderboard, stats):
    """The post that ends a league: champion, podium and highlights."""
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f":trophy: {league.name} is over!",
                "emoji": True,
            },
        }
    ]
    ranks = _competition_ranks(leaderboard)
    champions = [
        row["user_id"]
        for rank, row in zip(ranks, leaderboard, strict=True)
        if rank == 1 and row["points"] > 0
    ]
    if champions:
        title = "Champion" if len(champions) == 1 else "Joint champions"
        points = leaderboard[0]["points"]
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{title}:* {_mentions(champions)} "
                    f"with *{_plural(points, 'point')}*! :crown:",
                },
            }
        )
        podium = [
            f"{_MEDALS[rank]} <@{row['user_id']}> — {row['points']} pts"
            for rank, row in zip(ranks, leaderboard, strict=True)
            if rank <= 3
        ]
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(podium)},
            }
        )
    else:
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "_No points were scored._"},
            }
        )

    highlights = [
        f"• {_plural(stats['rounds_played'], 'round')}, "
        f"{_plural(stats['songs'], 'song')}, "
        f"{_plural(stats['players'], 'player')}"
    ]
    top_song = stats.get("top_song")
    if top_song:
        highlights.append(
            f"• *Top song:* *{_escape_mrkdwn(top_song['title'])}* by "
            f"*{_escape_mrkdwn(top_song['artist'])}* "
            f"({top_song['points']} pts in round {top_song['round_number']}, "
            f"picked by <@{top_song['user_id']}>)"
        )
    most_wins = stats.get("most_round_wins")
    if most_wins:
        highlights.append(
            f"• *Most round wins:* {_mentions(most_wins['user_ids'])} "
            f"({most_wins['wins']})"
        )
    most_discussed = stats.get("most_discussed")
    if most_discussed:
        highlights.append(
            f"• *Most talked about:* *{_escape_mrkdwn(most_discussed['title'])}* "
            f"by *{_escape_mrkdwn(most_discussed['artist'])}* "
            f"({_plural(most_discussed['comments'], 'comment')}, "
            f"picked by <@{most_discussed['user_id']}>)"
        )
    blocks.append({"type": "divider"})
    blocks.append(
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Highlights*\n" + "\n".join(highlights),
            },
        }
    )
    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "Thanks for playing! Start another league "
                    "with `/league_create`.",
                }
            ],
        }
    )
    return blocks
