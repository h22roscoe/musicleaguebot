# 🎵 Music League for Slack

A Slack bot for running a [Music League](https://musicleague.com/)-style game in a channel.

Each round has a **prompt** ("songs about the weather", "a cover better than the original", …). Everyone submits the song they think best matches it, then votes anonymously for their favourites. Scores are tallied at the end of each round and posted with an **overall leaderboard** for the whole league.

## How a league runs

1. **Create.** Someone runs `/league_create` in the channel, names the league, picks the number of rounds and how many points each player gets to give out per round, then sets a prompt and deadlines for every round. They can also add a theme or description. The bot then posts a **kickoff** message with the theme, the rules and the full schedule. Every round's prompt is listed unless **Announce all prompts up front** is unticked, in which case each prompt stays hidden until its round opens.
2. **Submit.** When a round opens, the bot announces the prompt (with a matching GIF if Giphy is configured). Players hit **Submit song** to share a link, plus an optional title, artist and note. Submissions can be changed until the deadline.
3. **Vote.** When submissions close, the bot posts every song without saying who sent it. Players hit **Vote** and spread their points across the other songs (you can't vote for your own). They can also leave an anonymous comment on any song, even one they give no points. Votes and comments can be changed until voting closes.
4. **Results.** When voting closes, the bot posts the round's ranking, revealing who submitted each song, and the updated league leaderboard. Comments are posted in a thread under the results, one reply per song, naming the song but never who wrote the comment. The next round opens five minutes later.
5. **Finale.** After the last round's results (or when the last round is skipped), the bot crowns the champion, shows the podium and lists some highlights: the top-scoring song, who won the most rounds and the most talked-about song.

Along the way the bot posts reminders 24 hours and 1 hour before each deadline, and pings anyone who has submitted a song but not yet voted.

## Commands

| Command | Who | What it does |
|---|---|---|
| `/league_create` | anyone | Create and schedule a new league in the current channel |
| `/league_admin` | the league's creator | Pause or resume the league, extend the current submission or voting deadline, skip the current round, or change its prompt |

What the admin actions do to the schedule:

- **Skip** drops the current round. Every other round keeps its dates, so the next round still opens when it was always going to.
- **Pause and resume** push the remaining rounds back by however long the league was paused.
- **Extend** pushes the current deadline, and every round after it, back by the extra time.

Leagues are weekday-only. When you create one, a start time or deadline on a Saturday or Sunday (UTC) is rejected, as is a voting deadline that would make the next round open on a weekend. When pausing or extending moves a deadline onto a Saturday or Sunday, it rolls to Monday at the same time of day. Everything after it moves by the same amount, so each phase keeps its length and rounds keep their gaps.

## Setting up the Slack app

1. Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → **From a manifest**, pick your workspace and paste in [`manifest.yml`](manifest.yml). It sets up both slash commands, interactivity, Socket Mode and the two bot scopes (`chat:write`, `commands`).
2. **Install** the app to the workspace and copy the **Bot User OAuth Token** (`xoxb-…`).
3. Under **Basic Information**, copy the **Signing Secret**, and create an **App-Level Token** with the `connections:write` scope (`xapp-…`) for Socket Mode.
4. Invite the bot to the channel you want to play in: `/invite @Music League`.

## Running locally

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
cp .env.example .env   # then fill in the tokens from above
uv run python -m src.app
```

| Variable | Required | Notes |
|---|---|---|
| `SLACK_BOT_TOKEN` | yes | `xoxb-…` |
| `SLACK_SIGNING_SECRET` | yes | |
| `SLACK_APP_TOKEN` | for Socket Mode | `xapp-…`. Without it the app serves HTTP on `$PORT` (default 3000) instead. |
| `DATABASE_URL` | no | Defaults to `sqlite:///./music_league.db`. Postgres works too. |
| `GIPHY_API_KEY` | no | Adds a GIF matching the prompt to round announcements. |
| `LOG_LEVEL` | no | Defaults to `INFO`. |

The app creates any missing tables on startup. For an existing database, apply schema changes with:

```sh
uv run alembic upgrade head
```

Rounds are scheduled with APScheduler inside the app process and re-created from the database on restart, so **run exactly one instance**.

## Deploying to Fly.io

The repo includes a `Dockerfile` and `fly.toml` (one always-on machine in `lhr`, with a volume mounted at `/data` for SQLite):

```sh
fly volumes create data --size 1
fly secrets set SLACK_BOT_TOKEN=xoxb-… SLACK_SIGNING_SECRET=… SLACK_APP_TOKEN=xapp-… \
  DATABASE_URL=sqlite:////data/music_league.db
fly deploy
```

Keep `min_machines_running = 1`: in Socket Mode the bot receives no inbound HTTP traffic, so Fly would otherwise stop the machine and the scheduler with it.

### Automatic deploys

`.github/workflows/deploy.yml` deploys `main` to Fly after CI passes, and only once a reviewer approves the run. One-time setup:

1. Create a token that can only deploy this app:
   `fly tokens create deploy -a musicleaguebot --expiry 8760h`
2. In GitHub → Settings → Environments, create **production**:
   - **Required reviewers**: yourself
   - **Deployment branches**: `main` only
   - **Environment secret** `FLY_API_TOKEN`: the token from step 1

Then every push to `main` waits in Actions for your approval before it deploys. The workflow:

- refuses to deploy changes to `alembic/versions`. When no league is running, start it by hand (Actions → Deploy → Run workflow) with **allow migrations** ticked, then run `fly ssh console -a musicleaguebot -C "uv run alembic upgrade head"` as soon as it finishes. The first deploy through the workflow needs this too, because it can't yet tell what's live;
- refuses if the app has more than one machine (SQLite on one volume), deploys with `--ha=false`, and checks a minute later that the bot is still running;
- tags each image `git-<sha>`. To roll back: `fly releases -a musicleaguebot --image`, then `fly deploy -a musicleaguebot --ha=false --image <previous image>`.

A deploy restarts the bot for a few seconds. Anything due during that time runs as soon as it's back, but a reminder that falls exactly in that window is skipped.

## Development

```sh
uvx ruff check src
uvx ruff format src
```

Project layout:

```
src/
  app.py               # Bolt app, wiring and Socket Mode / HTTP entry point
  models.py            # SQLAlchemy models: League, Round, Submission, Vote
  handlers/            # slash commands, button actions and modal submissions
  services/
    league_service.py  # league rules: scheduling, submissions, votes, scoring
    scheduler.py       # APScheduler jobs: announcements, voting, results, reminders
    giphy.py           # optional GIF lookup for round prompts
  views/blocks.py      # Block Kit messages and modals
alembic/               # database migrations
```
