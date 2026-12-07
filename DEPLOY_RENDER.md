# Deploying to Render (with your existing data)

Result: a permanent `https://suchitra-ai.onrender.com` link (or similar). Cost: Render **Starter** plan plus a 1 GB disk, about US$7/month. Your database, search index and uploads live on the disk at `/data` and survive restarts and redeploys.

## 1. Push the code to GitHub

Render deploys from your repository. Commit and push your latest code. `.env`, `db.sqlite3`, `chroma_data/` and `media/` are git-ignored, so **your keys and data are not pushed**.

## 2. Create the service

1. Sign up at https://render.com and connect your GitHub account.
2. **New → Blueprint**, then pick this repository. Render reads `render.yaml`.
3. When asked for **GROQ_API_KEY**, paste a **new** Groq key. Rotate the old one first: it was shared in a chat.
4. Click **Apply**. The first build takes about 5–10 minutes.

The site starts with an **empty** database, so it can't be used yet. Next, put your real data in place.

## 3. Upload your existing data (one time)

**On your computer**, stop `runserver` (or `docker compose down`) so the files are in a consistent state, then in the project folder:

```bash
tar -czf suchitra-data.tar.gz db.sqlite3 chroma_data media
```

**Add your SSH key to Render:** Account Settings → SSH Public Keys. Then copy the archive to the disk. The exact SSH address is on your service's **Connect → SSH** tab, and Render's docs cover file transfer under "SSH":

```bash
scp suchitra-data.tar.gz srv-XXXXXXXX@ssh.singapore.render.com:/data/
```

**Unpack it on the server.** Open an SSH session (`ssh srv-XXXXXXXX@ssh.singapore.render.com`) or the **Shell** tab:

```bash
cd /data && tar -xzf suchitra-data.tar.gz && rm suchitra-data.tar.gz && ls -la /data
```

Then **Manual Deploy → Restart service**, so the app reopens the uploaded database. Sign in with your existing accounts.

Delete `suchitra-data.tar.gz` from your computer afterwards. It contains password hashes and personal data.

## 4. Check

- `https://<your-service>.onrender.com/health/` should return `{"status": "ok", ...}`.
- Sign in, ask a question, and confirm it answers with citations.

## Notes

- **No migrations run automatically.** If a future code change adds one, run it from the Shell tab after a backup: `python manage.py migrate`.
- **Backups:** Render snapshots disks daily. You can also download a copy over SSH: `scp srv-XXXXXXXX@ssh.singapore.render.com:/data/db.sqlite3 .`
- **Memory:** Starter has 512 MB. The local embedding model plus the app uses roughly 300–400 MB. If the logs show the service being killed for memory, move to the Standard plan.
- **One instance only.** Don't scale to more than one instance: SQLite and the local search index are single-writer.
