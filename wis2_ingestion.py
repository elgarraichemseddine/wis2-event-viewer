import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
import json
import os
import django
from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'wis2_monitor.settings')
django.setup()
import ssl
import signal
import threading
import queue
import time
import sys
import psycopg2
from psycopg2.extras import execute_values, Json
import logging
import hashlib
import uuid
import re

from telemetry.purge_scheduler import purge_scheduler_worker


# =====================================================================
# CONFIGURATION DU LOGGING COULEUR (TERMINAL)
# =====================================================================
class ColoredFormatter(logging.Formatter):
    grey = "\x1b[38;20m"
    blue = "\x1b[34;20m"
    green = "\x1b[32;20m"
    yellow = "\x1b[33;20m"
    red = "\x1b[31;20m"
    bold_red = "\x1b[31;1m"
    reset = "\x1b[0m"
    format_str = "[%(asctime)s] [%(levelname)-8s] [%(threadName)-10s] %(message)s"

    FORMATS = {
        logging.DEBUG: grey + format_str + reset,
        logging.INFO: green + format_str + reset,
        logging.WARNING: yellow + format_str + reset,
        logging.ERROR: red + format_str + reset,
        logging.CRITICAL: bold_red + format_str + reset
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt, datefmt='%Y-%m-%d %H:%M:%S')
        return formatter.format(record)


logger = logging.getLogger("WIS2_Ingestion")
logger.setLevel(logging.INFO)
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(ColoredFormatter())
logger.addHandler(console_handler)

# =====================================================================
# CONFIGURATION SYSTEME
# =====================================================================
# Any WIS2 Global Broker can be used (pick the one closest to your GISC).
# Transport is "websockets" (port 443, path /mqtt) or "tcp" (MQTT over TLS, port 8883).
BROKER_HOST = os.environ.get('MQTT_BROKER_HOST') or 'globalbroker.meteo.fr'
TRANSPORT_TYPE = (os.environ.get('MQTT_TRANSPORT') or 'websockets').strip().lower()
BROKER_PORT = int(os.environ.get('MQTT_BROKER_PORT') or (443 if TRANSPORT_TYPE == 'websockets' else 8883))
WEBSOCKET_PATH = os.environ.get('MQTT_WEBSOCKET_PATH') or '/mqtt'
USERNAME = os.environ.get('MQTT_USERNAME') or 'everyone'
PASSWORD = os.environ.get('MQTT_PASSWORD') or 'everyone'
TOPIC = os.environ.get('MQTT_TOPIC') or 'monitor/a/wis2/#'
# QoS 1 = the broker re-sends messages that were not acknowledged.
MQTT_QOS = int(os.environ.get('MQTT_QOS') or '1')
# A fixed client id enables a persistent session: messages published while the
# service is briefly down (restart, network cut) are delivered on reconnection.
# Leave empty for a random id and a clean session (previous behaviour).
# Never run two instances with the same id: the broker would disconnect one.
MQTT_CLIENT_ID = (os.environ.get('MQTT_CLIENT_ID') or '').strip()

DB_CONFIG = {
    "dbname": os.environ.get('DB_NAME') or 'wis2_alerts',
    "user": os.environ.get('DB_USER') or 'wis2_admin',
    "password": os.environ['DB_PASSWORD'],
    "host": os.environ.get('DB_HOST', 'localhost'),
    "port": os.environ.get('DB_PORT', '5432'),
}

BATCH_SIZE = 250
FLUSH_INTERVAL_SEC = 5
DB_RECONNECT_DELAY_SEC = 5
DB_MAX_RECONNECT_ATTEMPTS = 300

QUEUE_MAXSIZE = int(os.environ.get('INGESTION_QUEUE_SIZE') or '50000')
QUEUE_PUT_TIMEOUT_SEC = 10
telemetry_queue = queue.Queue(maxsize=QUEUE_MAXSIZE)
DROPPED_COUNT = 0
SYSTEM_RUNNING = True
DB_CONNECTED = True


