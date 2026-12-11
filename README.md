# WIS2 Monitoring Events

Real-time dashboard for WIS2 Monitoring Events, built by GISC Casablanca for GISCs.
It subscribes to a WIS2 Global Broker, stores every monitoring event (errors, ETS and
KPI test results) in PostgreSQL, and shows them live to your operators. Operators can
filter events, follow an incident's history, add notes, mute an incident, e-mail the
responsible centre or open a Jira ticket. Each operator only sees the WIS2 centres
assigned to them; admins see everything.

```mermaid
flowchart LR
    GB["WIS2 Global Broker<br/>(MQTT, topic monitor/a/wis2/#)"] --> ING["ingestion<br/>parses and stores events"]
    ING --> DB[("PostgreSQL<br/>events, subjects")]
    ING -- "NOTIFY new events" --> LIS["listener<br/>picks up new events"]
    DB --> LIS
    LIS -- "live push" --> WEB["web (Django)<br/>dashboard, event pages"]
    DB --> WEB
    WEB --> NG["nginx (HTTPS)"]
    NG --> OP(["Operators' browsers"])
    WEB -. optional .-> EXT["E-mail · Jira · local AI assistant"]
```

ingestion, listener, web, PostgreSQL and nginx each run in their own Docker container.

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
