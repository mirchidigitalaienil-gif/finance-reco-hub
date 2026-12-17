# Running the Hub on ENIL's Ubuntu server

The Hub runs at **http://10.158.204.57:8084** on the shared on-prem server, only on ENIL's network.
Everything runs in Docker under the `mirchicwms` account, so it needs no sudo and does not touch the
other apps on that server (Gaana Analytics 8082, IT helpdesk 8083, SoundVault 8081, ...).

```
browser --http:8084--> app container (uvicorn, 2 workers: API + built screens, read-only filesystem)
                          |  private Docker network, no host port
                          v
                       db container (PostgreSQL 17, files in ~/reco-hub/db)
uploads: ~/reco-hub/uploads (bind mount)     backups: ~/reco-hub/backups (nightly, 14 days)
```

## Layout on the server

| Path | What |
| --- | --- |
| `~/reco-hub/.env` | Secrets and settings (chmod 600). Template: `deploy/env.example` |
| `~/reco-hub/release/` | The deployed code (the commit is in `release/RELEASE`); `release.old/` is the one before |
| `~/reco-hub/uploads/` | Every file uploaded to the Hub |
| `~/reco-hub/backups/` | Nightly database dump + uploads archive |
| `~/reco-hub/db/` | The database files (set by `DB_DIR` in `.env`; owned by the postgres user inside Docker, so `ls` may be denied) |
| `~/reco-hub/incoming/` | Where new release tars are uploaded before they are unpacked into `release/` |
| Docker volume `reco-hub_db-data` | The database before it was moved to `~/reco-hub/db`; kept untouched as a fallback |

## Moving the database from the Docker volume to ~/reco-hub/db

One-off, about five minutes of downtime. Back up first (`~/apps/backup-all` or `~/reco-hub/release/deploy/backup.sh`).
The old volume is only read, never deleted, so going back is just removing `DB_DIR` from `.env`.

```bash
cd ~/reco-hub && mkdir -p db incoming
C="docker compose -p reco-hub --env-file $HOME/reco-hub/.env -f $HOME/reco-hub/release/deploy/compose.yaml"
$C stop app db
docker run --rm -v reco-hub_db-data:/from:ro -v $HOME/reco-hub/db:/to postgres:17-alpine \
  sh -c 'test -f /from/PG_VERSION && test -z "$(ls -A /to)" && cp -a /from/. /to/ && chown -R 70:70 /to && echo copied'
echo "DB_DIR=$HOME/reco-hub/db" >> ~/reco-hub/.env
$C up -d
```

## Deploy a new version (from the Mac)

Commit first: only committed code is shipped.

```bash
deploy/deploy.sh
```

It copies `git archive HEAD` to `~/reco-hub/release`, rebuilds the image on the server and restarts the
app. At start the app applies database migrations (`alembic upgrade head`) and makes sure the default
rules exist. A failed migration stops the start and leaves the data as it was.

**Roll back:** `ssh mirchicwms@10.158.204.57`, then
`cd ~/reco-hub && rm -rf release && mv release.old release && cd release/deploy && docker compose -p reco-hub --env-file ~/reco-hub/.env -f compose.yaml up -d --build`.
If the newer version had migrated the database, restore last night's backup too (below).

## Accounts

There are no shared logins on the server. Each person gets their own, so the audit log names who
prepared and who approved each reconciliation.

**Super admins manage accounts in the app: Admin > Users** (Chintan Chauhan is the super admin; ordinary
admins do not see this page). There they add a
person with a temporary password, change name, username or role, set a new temporary password for
someone who forgot theirs, and disable leavers (history kept). Whoever gets a temporary password must
choose their own at the next sign-in; the app allows nothing else until they do. Everyone changes their
own password with the key button next to their name. A super admin cannot disable or demote themselves,
and the last active super admin cannot be removed. Usernames ignore capitals; an email address works.

Roles: **maker** uploads files, runs reconciliations, decides items and submits; **checker** approves or
sends back (never their own run); **admin** does both plus rules and settings; **superadmin** does what an
admin does plus users. After 5 wrong passwords a
username is locked for 15 minutes. Every account change is in the audit log.

The same is possible on the server, for the first super admin or if every super admin is locked out:

```bash
cd ~/reco-hub/release/deploy
alias hub='docker compose -p reco-hub --env-file ~/reco-hub/.env -f compose.yaml exec app python -m app.users'
hub list
hub add someone@timesgroup.com --name "Some One" --role maker   # asks for the password twice
hub passwd someone@timesgroup.com      # new password
hub role someone@timesgroup.com admin  # change role
hub rename someone new.name@timesgroup.com
hub disable someone@timesgroup.com     # leaver: can no longer sign in, history kept
```

Single sign-on with Active Directory (Keycloak) replaces local accounts later without changing the screens.

## Everyday commands (on the server, in `~/reco-hub/release/deploy`)

```bash
C="docker compose -p reco-hub --env-file $HOME/reco-hub/.env -f compose.yaml"
$C ps                      # both containers should be "healthy"
$C logs -f --tail 100 app  # requests and errors
$C restart app
```

Containers restart by themselves after a crash or a server reboot (`restart: unless-stopped`).

## Backups and restore

`deploy/backup.sh` runs from cron at 02:45 every night (`crontab -l`), writes the database dump and an
archive of the uploads to `~/reco-hub/backups/`, checks both can be read, and keeps 14 days. Log:
`~/reco-hub/backups/backup.log`. Copying these to another machine (IT's backup) is still to arrange.

Restore the database from a dump:

```bash
$C stop app
$C exec -T db pg_restore -U reco_hub -d reco_hub --clean --if-exists < ~/reco-hub/backups/reco-hub-YYYYMMDD-HHMMSS.dump
$C start app
```

## First-time setup (done once, 2026-11-03)

```bash
mkdir -p ~/reco-hub/uploads ~/reco-hub/backups && chmod 700 ~/reco-hub
cp deploy/env.example ~/reco-hub/.env && chmod 600 ~/reco-hub/.env
# fill POSTGRES_PASSWORD and SECRET_KEY with: python3 -c "import secrets; print(secrets.token_hex(32))"
```

Then `deploy/deploy.sh` from the Mac, add the accounts, and add the backup line to `crontab -e`:
`45 2 * * * $HOME/reco-hub/release/deploy/backup.sh >> $HOME/reco-hub/backups/backup.log 2>&1`

## Hardening in place

- App container: read-only filesystem, no Linux capabilities, no privilege escalation, 4 GB memory cap.
- Database reachable only from the app (internal Docker network, no host port), its own password.
- Production mode: no API docs page, no dev users; security headers on every response; API answers are
  not cached by browsers; login cookie is `HttpOnly`, `SameSite=Strict`, 8-hour expiry.
- Logs rotate (5 x 20 MB per container).

## Still to do (needs IT)

- **HTTPS.** Today the Hub is plain HTTP on the office network, so passwords and data are not encrypted
  on the wire. IT can put it behind the server's nginx with a certificate (as SoundVault on 8081), then
  set `COOKIE_SECURE=true` in `~/reco-hub/.env` and redeploy.
- **Off-server backups**: copy `~/reco-hub/backups/` to IT's backup storage.
- **Single sign-on** with Active Directory instead of local accounts.