# =====================================================================
# MOTEUR D'EXTRACTION & HACHAGE
# =====================================================================


def _compute_display_title(title, description):
    t = title or ''
    d = description or ''
    tl = t.lower()
    # Maintenance Categorization
    if 'Template:' in t:
        return 'Maintenance'
    if 'un-wmo-global-test' in t:
        return 'Maintenance'
    if 'CMA Global Monitor' in t:
        return 'Maintenance'
    if 'CMA Global Services' in t:
        return 'Maintenance'
    if 'CMA Global Broker' in t:
        return 'Maintenance'
    if 'GISC Beijing' in t:
        return 'Maintenance'
    if 'DWD Service' in t:
        return 'Maintenance'
    if 'maintenance' in tl:
        return 'Maintenance'
    # Endpoint Errors
    if 'context deadline exceeded' in d:
        return 'Timeout: context deadline exceeded'
    if 'unexpected EOF' in d:
        return 'Network Termination: unexpected EOF'
    if re.search(r'\bEOF\b', d):
        return 'Network Termination: unexpected EOF'
    if 'GOAWAY' in d:
        return 'Network Termination: server sent GOAWAY'
    if 'client connection lost' in d:
        return 'Network Termination: client connection lost'
    if 'connection refused' in d:
        return 'Connection Refused'
    if 'network is unreachable' in d:
        return 'Network Error: network is unreachable'
    if 'no route to host' in d:
        return 'Network Error: no route to host'
    http_match = re.search(r'HTTP status (\d{3})', d)
    if http_match:
        code = http_match.group(1)
        reason = {
            '400': 'Bad Request', '401': 'Unauthorized', '403': 'Forbidden',
            '404': 'Not Found', '500': 'Internal Server Error',
            '502': 'Bad Gateway', '503': 'Service Unavailable',
            '504': 'Gateway Timeout',
        }.get(code, '')
        return f'HTTP Error: {code}{" " + reason if reason else ""}'
    if 'expected a valid start token' in d:
        return 'Invalid Response'
    if 'connection reset by peer' in d:
        return 'Network Termination: connection reset by peer'
    if 'i/o timeout' in d:
        return 'Timeout: i/o timeout'
    if t.startswith('Target ') and ' is down' in t:
        return 'Target is down'
    marker = ',collection time '
    if d:
        detail = d.split(marker, 1)[0] if marker in d else d
        if not detail.strip(' ,'):
            return 'Unknown Error: no details'
    return t


def parse_wmem_record(payload_json):
    """Extrait les champs et génère le hachage cryptographique de l'incident."""
    try:
        event_id = payload_json.get("id")
        if not event_id: return None

        specversion = payload_json.get("specversion", "1.0")
        event_type = payload_json.get("type", "UNKNOWN_TYPE")
        source = payload_json.get("source")
        subject = payload_json.get("subject", "UNKNOWN_SUBJECT")
        event_time = payload_json.get("time")
        datacontenttype = payload_json.get("datacontenttype", "application/json")
        dataschema = payload_json.get("dataschema")

        data = payload_json.get("data", {})
        conforms_to = data.get("conformsTo", [])
        severity = data.get("severity", "UNKNOWN")
        subtype = data.get("subtype")

        content = data.get("content", {})
        channel = data.get("channel") or content.get("channel")
        title = content.get("title")
        description = content.get("description")
        wnm = content.get("wnm")
        errors = content.get("errors")
        tests = content.get("tests")
        summary = content.get("summary")
        links = data.get("links") or content.get("links") or payload_json.get("links")

        display_title = _compute_display_title(title, description)

        # ---------------------------------------------------------
        # GENERATION DU INCIDENT HASH (Règle Métier)
        # ---------------------------------------------------------
        safe_title = title if title else "UNTITLED"
        safe_subject = subject if subject else "UNKNOWN_SUBJECT"
        hash_base = f"{safe_title}:{safe_subject}"

        incident_hash = hashlib.sha256(hash_base.encode('utf-8')).hexdigest()
        # ---------------------------------------------------------

        return (
            event_id, specversion, event_type, source, subject, event_time,
            datacontenttype, dataschema,
            Json(conforms_to) if conforms_to else None,
            severity, subtype, channel, title, description,
            display_title,
            incident_hash,
            Json(wnm) if wnm else None,
            Json(errors) if errors else None,
            Json(tests) if tests else None,
            Json(summary) if summary else None,
            Json(links) if links else None,
            Json(payload_json) if payload_json else None
        )
    except Exception as e:
        logger.warning(f"Parse Warning: Structure invalide - {e}")
        return None


