#!/bin/sh
# Creates a self-signed certificate in docker/certs/ so the stack can start.
# Replace it with your organisation's real certificate for production
# (same file names: fullchain.pem and privkey.pem).
set -e
cd "$(dirname "$0")"
mkdir -p certs
NAME="${1:-localhost}"
openssl req -x509 -nodes -newkey rsa:2048 -days 825 \
    -keyout certs/privkey.pem -out certs/fullchain.pem \
    -subj "/CN=${NAME}" -addext "subjectAltName=DNS:${NAME}"
echo "Self-signed certificate for ${NAME} written to docker/certs/"
