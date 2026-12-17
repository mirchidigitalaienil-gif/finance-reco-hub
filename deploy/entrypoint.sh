#!/bin/sh
# Runs before the web server on every start: bring the database schema up to date, then make sure the
# default rules exist. Both are safe to repeat. A failed migration stops the start (the old data is untouched).
set -eu
alembic upgrade head
python -m app.seed --rules-only
exec "$@"
