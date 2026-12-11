# Shared by backup-all and db.

# Database settings from a postgresql:// URL into libpq environment variables, so the password
# never appears on a command line (where any user could read it in ps).
pg_env_from_url() {
  eval "$(python3 -I -c '
import shlex, sys
from urllib.parse import urlsplit, unquote
u = urlsplit(sys.argv[1])
for k, v in (("PGHOST", u.hostname), ("PGPORT", u.port), ("PGUSER", u.username),
             ("PGPASSWORD", u.password), ("PGDATABASE", u.path.lstrip("/"))):
    if v: print(f"export {k}={shlex.quote(unquote(str(v)))}")
' "$1")"
}

soundvault_db_url() { grep -E '^DATABASE_URL=' "$HOME/times-soundvault/.env.production" | cut -d= -f2-; }
