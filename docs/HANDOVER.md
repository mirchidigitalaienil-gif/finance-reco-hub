# ENIL digital apps: handover

*Prepared 3 November 2026. Facts checked on the servers and in GitHub that day.*

This hands over four running apps: three on ENIL's Ubuntu server and one on an Azure Windows VM. It
starts with a one-page summary, then gives each server and each app in detail, and ends with the open
items and the other, smaller tools.

> **No passwords or keys are written in this document.** Each section says which file or account holds
> them. Hand those over in person. Every app keeps its secrets in one settings file on its server, and
> that file must never be copied off the server, emailed or pasted into an AI tool.

---

## 1. Summary

| App | What it does | Where it runs | Address | Code (GitHub) | Sign-in |
|---|---|---|---|---|---|
| **Finance Reco Hub** | Monthly revenue and bank reconciliations for Finance, maker/checker sign-off | Ubuntu, Docker | http://10.158.204.57:8084 | `digitalaienil-commits/finance-reco-hub` | Username + password per person |
| **Times SoundVault** | Background-music library for the news TV channels: intake, review, search, download | Ubuntu, Docker | https://10.158.204.57:8081 | `digitalaienil-commits/times-soundvault` | 6-digit code emailed to an @timesgroup.com address |
| **Gaana Analytics** | Gaana subscription dashboards: cohorts, trials, retention, retargeting | Ubuntu, Docker | http://10.158.204.57:8082 | **Not in Git** (only on the server) | One shared password (user `gaana`) |
| **Radio Mirchi CWMS** | Creative workflow for radio ads: briefs, copywriters, producers, approvals | Azure Windows VM, PM2 | http://20.235.200.102:3003 | `ChintanChauhan13/radiomirchi-cwms` | Code emailed to the person (no passwords) |

**Servers**

| Server | Address | How to get in | Account |
|---|---|---|---|
| Ubuntu (on-prem, ENIL) | `10.158.204.57`, office network or VPN only | SSH: `ssh mirchicwms@10.158.204.57` | `mirchicwms` (SSH key; its password is needed for `sudo`) |
| Azure Windows VM `wcienilnds001` | `20.235.200.102` | Remote Desktop on port `49192` (no SSH) | `dev_admin` |

**Backups at a glance**

| App | Nightly backup | Where |
|---|---|---|
| Finance Reco Hub | Yes, 02:45, kept 14 days | `~/apps/backups/finance-reco-hub/` on Ubuntu |
| Times SoundVault | Yes, 02:45, kept 14 days (database and settings; audio is in OneDrive) | `~/apps/backups/times-soundvault/` |
| Gaana Analytics | Yes, 02:45, kept 14 days | `~/apps/backups/gaana-analytics/` |
| CWMS (Azure) | **No.** Only a backup before each release | `C:\CWMS_BACKUPS` |

All backups sit on the same machine as the app. Copying them to another ENIL machine is still to do
(section 7).

**Accounts the apps depend on**

| Account | Used by | For |
|---|---|---|
| GitHub organisation `digitalaienil-commits` | Reco Hub, SoundVault, Mirchi Events, IT Helpdesk | Source code |
| GitHub user `ChintanChauhan13` | CWMS | Source code (a personal account: move it to the organisation) |
| Gmail `digital.aienil@gmail.com` | SoundVault, CWMS | Sends the sign-in codes and notifications |
| Gmail `mirchidigital.aienil@gmail.com` | Mirchi Airplay Analytics | Sends its emails |
| Microsoft 365 app registration (Graph) | SoundVault | Stores the audio in SharePoint/OneDrive |
| Google Gemini API key | SoundVault, CWMS, Gaana (optional) | AI metadata and suggestions |
| Vercel `digital.aienil` | Mirchi Events website | Hosting |

---

## 2. Before you start: access checklist

- [ ] On the ENIL office network or VPN (the Ubuntu server is not reachable from outside).
- [ ] Your SSH key added to `mirchicwms@10.158.204.57`. From a Mac or Linux: `ssh-copy-id mirchicwms@10.158.204.57`.
- [ ] The `mirchicwms` password, for `sudo`: nginx, systemd, and the IT Helpdesk folders.
- [ ] Remote Desktop to `20.235.200.102:49192` as `dev_admin`.
- [ ] Member of GitHub `digitalaienil-commits`, plus access to `ChintanChauhan13/radiomirchi-cwms`.
- [ ] Sign-in to `digital.aienil@gmail.com` (used for app email) and to Vercel.
- [ ] A super admin account on Finance Reco Hub, an Admin on SoundVault and CWMS, and the Gaana shared password.

---

