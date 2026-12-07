#!/bin/sh
# Starts as root only to make the data locations writable for the unprivileged "app"
# user (hosted disks such as Render's are mounted owned by root), then drops privileges.
# It changes file OWNERSHIP only - never file contents - and never runs migrations.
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
    exec setpriv --reuid=1000 --regid=1000 --init-groups "$@"
fi

exec "$@"