# =====================================================================
# THREAD DE BASE DE DONNÉES (BACKGROUND)
# =====================================================================
def _connect_db():
    """Establish a PostgreSQL connection with retry logic."""
    global SYSTEM_RUNNING
    for attempt in range(1, DB_MAX_RECONNECT_ATTEMPTS + 1):
        if not SYSTEM_RUNNING:
            return None, None
        try:
            logger.info(f"Connexion à PostgreSQL '{DB_CONFIG['dbname']}' (tentative {attempt}/{DB_MAX_RECONNECT_ATTEMPTS})...")
            conn = psycopg2.connect(**DB_CONFIG)
            cursor = conn.cursor()
            logger.info("Connexion PostgreSQL établie avec succès.")
            return conn, cursor
        except Exception as e:
            logger.error(f"Echec de connexion DB: {e}")
            if attempt < DB_MAX_RECONNECT_ATTEMPTS:
                time.sleep(DB_RECONNECT_DELAY_SEC)
    logger.critical("Nombre maximal de tentatives de reconnexion atteint. Arrêt du pipeline.")
    global DB_CONNECTED
    DB_CONNECTED = False
    SYSTEM_RUNNING = False
    return None, None


INSERT_QUERY = """
    INSERT INTO events (id, specversion, event_type, source, subject, event_time,
                        datacontenttype, dataschema, conforms_to, severity, subtype,
                        channel, title, description, display_title,
                        incident_hash, wnm, errors, tests, summary,
                        links, raw_json)
    VALUES %s
    ON CONFLICT (id) DO NOTHING
    RETURNING id
"""
NOTIFY_LIMIT = 7900  # PostgreSQL NOTIFY payloads must stay under 8000 bytes
REJECTED_FILE = os.environ.get('INGESTION_REJECTED_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'var', 'rejected_events.jsonl')


def _notify(cursor, uuids):
    """Send the inserted UUIDs to the listener, split into NOTIFY-sized chunks."""
    chunk, chunk_size = [], 2  # start at 2 for []
    for uid in uuids:
        entry_len = len(uid) + 2 + (1 if chunk else 0)
        if chunk and chunk_size + entry_len > NOTIFY_LIMIT:
            cursor.execute("SELECT pg_notify('wis2_events_updates', %s)", (json.dumps(chunk),))
            chunk, chunk_size = [], 2
        chunk.append(uid)
        chunk_size += entry_len
    if chunk:
        cursor.execute("SELECT pg_notify('wis2_events_updates', %s)", (json.dumps(chunk),))


def _insert_batch(cursor, batch):
    """Insert one batch in the current transaction and NOTIFY the new rows.

    Subjects are created first, so a new WIS2 centre never causes a
    foreign-key violation. Returns the number of rows actually inserted.
    """
    subjects = sorted({r[4] for r in batch if r[4]})
    if subjects:
        execute_values(cursor, "INSERT INTO subjects (name) VALUES %s ON CONFLICT (name) DO NOTHING",
                       [(s,) for s in subjects])
    inserted = execute_values(cursor, INSERT_QUERY, batch, fetch=True)
    uuids = [str(row[0]) for row in inserted]
    _notify(cursor, uuids)
    return len(uuids)


def _reject(record, error):
    """Keep a record that PostgreSQL refused, instead of losing it silently."""
    try:
        os.makedirs(os.path.dirname(REJECTED_FILE), exist_ok=True)
        raw = record[-1]
        payload = getattr(raw, 'adapted', raw)
        with open(REJECTED_FILE, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': str(record[0]), 'error': str(error).strip(),
                                 'payload': payload}, default=str) + '\n')
    except Exception as e:  # never let the dead-letter file break ingestion
        logger.error(f"Impossible d'écrire l'événement rejeté {record[0]}: {e}")