## 3. Ubuntu server, 10.158.204.57

| | |
|---|---|
| System | Ubuntu 26.04 LTS, 2 CPUs, 15 GB RAM, 98 GB disk (about 42 GB free) |
| Reachable | ENIL office network and VPN only (10.x addresses) |
| Login | `ssh mirchicwms@10.158.204.57`; `sudo` needs the account password |
| Shared services | Docker, nginx (front door for 8081, 8082, 8083), PostgreSQL 18 on `localhost:5432` (SoundVault, IT Helpdesk, Mirchi Airplay), Ollama (local AI models) |

### One place for everything: `~/apps`

Every app on this server has the same folder of shortcuts, so nothing has to be searched for:

```
~/apps/
  README.md                  the map (start here)
  status                     is every app up, when was each last backed up
  backup-all                 back up every app now (also runs nightly at 02:45)
  db <app>                   look inside an app's database, read-only
  backups/<app>/             all backups, one folder per app, plus backup.log
  finance-reco-hub/   code/  settings  data/  backups/
  gaana-analytics/    code/  settings  data/  uploads/  backups/
  times-soundvault/   code/  settings  data/  backups/
  it-helpdesk/        code/  settings  data/  backups/   (owned by user helpdesk: sudo)
```

Day-to-day:

```bash
~/apps/status                          # first thing to run when something seems wrong
docker compose -p <project> logs -f --tail 100     # projects: reco-hub, soundvault, gaana-analytics
docker compose -p <project> restart
```

Scheduled jobs (`crontab -l`):

```
@reboot   /home/mirchicwms/start-cwms.sh                 old CWMS copy on port 3001
30 2 * * * /home/mirchicwms/backup-cwms.sh ...           old CWMS database backup
45 2 * * * $HOME/apps/backup-all ...                     the three apps in this handover
```

systemd timers: `soundvault-maintenance.timer` (hourly) and `it-helpdesk-backup.timer` (02:30).

### Everything that runs on this server

| Port | App | Part of this handover |
|---|---|---|
| 8084 | Finance Reco Hub | Yes |
| 8081 | Times SoundVault (https) | Yes |
| 8082 | Gaana Analytics | Yes |
| 8088 | Mirchi Airplay Analytics | Listed in section 8 |
| 8083 | ENIL IT Helpdesk (`digitalaienil-commits/ENIL_dashboard`, user `helpdesk`) | No |
| 3001 | Old Radio Mirchi CWMS copy (CWMS now runs on Azure) | To retire (section 7) |
| 8080 | Old helpdesk (Docker project `mirchicwms`) | To retire (section 7) |
| 80 | nginx default page | No |

---

## 4. The apps on Ubuntu

### 4.1 Finance Reco Hub (port 8084)

The Finance team's reconciliation tool. Revenue reco has three stages plus a monthly close page with one
sign-off. Bank reco has a matching ladder, carry-forward and an open-items register. A maker prepares,
a checker approves, and everything is in an append-only audit log.

| | |
|---|---|
| Address | http://10.158.204.57:8084 (plain HTTP) |
| Code | GitHub `digitalaienil-commits/finance-reco-hub`; on the Mac `~/Projects/enil-finance-automation`; on the server `~/reco-hub/release/` (the deployed commit is in `release/RELEASE`) |
| Built with | Python (FastAPI, Polars) and React; PostgreSQL 17 |
| Runs as | Docker project `reco-hub`: `reco-hub-app-1` (app) and `reco-hub-db-1` (database) |
| Settings and secrets | `~/reco-hub/.env` (database password, session key) |
| Database | PostgreSQL 17 **inside Docker**, database `reco_hub`, stored in Docker volume `reco-hub_db-data`. Not reachable from outside the containers. Read-only look: `~/apps/db finance-reco-hub` |
| Uploaded files | `~/reco-hub/uploads/` |
| Backups | `~/apps/backups/finance-reco-hub/`: database dump, uploads archive and settings, nightly, 14 days |
| Full runbook | `docs/deploy.md` in the repository |

**Sign-in.** Everyone has their own username and password, and the audit log names who prepared and who
approved each reconciliation.

| Role | Can do |
|---|---|
| maker | Upload, run reconciliations, decide items, submit |
| checker | Approve or send back (never their own run) |
| admin | Both, plus rules and settings |
| superadmin | Admin, plus **Admin > Users**: add people, set roles and temporary passwords, disable leavers |

