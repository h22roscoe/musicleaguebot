# Music League Slack App (Bolt for Python)

This is a Bolt for Python app that runs an in-Slack Music League with anonymous submissions,
round-based voting, reminders, and leaderboards.

## Setup

1. Install dependencies:
   - `uv sync`
2. Set environment variables (see `.env.example`).
3. Run the app:
   - Socket Mode: `uv run python -m src.app`
   - HTTP mode: `PORT=3000 uv run python -m src.app`

## Commands

- `/league_create` to create and schedule a new league in the current channel.
- `/league_admin` for creator-only admin actions (pause/resume, extend, skip).

## Notes

- Scheduling uses APScheduler in-process; only run a single instance.
- SQLite is fine for local development; Postgres recommended in production.
- Round timing uses business time: submission/voting durations skip weekends (Sat/Sun).

## Lint & format

- `uvx ruff check src`
- `uvx ruff format src`

## Migrations

- `uv run alembic upgrade head`