def _insert_one_by_one(conn, cursor, batch):
    """Fallback after a batch failed: isolate the bad record(s), keep the rest."""
    inserted = 0
    for record in batch:
        try:
            inserted += _insert_batch(cursor, [record])
            conn.commit()
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            raise
        except Exception as e:
            conn.rollback()
            logger.error(f"Evénement {record[0]} rejeté par PostgreSQL: {e}")
            _reject(record, e)
    return inserted


def db_writer_worker():
    threading.current_thread().name = "DB-Writer"
    global SYSTEM_RUNNING

    conn, cursor = _connect_db()
    if conn is None:
        return

    batch = []

    while SYSTEM_RUNNING or not telemetry_queue.empty() or batch:
        try:
            record = telemetry_queue.get(timeout=FLUSH_INTERVAL_SEC)
            batch.append(record)
        except queue.Empty:
            if not SYSTEM_RUNNING and not batch:
                break

        if len(batch) >= BATCH_SIZE or (len(batch) > 0 and telemetry_queue.empty()):
            try:
                inserted = _insert_batch(cursor, batch)
                conn.commit()
                logger.info(f"Sync DB réussi: {inserted}/{len(batch)} nouveaux événements. "
                            f"(File d'attente: {telemetry_queue.qsize()})")
                batch = []
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
                # Connection lost: keep the batch and retry it after reconnecting.
                logger.warning(f"Connexion DB perdue: {e}. Tentative de reconnexion "
                               f"({len(batch)} événements en attente)...")
                conn, cursor = _connect_db()
                if conn is None:
                    for record in batch:
                        _reject(record, 'database unreachable at shutdown')
                    logger.error(f"Connexion DB définitivement perdue: {len(batch)} événements "
                                 f"sauvegardés dans {REJECTED_FILE}.")
                    break
            except Exception as e:
                # A record in the batch is invalid: retry one by one so only that
                # record is set aside (in REJECTED_FILE), not the whole batch.
                logger.warning(f"Echec du lot ({e}); nouvelle tentative événement par événement...")
                try:
                    conn.rollback()
                    inserted = _insert_one_by_one(conn, cursor, batch)
                    logger.info(f"Lot récupéré: {inserted}/{len(batch)} événements insérés.")
                    batch = []
                except (psycopg2.OperationalError, psycopg2.InterfaceError) as e2:
                    logger.warning(f"Connexion DB perdue pendant la reprise: {e2}. Reconnexion...")
                    conn, cursor = _connect_db()
                    if conn is None:
                        for record in batch:
                            _reject(record, 'database unreachable at shutdown')
                        break

    if conn:
        cursor.close()
        conn.close()
    logger.info("Connexion DB fermée proprement.")


# =====================================================================
# CALLBACKS MQTT
# =====================================================================
def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        logger.info(f"Tunnel WebSocket établi vers {BROKER_HOST}.")
        session = " (session persistante reprise)" if getattr(flags, 'session_present', False) else ""
        client.subscribe(TOPIC, qos=MQTT_QOS)
        logger.info(f"Abonnement aux topics: {TOPIC} (QoS {MQTT_QOS}){session}")
    else:
        logger.error(f"Echec d'authentification (Code: {reason_code})")


