#!/bin/sh
# Container start-up.
#  1. As root: make the data locations writable for the unprivileged "app" user (hosted
#     disks are mounted owned by root), then re-run this script as "app".
#     This changes file OWNERSHIP only, never contents.
#  2. As "app": optional start-up steps, then the server.
#       RUN_MIGRATIONS=true             apply pending migrations (for hosts with no shell, e.g. Render free)
#       RESTORE_BUNDLED_DOCUMENTS=true  put the bundled policy PDF back after the disk was wiped
#     Both are off by default, so the database is never changed unless you ask for it.
set -e

if [ "$(id -u)" = "0" ]; then
    db_path="${DATABASE_URL#sqlite:///}"
    for target in "$DATA_DIR" "$CHROMA_DIR" "$MEDIA_ROOT"; do
        [ -n "$target" ] || continue
        mkdir -p "$target"
        [ "$(stat -c %u "$target")" = "1000" ] || chown -R 1000:1000 "$target" 2>/dev/null || true
    done
    if [ "$db_path" != "$DATABASE_URL" ] && [ -f "$db_path" ]; then
        [ "$(stat -c %u "$db_path")" = "1000" ] || chown 1000:1000 "$db_path" 2>/dev/null || true
    fi
    exec setpriv --reuid=1000 --regid=1000 --init-groups "$0" "$@"
fi

if [ "$RUN_MIGRATIONS" = "true" ]; then
    echo "Applying database migrations..."
    python manage.py migrate --noinput
fi
if [ "$RESTORE_BUNDLED_DOCUMENTS" = "true" ]; then
    python manage.py restore_documents
fi

exec "$@"
