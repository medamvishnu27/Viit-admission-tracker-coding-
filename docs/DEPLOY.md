# Deploying VIIT Admissions

The website is one container (FastAPI + the web app). The database is Supabase, which is already online,
so you only deploy the app. You need: a server or hosting service, a domain name (for example
`admissions.viit.ac.in`), and HTTPS.

**Before real student data goes live:** VIIT must approve sending certificates to the Gemini AI service and
storing data in your Supabase region (`docs/spec.md`: "Student data stays on VIIT-approved systems").
Until then, use sample data only.

---

## Option A (recommended): a small Linux server with Docker

Works with any cloud VM (AWS Lightsail, DigitalOcean, Azure, Google Cloud, a college server...).
Pick a region in India (Mumbai / Hyderabad) if you can. 1 vCPU and 2 GB RAM is enough for the pilot.

### 1. Server and domain
1. Create an **Ubuntu 24.04** server. Note its public IP.
2. At your domain's DNS provider (or the college IT team) add an **A record**: `admissions.<your-domain>` → server IP.
3. Allow only SSH and web traffic:
   ```bash
   sudo ufw allow OpenSSH && sudo ufw allow 80 && sudo ufw allow 443 && sudo ufw enable
   ```

### 2. Install Docker
```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER    # then log out and back in
```

### 3. Put the code on the server
Either `git clone <your repo>` (make sure `.env` and `uploads/` are NOT in the repo), or copy the folder:
```bash
# from your PC (PowerShell / Git Bash), without .env, .venv, uploads:
scp -r app data scripts requirements.txt Dockerfile .dockerignore deploy user@SERVER_IP:~/viit-admissions/
```

### 4. Create `.env` on the server
```bash
cd ~/viit-admissions
nano .env        # start from .env.example
```
Production values to check:

| Setting | Value |
|---|---|
| `DOMAIN` | `admissions.<your-domain>` (used for HTTPS) |
| `DATABASE_URL` | Supabase **session pooler** URL, with `?sslmode=require` |
| `GOOGLE_API_KEY` | your Gemini key |
| `JWT_SECRET` | a NEW long random value: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | first admin (password 10+ characters) |
| `CORS_ORIGINS` | `https://admissions.<your-domain>` |
| `EMAIL_MODE` | `smtp` with the official admissions mailbox (`SMTP_*`), see README |
| `WHATSAPP_MODE` | `off` until the Meta template is approved, then `cloud` |
| `LANGSMITH_TRACING` | `false` (otherwise student questions are sent to LangSmith) |

Protect it: `chmod 600 .env`. Never commit it.

### 5. Database (Supabase)
In the Supabase SQL Editor make sure every migration in `app/db/migrations/` has been run (002, 003, 004).
For a brand-new Supabase project, run `app/db/schema.sql` instead ("Run and enable RLS").
The app's log prints `DATABASE IS OUT OF DATE` at start-up if one is missing.

### 6. Start it
```bash
docker compose --env-file .env -f deploy/docker-compose.prod.yml up -d --build
docker compose --env-file .env -f deploy/docker-compose.prod.yml logs -f api     # Ctrl+C to stop watching
```
Caddy gets the HTTPS certificate automatically within a minute (the DNS record must already point to the server).
Open `https://admissions.<your-domain>/health` → `{"status":"ok"}`, then `https://admissions.<your-domain>/`.

### 7. First admin and the FAQ
```bash
docker compose --env-file .env -f deploy/docker-compose.prod.yml exec api python -m scripts.create_staff
```
Log in on the **Admin** tab → **Knowledge base** → upload VIIT's real FAQ / fee documents → **Staff accounts** → add counsellors and their courses.
Replace the sample text in `app/static/app/home.js` (`HOME`) and `data/checklist.json` with VIIT's official content, then rebuild (step 9).

### 8. Daily jobs and backups
```bash
crontab -e
```
```cron
# 8:00 every day: draft reminders (they still wait for staff approval)
0 8 * * * cd ~/viit-admissions && docker compose --env-file .env -f deploy/docker-compose.prod.yml exec -T api python -m scripts.draft_reminders >> ~/reminders.log 2>&1
# 2:00 every night: back up uploaded documents (keep 14 days)
0 2 * * * docker run --rm -v viit-admissions_uploads:/u -v ~/backups:/b alpine tar czf /b/uploads-$(date +\%F).tgz -C /u . && find ~/backups -name 'uploads-*.tgz' -mtime +14 -delete
```
(Check the volume name with `docker volume ls`; it is `<folder>_uploads`.)
Database backups: Supabase Pro has daily backups; on the free plan run `pg_dump "$DATABASE_URL" > backup.sql` regularly.
Copy backups off the server (encrypted) — they contain student data.