def on_message(client, userdata, msg):
    try:
        if not DB_CONNECTED:
            return
        payload_str = msg.payload.decode('utf-8')
        payload_json = json.loads(payload_str)

        db_record = parse_wmem_record(payload_json)

        if db_record:
            try:
                # Back-pressure: wait a little if the DB writer is behind, but never
                # block the MQTT loop long enough to miss keep-alives.
                telemetry_queue.put(db_record, timeout=QUEUE_PUT_TIMEOUT_SEC)
            except queue.Full:
                global DROPPED_COUNT
                DROPPED_COUNT += 1
                if DROPPED_COUNT == 1 or DROPPED_COUNT % 1000 == 0:
                    logger.error(f"File d'attente pleine ({QUEUE_MAXSIZE}): {DROPPED_COUNT} "
                                 f"événements ignorés depuis le démarrage. La base est-elle lente ?")
                return
            logger.debug(f"Capturé: {msg.topic}")

    except json.JSONDecodeError:
        logger.warning(f"Payload non-JSON ignoré sur le topic: {msg.topic}")
    except Exception as e:
        logger.error(f"Exception dans on_message: {e}")


def on_disconnect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        logger.warning(f"Déconnexion inattendue du WebSocket (Code: {reason_code}). Reconnexion...")


# =====================================================================
# INITIALISATION
# =====================================================================
def start_ingestion_service():
    global SYSTEM_RUNNING
    threading.current_thread().name = "Main-MQTT"

    print("=" * 70)
    print("   SERVICE DE TELEMETRIE WIS2 (MQTT -> POSTGRESQL)")
    print("=" * 70)

    db_thread = threading.Thread(target=db_writer_worker, daemon=True)
    db_thread.start()

    purge_hour = int(os.environ.get('PURGE_HOUR', '3') or '3')
    purge_on_startup = os.environ.get('PURGE_ON_STARTUP', '').strip().lower() in ('1', 'true', 'yes', 'on')
    purge_thread = threading.Thread(
        target=purge_scheduler_worker,
        kwargs={
            'stop_fn': lambda: not SYSTEM_RUNNING,
            'hour': purge_hour,
            'on_startup': purge_on_startup,
        },
        name="Purge-Scheduler",
        daemon=True,
    )
    purge_thread.start()
    logger.info(
        f"Nightly purge scheduler active (hour={purge_hour:02d}:00, on_startup={purge_on_startup})."
    )

    persistent = bool(MQTT_CLIENT_ID)
    client_id = MQTT_CLIENT_ID or f"wis2-telemetry-subject-{uuid.uuid4().hex[:8]}"

    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=not persistent,
        transport=TRANSPORT_TYPE
    )
    logger.info(f"Client MQTT '{client_id}' (session {'persistante' if persistent else 'propre'}).")

    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    client.username_pw_set(USERNAME, PASSWORD)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS)
    if TRANSPORT_TYPE == 'websockets':
        client.ws_set_options(path=WEBSOCKET_PATH)

    def _handle_sigterm(signum, frame):
        logger.warning("SIGTERM reçu. Arrêt en cours...")
        client.disconnect()

    signal.signal(signal.SIGTERM, _handle_sigterm)

    try:
        logger.info("Exécution du handshake WebSocket...")
        client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
        logger.info("Boucle réseau active... Appuyez sur Ctrl+C pour arrêter.")
        client.loop_forever()
    except KeyboardInterrupt:
        print("\n")
        logger.warning("Signal d'arrêt reçu. Fermeture de la boucle réseau...")
    except Exception as e:
        logger.critical(f"Erreur fatale de connexion MQTT: {e}")
    finally:
        SYSTEM_RUNNING = False
        client.disconnect()
        logger.info("Attente que le thread DB écrive les dernières données...")
        db_thread.join(timeout=30)
        purge_thread.join(timeout=5)
        logger.info("Arrêt complet du système.")


if __name__ == "__main__":
    start_ingestion_service()
