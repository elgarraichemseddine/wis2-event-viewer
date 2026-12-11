import json
import os
import signal
import time
import asyncio
import logging
import threading

import psycopg2
from channels.layers import get_channel_layer

logger = logging.getLogger("WIS2_EventListener")
_running = True

EVENT_COLUMNS = (
    'id', 'event_type', 'severity', 'source', 'subject', 'title',
    'display_title', 'description', 'event_time',
    'subtype', 'ingested_at', 'incident_hash',
    'channel', 'dataschema',
)


CATCH_UP_PAGE = 500
CATCH_UP_MAX_PAGES = 40  # at most 20 000 events re-sent after a long outage


def _hydrate_and_broadcast(conn, uuids, channel_layer, loop):
    """Fetch full Event rows by UUID and broadcast to WebSocket clients.

    Returns the latest ``ingested_at`` among the broadcast rows (database
    clock), or None when nothing was sent.
    """
    cur = conn.cursor()
    try:
        if uuids:
            cur.execute(
                f"SELECT {', '.join(EVENT_COLUMNS)} FROM events WHERE id = ANY(%s::uuid[]) ORDER BY ingested_at ASC",
                (uuids,),
            )
        else:
            return None
        rows = cur.fetchall()
    finally:
        cur.close()

    events = []
    for row in rows:
        ingested_at = row[10]
        events.append({
            'id': str(row[0]),
            'event_type': row[1],
            'severity': row[2],
            'source': row[3],
            'subject': str(row[4]) if row[4] else None,
            'subject_id': str(row[4]) if row[4] else None,
            'title': row[5],
            'display_title': row[6],
            'description': row[7],
            'event_time': row[8].isoformat() if row[8] else None,
            'subtype': row[9],
            'ingested_at': ingested_at.isoformat() if ingested_at else None,
            'incident_hash': row[11],
            'channel': row[12],
            'dataschema': row[13],
        })

    if events:
        loop.run_until_complete(
            channel_layer.group_send('events_live', {'type': 'new_events', 'events': events})
        )
        logger.info(f"Broadcast {len(events)} events to WebSocket clients")
    return max((row[10] for row in rows if row[10] is not None), default=None)


def _catch_up_broadcast(conn, last_seen_at, channel_layer, loop):
    """After reconnection, broadcast the events inserted during the offline window.

    Pages through the gap (500 rows at a time, bounded) using the database's own
    ``ingested_at`` clock. Returns the new high-water mark.
    """
    if last_seen_at is None:
        return None
    total = 0
    # Keyset pagination on (ingested_at, id): rows of one ingestion batch share
    # the same ingested_at, so the id breaks ties and no row is skipped.
    key_time, key_id = last_seen_at, '00000000-0000-0000-0000-000000000000'
    for _ in range(CATCH_UP_MAX_PAGES):
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT id, ingested_at FROM events WHERE (ingested_at, id) > (%s, %s::uuid) "
                "ORDER BY ingested_at, id LIMIT %s",
                (key_time, key_id, CATCH_UP_PAGE),
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        if not rows:
            break
        _hydrate_and_broadcast(conn, [str(r[0]) for r in rows], channel_layer, loop)
        total += len(rows)
        key_id, key_time = str(rows[-1][0]), rows[-1][1]
        last_seen_at = max(last_seen_at, key_time)
        if len(rows) < CATCH_UP_PAGE:
            break
    else:
        logger.warning("Catch-up stopped after %d events; the remaining missed events stay in the "
                       "database and appear on page reload.", total)
    if total:
        logger.info(f"Catch-up: broadcast {total} events missed during disconnection")
    return last_seen_at


def start_event_listener():
    """Background thread: listens for PostgreSQL NOTIFY and broadcasts to WebSocket clients."""
    global _running
    _running = True

    def _handle_sigterm(signum, frame):
        global _running
        logger.info("SIGTERM reçu. Arrêt en cours...")
        _running = False

    signal.signal(signal.SIGTERM, _handle_sigterm)

    DB_CONFIG = {
        'dbname': os.environ.get('DB_NAME') or 'wis2_alerts',
        'user': os.environ.get('DB_USER') or 'wis2_admin',
        'password': os.environ['DB_PASSWORD'],
        'host': os.environ.get('DB_HOST', 'localhost'),
        'port': os.environ.get('DB_PORT', '5432'),
    }

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    channel_layer = get_channel_layer()
    last_seen_at = None

    while _running:
        conn = None
        consecutive_errors = 0
        try:
            logger.info("Connecting to PostgreSQL for NOTIFY listener...")
            conn = psycopg2.connect(**DB_CONFIG)
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            cur = conn.cursor()
            cur.execute("LISTEN wis2_events_updates;")
            cur.close()
            logger.info("Listening for wis2_events_updates notifications...")

            if last_seen_at is None:
                cur = conn.cursor()
                cur.execute("SELECT now()")
                last_seen_at = cur.fetchone()[0]
                cur.close()
            else:
                last_seen_at = _catch_up_broadcast(conn, last_seen_at, channel_layer, loop) or last_seen_at

            while _running:
                conn.poll()
                while conn.notifies:
                    notify = conn.notifies.pop(0)
                    try:
                        if notify.channel == 'wis2_events_updates':
                            try:
                                uuids = json.loads(notify.payload) if notify.payload else []
                            except (json.JSONDecodeError, TypeError):
                                uuids = []
                            newest = _hydrate_and_broadcast(conn, uuids, channel_layer, loop)
                            consecutive_errors = 0
                            if newest is not None and (last_seen_at is None or newest > last_seen_at):
                                last_seen_at = newest
                    except Exception as e:
                        logger.error(f"Broadcast error: {e}")
                        consecutive_errors += 1
                        if consecutive_errors >= 3:
                            raise
                time.sleep(0.1)

            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            logger.info("Listener arrêté.")

        except KeyboardInterrupt:
            logger.info("Shutdown requested. Closing listener...")
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            break
        except Exception as e:
            logger.error(f"Listener error: {e}. Reconnecting in 5s...")
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            time.sleep(5)
