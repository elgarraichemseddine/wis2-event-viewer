# WIS2 Monitoring Events

## Installation with Docker

You need a Linux server (for example Ubuntu 24.04, 2 vCPU, 4 GB RAM, 30 GB disk) with
outbound HTTPS to a WIS2 Global Broker, and ports 80 and 443 open to your users.

### 0. Install Docker

```bash
curl -fsSL https://get.docker.com | sh
docker compose version
```

Do not use the snap or Ubuntu `docker.io` packages: they do not provide `docker compose`.

### 1. Get the code

```bash
git clone https://github.com/elgarraichemseddine/wis2-event-viewer.git
cd wis2-event-viewer
```

### 2. Configure

```bash
./docker/setup.sh
```

The script creates `.env` with random secrets, this server's IP address and a
self-signed certificate. It prints the first admin password. To use a host name
instead of the IP, run `./docker/setup.sh wis2.your-gisc.org`.

Defaults: WIS2 Global Broker `globalbroker.meteo.fr`, database `wis2_alerts`.
To change them, or to show your GISC name (`ORG_NAME`), edit `.env`.

### 3. Certificate (production)

For production, replace `docker/certs/fullchain.pem` and `docker/certs/privkey.pem`
with your organisation's certificate.

### 4. Start

```bash
docker compose up -d --build
docker compose ps
```

After about a minute, `db`, `web`, `ingestion`, `listener` and `nginx` are running.
Open the address printed by the setup script, sign in as `admin` with the password
it printed, and change that password. Until you change it, you can read it again with:

```bash
grep WIS2_ADMIN_PASSWORD .env
```

### 5. Add your operators

In `/admin/`, create a user for each operator and choose the WIS2 centres
(subjects) they follow. Members of the `Admin` group see everything.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
