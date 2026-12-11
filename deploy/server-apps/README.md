# Apps on this server (10.158.204.57)

Everything about the four apps in one place. Each app folder below holds shortcuts (symlinks) to
where the app really lives, so nothing had to move and nothing was restarted.

    ~/apps/status                     is every app up, and when was each last backed up
    ~/apps/backup-all                 back up every app now (cron does this nightly at 02:45)
    ~/apps/db finance-reco-hub        look inside an app's database, read-only
    cd ~/apps/<app>                   then: code/  data/  settings  backups/

## The apps

| App | Address | Runs as | Database | Files |
|---|---|---|---|---|
| finance-reco-hub | http://10.158.204.57:8084 | Docker project `reco-hub` (app + db) | PostgreSQL 17 **inside Docker** (`reco_hub`) | uploads in `data/` |
| gaana-analytics | http://10.158.204.57:8082 (password) | Docker project `gaana-analytics` (api + web), nginx in front | none | `data/latest-analysis.json`, `uploads/` |
| it-helpdesk | http://10.158.204.57:8083 | Docker project `enil-it-helpdesk` (api + worker), nginx in front | server PostgreSQL 18 (`it_helpdesk`) | attachments in `data/` |
| times-soundvault | https://10.158.204.57:8081 | Docker project `soundvault` (web + 3 workers), nginx in front | server PostgreSQL 18 (`soundvault`) | audio is in **OneDrive**; `data/` holds temp folders only |

## Each app folder

| Shortcut | finance-reco-hub | gaana-analytics | it-helpdesk | times-soundvault |
|---|---|---|---|---|
| `code/` | ~/reco-hub/release | /opt/gaana-analytics | /opt/it-helpdesk 🔒 | ~/times-soundvault |
| `settings` | ~/reco-hub/.env | /opt/gaana-analytics/.env | /opt/it-helpdesk/api/.env 🔒 | ~/times-soundvault/.env.production |
| `data/` | ~/reco-hub/uploads | /var/lib/gaana-analytics | /var/lib/it-helpdesk 🔒 | ~/soundvault-data |
| `backups/` | ~/apps/backups/finance-reco-hub | ~/apps/backups/gaana-analytics | /var/backups/it-helpdesk 🔒 | ~/apps/backups/times-soundvault |

🔒 owned by the `helpdesk` user: open it with `sudo` (e.g. `sudo ls ~/apps/it-helpdesk/backups/`).

`settings` files hold passwords and keys. Do not copy them off the server or paste them anywhere.

## Backups

`~/apps/backups/<app>/` holds, for every night, the **database dump** (`.dump`), the **files**
(`.tar.gz`) and the **settings** (`-settings-….tar.gz`, needed for a restore). 14 days are kept.
`~/apps/backups/backup.log` says what each night did; `~/apps/status` shows the age of the newest.

IT Helpdesk backs itself up (systemd `it-helpdesk-backup.timer`, 02:30, as the `helpdesk` user) to
/var/backups/it-helpdesk. Radio Mirchi CWMS (port 3001, ~/backups, 02:30) and Mirchi Airplay
(port 8088, /mirchi_analytics) are not part of this folder.

These copies are on the same disk as the apps: they protect against mistakes, not a dead disk.
Copy `~/apps/backups` to another ENIL machine regularly; it must stay inside ENIL's network.

The nightly run is one crontab line (`crontab -e`):

    45 2 * * * $HOME/apps/backup-all >> $HOME/apps/backups/backup.log 2>&1

## Restore a database (example: Finance Reco Hub)

Stop the app, restore into the running database container, start the app:

    cd ~/reco-hub/release/deploy
    C="docker compose -p reco-hub --env-file $HOME/reco-hub/.env -f compose.yaml"
    $C stop app
    $C exec -T db pg_restore -U reco_hub -d reco_hub --clean --if-exists < ~/apps/backups/finance-reco-hub/reco-hub-YYYYMMDD-HHMMSS.dump
    $C start app

SoundVault's dump restores with `pg_restore --clean --if-exists -d soundvault <file>` against the
server PostgreSQL (stop the `soundvault` containers first). Files: `tar -xzf <file> -C /` for
Gaana; `tar -xzf <file> -C ~/reco-hub` for the Reco Hub uploads.

## Day-to-day

| Task | Command |
|---|---|
| Logs of an app | `docker compose -p <project> logs -f --tail 100` (project names in the first table) |
| Restart an app | `docker compose -p <project> restart` |
| Update Finance Reco Hub | from the Mac: `deploy/deploy.sh` in the repo (see its docs/deploy.md) |
| Update Gaana Analytics | `/opt/gaana-analytics/deploy/update.sh` |
| Update SoundVault | `~/times-soundvault/scripts/server-docker.sh` |
| Free disk used by old Docker builds | `docker builder prune` (safe; next builds are slower) |
