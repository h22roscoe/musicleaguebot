#!/usr/bin/env bash
# Refuse to deploy database migrations unless a person has confirmed it.
#
# Compares the commit being deployed with the last successful production
# deploy. If alembic/versions changed, or the last deploy can't be found,
# the deploy only goes ahead when ALLOW_MIGRATIONS is "true", which is set by
# ticking the box on a manual run.
#
# Needs: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_SHA, ALLOW_MIGRATIONS, and full
# git history in the checkout.
set -euo pipefail

summary="${GITHUB_STEP_SUMMARY:-/dev/stdout}"

last_deployed=""
while IFS=: read -r id sha; do
  [ -n "$id" ] || continue
  state=$(gh api "repos/$GITHUB_REPOSITORY/deployments/$id/statuses?per_page=1" \
    --jq '.[0].state // ""')
  if [ "$state" = "success" ]; then
    last_deployed="$sha"
    break
  fi
done < <(gh api "repos/$GITHUB_REPOSITORY/deployments?environment=production&per_page=30" \
  --jq '.[] | "\(.id):\(.sha)"')

if [ -n "$last_deployed" ] && git cat-file -e "$last_deployed^{commit}" 2>/dev/null; then
  changed=$(git diff --name-only "$last_deployed" "$GITHUB_SHA" -- alembic/versions)
  reason="Migrations changed since the last deploy (${last_deployed:0:7}):"
else
  changed="(unknown)"
  reason="Couldn't find the last successful production deploy, so can't rule out migrations."
fi

if [ -z "$changed" ]; then
  echo "No migrations since ${last_deployed:0:7}. Safe to deploy." | tee -a "$summary"
  exit 0
fi

{
  echo "### Database migrations"
  echo "$reason"
  echo '```'
  echo "$changed"
  echo '```'
} >> "$summary"

if [ "${ALLOW_MIGRATIONS:-false}" != "true" ]; then
  {
    echo "**Not deployed.** When no league is running, deploy by hand from"
    echo "Actions → Deploy → Run workflow, and tick \"allow migrations\"."
  } >> "$summary"
  echo "::error::Deploy includes database migrations; run it manually with allow_migrations ticked."
  exit 1
fi

{
  echo "Confirmed on a manual run. **As soon as the deploy finishes, run:**"
  echo '```'
  echo "fly ssh console -a musicleaguebot -C \"uv run alembic upgrade head\""
  echo '```'
} >> "$summary"
