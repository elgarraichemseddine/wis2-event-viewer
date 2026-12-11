# WIS2 Monitoring Events

## Installation with Docker

You need a Linux server (for example Ubuntu 24.04, 2 vCPU, 4 GB RAM, 30 GB disk) with
[Docker and Docker Compose](https://docs.docker.com/engine/install/), outbound HTTPS to a
WIS2 Global Broker, and ports 80 and 443 open to your users.

### 1. Get the code

```bash
git clone https://github.com/elgarraichemseddine/wis2-event-viewer.git
cd wis2-event-viewer
```

### 2. Configure

```bash
cp .env.example .env
nano .env
```

Fill in these values (generate the secrets with `openssl rand -base64 48`):

| Variable | Example |
| --- | --- |
| `DJANGO_SECRET_KEY` | a random string of 50+ characters |
| `DJANGO_ALLOWED_HOSTS` | `wis2.your-gisc.org` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://wis2.your-gisc.org` |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `wis2_alerts` / `wis2_admin` / a random password |
| `WIS2_ADMIN_PASSWORD` | the first admin password (12+ characters) |
| `MQTT_BROKER_HOST` | the WIS2 Global Broker closest to you |
| `ORG_NAME` | `GISC Tokyo` |

Everything else can stay as it is.

### 3. Add your certificate

Put your certificate in `docker/certs/` as `fullchain.pem` and `privkey.pem`.
To try the system first, create a self-signed one:

```bash
./docker/make-selfsigned-cert.sh wis2.your-gisc.org
```

### 4. Start

```bash
docker compose up -d --build
docker compose ps
```

After about a minute, `db`, `web`, `ingestion`, `listener` and `nginx` are running.
Open `https://wis2.your-gisc.org`, sign in as `admin` with `WIS2_ADMIN_PASSWORD`,
and change that password.

### 5. Add your operators

In `/admin/`, create a user for each operator and choose the WIS2 centres
(subjects) they follow. Members of the `Admin` group see everything.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
