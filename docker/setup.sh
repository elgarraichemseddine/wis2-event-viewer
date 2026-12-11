#!/bin/sh
# First-time configuration for a GISC: creates .env with generated secrets.
#
#   ./docker/setup.sh                       # uses this server's IP address
#   ./docker/setup.sh wis2.your-gisc.org    # or the name your users will type
#
# Safe to run again: values already set in .env are never changed.
set -e
cd "$(dirname "$0")/.."

HOST="${1:-$(hostname -I 2>/dev/null | awk '{print $1}')}"
if [ -z "$HOST" ]; then
    echo "Could not detect this server's address. Run: ./docker/setup.sh <ip-or-host-name>" >&2
    exit 1
fi

[ -f .env ] || cp .env.example .env

# set_if_empty VAR VALUE: fill VAR in .env only when it is empty.
set_if_empty() {
    if grep -q "^$1=$" .env; then
        sed -i "s|^$1=$|$1=$2|" .env
        echo "  $1 set"
    fi
}

echo "Configuring .env for https://$HOST"
set_if_empty DJANGO_SECRET_KEY "$(openssl rand -hex 32)"
set_if_empty DB_PASSWORD "$(openssl rand -hex 16)"
set_if_empty DJANGO_ALLOWED_HOSTS "$HOST"

if grep -q "^WIS2_ADMIN_PASSWORD=$" .env; then
    ADMIN_PASSWORD="$(openssl rand -hex 8)"
    sed -i "s|^WIS2_ADMIN_PASSWORD=$|WIS2_ADMIN_PASSWORD=$ADMIN_PASSWORD|" .env
fi

if [ ! -f docker/certs/fullchain.pem ]; then
    ./docker/make-selfsigned-cert.sh "$HOST" >/dev/null 2>&1
    echo "  self-signed certificate created in docker/certs/ (replace it with your own for production)"
fi

echo
echo "Done. Start the system with:  docker compose up -d --build"
echo "Then open https://$HOST and sign in as: admin"
if [ -n "$ADMIN_PASSWORD" ]; then
    echo "First admin password: $ADMIN_PASSWORD   (change it after the first login)"
fi