### 9. Updating to a new version
```bash
cd ~/viit-admissions && git pull        # or copy the new files again
# run any new migration in Supabase first
docker compose --env-file .env -f deploy/docker-compose.prod.yml up -d --build
```

---

## Option B: Render (uses `render.yaml` in this repo)

1. **Push the code to a private GitHub repo.** Check that `.env` and `uploads/` are not in it (`git status` must not list them).
2. Render dashboard -> **New** -> **Blueprint** -> pick the repo. Render reads `render.yaml` and creates:
   - **viit-admissions**: the website (Docker, Oregon region, Starter plan, health check `/health`). Certificate files are kept in a private Supabase Storage bucket, so no Render disk is needed.
   - **viit-reminders**: a cron job that drafts reminders every day at 08:00 IST (drafts only; staff approve).
3. Render asks for the values marked `sync: false`. Copy them from your `.env`: `DATABASE_URL`, `GOOGLE_API_KEY`,
   `GEMINI_CHAT_MODEL`, `GEMINI_FALLBACK_MODELS`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `CORS_ORIGINS`
   (`https://viit-admissions.onrender.com` for now), and SMTP / WhatsApp values if you have them (else leave empty).
   `JWT_SECRET` is generated by Render automatically. Give the cron job the same `DATABASE_URL`.
4. Click **Apply**. The first build takes a few minutes. Open `https://viit-admissions.onrender.com/health` -> `{"status":"ok"}`.
5. Supabase: make sure migrations 002-004 are run (the Render log shows `DATABASE IS OUT OF DATE` otherwise).
6. **First admin**: web service -> **Shell** -> `python -m scripts.create_staff`. Log in on the Admin tab, upload the FAQ, add counsellors.
7. **Check rate limiting sees real visitors**: logged in as admin, open `https://<your-site>/admin/request-info`
   (with the token: easiest from `/docs` -> Authorize -> `GET /admin/request-info`) from two different networks
   (office Wi-Fi and phone data). `rate_limit_key` must be your own public IP and differ between the two.
   If it is empty or always the same, tell us before go-live.
8. **Own domain** (optional): web service -> Settings -> **Custom Domains** -> add `admissions.<your-domain>`,
   create the DNS record Render shows; HTTPS is automatic. Add the new address to `CORS_ORIGINS`.
9. **Updates**: push to the repo's main branch; Render rebuilds and redeploys (`autoDeploy`). Run new migrations in Supabase first.

Render notes:
- **Region: use Oregon (or Frankfurt), not Singapore.** From Render's Singapore servers Gemini answers
  `400 FAILED_PRECONDITION: User location is not supported for the API use`, so every chat question is handed off
  (reason `assistant_error`). A service's region cannot be changed later: create a new service in another region.
- Use `STORAGE_BACKEND=supabase` (set by `render.yaml`) so certificates survive deploys. Run `python -m scripts.setup_storage` once to create the private bucket.
- The free plan sleeps after 15 minutes idle (the first visitor then waits about a minute); Starter stays on.
- Keep **one instance**: rate limits are kept in memory.
- Backups: Render snapshots disks daily; also keep Supabase backups (Pro plan, or a regular `pg_dump`).
- Do not set `FORWARDED_ALLOW_IPS` on Render: Render keeps whatever `X-Forwarded-For` a visitor sends, so it can be faked.
  `CLIENT_IP_HEADER=True-Client-IP` (set by `render.yaml`) is used instead.

---

## Go-live checklist
- [ ] HTTPS works and `http://` redirects to `https://`
- [ ] New `JWT_SECRET`; strong admin password; test accounts deleted
- [ ] Sample data cleared (`docs/TESTING.md` section 11) and the real FAQ uploaded
- [ ] Email sends from the official address (SPF/DKIM set up by the domain admin)
- [ ] Uploads are backed up and a restore was tried once
- [ ] VIIT approval for AI processing of student documents is on record
- [ ] `docs/TESTING.md` sign-off table completed on the live site
