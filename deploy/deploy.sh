#!/bin/sh
# Ship the committed code to the server, rebuild and restart: deploy/deploy.sh [user@host]
# Only what is committed goes (git archive HEAD), so the server always runs a known commit.
# The server keeps its own ~/reco-hub/.env, uploads and database; a deploy never touches them.
set -eu
HOST=${1:-mirchicwms@10.158.204.57}
cd "$(git rev-parse --show-toplevel)"
COMMIT=$(git rev-parse --short HEAD)
git diff --quiet HEAD -- . ':!docs' || echo "Note: uncommitted changes are not shipped; deploying $COMMIT"

git archive --format=tar HEAD | ssh "$HOST" "set -e
  cd ~/reco-hub && rm -rf release.new && mkdir release.new && tar -x -C release.new
  echo $COMMIT > release.new/RELEASE
  rm -rf release.old && { [ ! -d release ] || mv release release.old; } && mv release.new release"

ssh "$HOST" "set -e
  cd ~/reco-hub/release/deploy
  docker compose -p reco-hub --env-file ~/reco-hub/.env -f compose.yaml up -d --build
  docker image prune -f > /dev/null
  docker compose -p reco-hub --env-file ~/reco-hub/.env -f compose.yaml ps"
echo "Deployed $COMMIT"