- Super admin: **Chintan Chauhan** (`chintan.chauhan@timesgroup.com`). Admin: **Adya Thakur** (`adya.thakur1@timesgroup.com`).
- Five wrong passwords lock a username for 15 minutes. A temporary password must be changed at next sign-in.
- If every super admin is locked out, run this on the server:
  `cd ~/reco-hub/release/deploy && docker compose -p reco-hub --env-file ~/reco-hub/.env -f compose.yaml exec app python -m app.users list`
  The other commands are `add`, `passwd`, `role`, `rename`, `disable` and `enable`. Passwords are typed at a hidden prompt.

**Release a new version.** Run this from the Mac, in the repository, after committing:

```bash
deploy/deploy.sh
```

It ships the committed code, rebuilds the image on the server and restarts. Database migrations run at
start-up. To roll back, see `docs/deploy.md`.

**Restore the database:**

```bash
cd ~/reco-hub/release/deploy
C="docker compose -p reco-hub --env-file $HOME/reco-hub/.env -f compose.yaml"
$C stop app
$C exec -T db pg_restore -U reco_hub -d reco_hub --clean --if-exists < ~/apps/backups/finance-reco-hub/reco-hub-YYYYMMDD-HHMMSS.dump
$C start app
```

**Open items:** five commits on the Mac are not pushed to GitHub yet (`git push`). HTTPS. Active
Directory sign-in instead of local passwords.

### 4.2 Times SoundVault (port 8081)

The Times Group's internal music workspace for the news TV channels. Music producers upload tracks,
coordinators review and publish them, and everyone searches, listens and downloads background music from
the published library. AI fills in metadata. A YouTube copyright workflow is built but switched off.

| | |
|---|---|
| Address | https://10.158.204.57:8081. The certificate is self-signed, so browsers warn the first time. |
| Code | GitHub `digitalaienil-commits/times-soundvault`; on the Mac `~/Projects/times-soundvault`; on the server `~/times-soundvault` (a Git checkout) |
| Built with | Next.js (Node 24, pnpm), PostgreSQL with `pg_trgm` and `vector` |
| Runs as | Docker project `soundvault`: `web` (site on 127.0.0.1:3002) and three workers (`processing`, `media`, `embedding`). nginx in front adds HTTPS and the office-network rule. |
| Settings and secrets | `~/times-soundvault/.env.production`: database URL, auth secret, Gmail app password, Microsoft Graph client secret, Gemini key, YouTube keys, storage encryption key |
| Database | Server PostgreSQL 18, database `soundvault`, user `soundvault_app`. Read-only look: `~/apps/db times-soundvault` |
| Audio files | **SharePoint/OneDrive** through a Microsoft Graph app registration; nothing permanent on the server. `~/soundvault-data` is temporary processing space only. |
| Email | Gmail SMTP as `digital.aienil@gmail.com` ("Times SoundVault") |
| Maintenance | systemd `soundvault-maintenance.timer`, hourly: reconciliation and clean-up |
| Backups | `~/apps/backups/times-soundvault/`: database and settings, nightly, 14 days. Audio is covered by Microsoft 365. |
| Docs | `README.md` and 40 guides in `docs/`; Docker operations in `docs/docker-deployment.md` |

**Sign-in.** People sign in with a 6-digit code emailed to their @timesgroup.com address. Only people an
Admin has added on the **Team** page can sign in. There is no sign-up.

| Role | Can do |
|---|---|
| Admin | Everything, including Team access |
| Music Producer | Own uploads, published library, demand sheet |
| Coordinator | Upload, review, decide, manage demand |
| User | Search, listen and download from the published library |

Team today: **Chintan Chauhan** (Admin, active), **Nidhi Kale** (Coordinator, active), **Indira
Rangarajan** (Admin, never signed in yet), and `maverik.records@timesgroup.com` (Admin, a development
account: remove it).

**Everyday commands** (on the server, in `~/times-soundvault`):

```bash
scripts/server-docker.sh status        # containers and health
scripts/server-docker.sh logs web      # or worker-processing, worker-media, worker-embedding
scripts/server-docker.sh deploy        # after git pull: build, migrate, restart
scripts/server-docker.sh run pnpm auth:list-team
scripts/server-docker.sh run pnpm auth:bootstrap-admin -- --email someone@timesgroup.com
scripts/server-docker.sh run pnpm auth:smtp-check -- --to you@timesgroup.com
```

**Switched off on purpose** (in `.env.production`): `COPYRIGHT_STAGE_ENABLED=false`,
`YOUTUBE_CONTENT_ID_DRY_RUN=true`, `GENERATION_DRY_RUN=true`.

**Open items:** remove the `maverik.records` dev account; a proper certificate instead of the
self-signed one; get the Gmail sender allowed by Times Group IT or use a Times Group mailbox. The
storage encryption key was seen in a support session on 3 Nov 2026, so changing it is optional extra
caution.

