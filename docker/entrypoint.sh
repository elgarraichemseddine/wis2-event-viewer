#!/bin/sh
# Entry point for the wis2-monitor image.
#   web        migrate + bootstrap + collectstatic, then Daphne on :8000
#   ingestion  MQTT -> PostgreSQL daemon (also runs the nightly purge)
#   listener   PostgreSQL NOTIFY -> WebSocket broadcaster
#   manage ... any Django management command
set -e

wait_for_db() {
    echo "Waiting for PostgreSQL at ${DB_HOST:-localhost}:${DB_PORT:-5432}..."
    until python - <<'PY'
import os, sys, psycopg2
try:
    psycopg2.connect(dbname=os.environ.get('DB_NAME') or 'wis2_alerts', user=os.environ.get('DB_USER') or 'wis2_admin',
                     password=os.environ['DB_PASSWORD'], host=os.environ.get('DB_HOST', 'localhost'),
                     port=os.environ.get('DB_PORT', '5432'), connect_timeout=3).close()
except Exception:
    sys.exit(1)
PY
    do sleep 2; done
}

wait_for_migrations() {
    echo "Waiting for database migrations (applied by the web service)..."
    until python manage.py migrate --check >/dev/null 2>&1; do sleep 3; done
}

cmd="${1:-web}"
[ $# -gt 0 ] && shift

case "$cmd" in
    web)
        wait_for_db
        python manage.py check --deploy --fail-level ERROR
        python manage.py migrate --noinput
        python manage.py bootstrap_wis2
        python manage.py collectstatic --noinput -v 0
        exec daphne -b 0.0.0.0 -p 8000 --proxy-headers wis2_monitor.asgi:application
        ;;
    ingestion)
        wait_for_db; wait_for_migrations
        exec python wis2_ingestion.py
        ;;
    listener)
        wait_for_db; wait_for_migrations
        exec python wis2_listener.py
        ;;
    manage)
        exec python manage.py "$@"
        ;;
    *)
        exec "$cmd" "$@"
        ;;
esac
