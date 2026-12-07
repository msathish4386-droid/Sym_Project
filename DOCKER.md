# Running with Docker

The container uses your **existing data as-is**. Nothing is copied, converted or migrated:

| On your computer | Holds | In the container |
|---|---|---|
| `db.sqlite3` | users, chats, tickets, audit log | `/app/db.sqlite3` |
| `chroma_data/` | search index | `/app/chroma_data` |
| `media/` | uploaded documents | `/app/media` |

They are shared with the container (bind mounts), so changes made in the app are saved to these files, and `docker compose down` or a rebuild never deletes them.

## Start

Needs Docker Desktop, plus `.env` with `GROQ_API_KEY` and `SECRET_KEY` (see `.env.example`).

```bash
docker compose up -d --build     # first build takes a few minutes (Python packages + 80 MB model)
```

Open http://localhost:8000 and sign in with your existing accounts.

```bash
docker compose logs -f web       # watch logs
docker compose down              # stop (data stays on disk)
```

## Important

- **Make sure all three exist before the first start.** If `db.sqlite3` is missing, Docker creates an empty *folder* with that name and the app fails to start. On a fresh machine, create the database first: `python manage.py migrate`.
- **Don't run `python manage.py runserver` at the same time.** Both would write to the same SQLite file and search index.
- **Back up before upgrading:** copy `db.sqlite3` and `chroma_data/` somewhere safe.
- **No migrations run automatically.** If a future code change adds one, apply it deliberately (after a backup):
  `docker compose run --rm web python manage.py migrate`
- **The container runs `DEBUG=false`**, with `USE_HTTPS=false` because localhost has no HTTPS. If you deploy behind an HTTPS proxy, set `USE_HTTPS: "true"` and add your domain to `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` in `docker-compose.yml`.
- **On a Linux server**, the container runs as user id 1000. Give that user write access: `sudo chown -R 1000:1000 db.sqlite3 chroma_data media`.