### 4.3 Gaana Analytics (port 8082)

A subscription-intelligence dashboard for Gaana. It reads the cohort workbook, or user-level
CSV/Excel extracts, and shows an executive KPI page, cohort retention heatmaps and curves, the trial
funnel, retention and retargeting with BCG-style matrices, and estimated LTV. Results export to Excel,
PDF and images. AI insights are local rules by default, with Gemini optional.

| | |
|---|---|
| Address | http://10.158.204.57:8082 (office network only; plain HTTP) |
| Code | **Only on the server**, in `/opt/gaana-analytics`. It is not in Git and there is no copy on the Mac. |
| Built with | Python FastAPI (`backend/`) and Next.js (`frontend/`) |
| Runs as | Docker project `gaana-analytics`: `api` (127.0.0.1:8100) and `web` (127.0.0.1:3100). nginx on 8082 adds the password and office-network rule. Files belong to the system user `gaana`. |
| Settings and secrets | `/opt/gaana-analytics/.env`: AI provider and Gemini key |
| Database | **None.** The latest upload is saved as `/var/lib/gaana-analytics/latest-analysis.json`, so everyone sees the same analysis. The bundled workbook is `/opt/gaana-analytics/uploads/Cohort Data.xlsx`. |
| Backups | `~/apps/backups/gaana-analytics/`: the saved analysis, uploads and settings, nightly, 14 days |
| Docs | `/opt/gaana-analytics/README.md` and `deploy/UBUNTU.md` |

**Sign-in.** One shared login, user name `gaana`, checked by nginx. The password file is
`/etc/nginx/gaana-analytics.htpasswd`. To change the password, or add a second login without `-c`:

```bash
sudo htpasswd /etc/nginx/gaana-analytics.htpasswd gaana && sudo systemctl reload nginx
```

Anyone with the password can upload, and an upload replaces what everyone sees. *Settings → Reset to
original workbook* undoes that.

**Update:** copy the new code into `/opt/gaana-analytics`, then run `bash deploy/docker/update.sh`
there. `deploy/docker/rollback.sh` goes back to the old systemd services.

**Open items:** put the code in GitHub (`digitalaienil-commits`); this is the most important one.
Remove the old, now-failed systemd units `gaana-analytics-api` and `gaana-analytics-web`
(`sudo systemctl disable gaana-analytics-api gaana-analytics-web`). Per-person logins and HTTPS.

---

## 5. Azure server: Radio Mirchi CWMS

The creative workflow management system for Radio Mirchi ads. Account managers raise briefs, which
are allocated to copywriters and producers by market, then approved and delivered. The team works on it
daily.

| | |
|---|---|
| Server | Azure Windows VM `wcienilnds001`, IP `20.235.200.102` |
| Access | Remote Desktop, port `49192`, user `dev_admin` (no SSH) |
| Address | http://20.235.200.102:3003 (no HTTPS yet) |
| Code | GitHub `ChintanChauhan13/radiomirchi-cwms`, branch `main`; on the VM `C:\Applications\CWMS` |
| Built with | Node 24 |
| Runs as | PM2 process `CWMS`. A scheduled task restarts it after a server restart. Logs: `C:\Users\dev_admin\.pm2\logs` |
| Settings and secrets | `C:\Applications\CWMS\.env` (the only place passwords and keys are kept) |
| Database | PostgreSQL 18 on the VM, `localhost:5432`, database `cwms` |
| Uploads | `C:\CWMS_STORAGE` |
| Backups and release logs | `C:\CWMS_BACKUPS` (a backup is taken before each release; **no nightly backup yet**) |
| Email | Gmail `digital.aienil@gmail.com`. In Times Group Outlook it lands in Junk. |
| AI | Gemini key added and working |
| Full guide | `docs/handoff/DEPLOY_WINDOWS.md` in the repository |

**Sign-in.** Emailed code only, no passwords. Roles are Admin, AM, Copywriter and Producer. If email is
down, an Admin creates a code on the VM: `npm run signin-code -- name@timesgroup.com`. The person then
clicks "I have a code from my admin".

**Release** (PowerShell on the VM). It backs up, pulls `main`, checks, migrates, restarts and confirms
health:

```powershell
cd C:\Applications\CWMS
powershell -ExecutionPolicy Bypass -File deploy\windows\release.ps1
```

**Everyday commands:**

| Task | Command |
|---|---|
| Status | `pm2 status` |
| Logs | `pm2 logs CWMS --lines 100 --nostream` |
| Health | `Invoke-RestMethod http://localhost:3003/health` |
| Restart after changing `.env` | `pm2 reload CWMS --update-env` |
| Roll back | `powershell -ExecutionPolicy Bypass -File deploy\windows\rollback.ps1 -To <commit printed by release.ps1>` |
| Manual backup | `pg_dump --format=custom --file C:\CWMS_BACKUPS\manual.dump --dbname "<DATABASE_URL from .env>"` |

Never run `npm run db:seed` on the server: it resets every roster password.

**Open items** (from the CWMS handover):

1. Re-register the start-up task from an administrator window.
2. Set Windows Update active hours so restarts happen at night.
3. Set up HTTPS.
4. Get the email sender allowed by Times Group IT, or use a Times Group mailbox.
5. Import the team sheet.
6. Set up nightly backups.
7. Activate Windows.
8. Remove the `maverik.records` dev account.
9. Move the repository from `ChintanChauhan13` to the `digitalaienil-commits` organisation.

---

## 6. Restore a backup, per app

| App | Database | Files |
|---|---|---|
| Finance Reco Hub | `pg_restore` into the `db` container (4.1) | `tar -xzf reco-hub-uploads-….tar.gz -C ~/reco-hub` |
| SoundVault | Stop the `soundvault` containers, then `pg_restore --clean --if-exists -d soundvault <file>` against the server PostgreSQL | Audio is in OneDrive |
| Gaana Analytics | none | `sudo tar -xzf gaana-analytics-files-….tar.gz -C /` |
| CWMS | `pm2 stop CWMS`, then `pg_restore --clean --if-exists --no-owner --dbname "<DATABASE_URL>" C:\CWMS_BACKUPS\cwms_<time>.dump`, then `pm2 start CWMS` | `robocopy C:\CWMS_BACKUPS\uploads_<time> C:\CWMS_STORAGE /E` |

Settings files are backed up next to each Ubuntu database dump (`…-settings-….tar.gz`). A restore on a
new machine needs them.

---

## 7. Open items, in order

| # | Item | App | Why it matters |
|---|---|---|---|
| 1 | Put Gaana Analytics code in GitHub | Gaana | Today the only copy is on the server |
| 2 | Nightly backups for CWMS | CWMS | Only pre-release backups exist |
| 3 | Copy backups off each server to another ENIL machine | All | A lost disk loses the app and its backups together |
| 4 | Push the Finance Reco Hub commits (`git push`) | Reco Hub | Five commits exist only on the Mac |
| 5 | Move the CWMS repository to `digitalaienil-commits` | CWMS | It sits on a personal GitHub account |
| 6 | Remove the `maverik.records` dev account | SoundVault, CWMS | An admin login nobody owns |
| 7 | HTTPS with a real certificate | Reco Hub, Gaana, CWMS (SoundVault is self-signed) | Passwords and data cross the network unencrypted |
| 8 | Times Group mailbox, or IT allow-listing, for app email | SoundVault, CWMS | Sign-in codes land in Junk |
| 9 | Retire the old CWMS copy (port 3001, `@reboot` and 02:30 cron lines) and the old helpdesk (port 8080), after confirming nobody uses them | Ubuntu | They use memory and confuse the picture |
| 10 | Remove leftover Gaana systemd units and the dead containers `enil-helpdesk`, `my-helpdesk`, `priceless_nightingale` | Ubuntu | Housekeeping |
| 11 | CWMS items 1, 2, 5 and 7 in section 5 | CWMS | Restart reliability, team data, licensing |
| 12 | `docker builder prune` on Ubuntu | Ubuntu | Frees about 15 GB of old build cache |

---

## 8. Other tools

| Tool | What it does | Where | Notes |
|---|---|---|---|
| Mirchi Airplay Analytics | Competitive airplay analytics for Mirchi's top 10 markets from AirCheck India data | Ubuntu, port 8088 (systemd `mirchi-airplay`, folder `/mirchi_analytics`, database `mirchi_airplay` on the server PostgreSQL) | Not in Git; sign-in by emailed code; no nightly backup yet |
| Multilingual transcription | Transcribes audio and video into text | Vercel | Expired |
| Mirchi Events website | Radio Mirchi events site with an admin portal | Vercel (account `digital.aienil`), GitHub `digitalaienil-commits/mirchi-events` | Code on the Mac in `~/Mirchi Website` |
| Gaana push notification tool | Push notification tool for Gaana | Lovable | |
| Radio Ad-checker | Checks radio ads | GitHub | |
| ENIL IT Helpdesk | IT tickets by email and web | Ubuntu, port 8083, GitHub `digitalaienil-commits/ENIL_dashboard` | Backs itself up nightly (`it-helpdesk-backup.timer`) |
