from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any


class AuditLedger:
    """Hash-chained local audit log; a future anchor publishes event hashes."""

    def append(self, connection: sqlite3.Connection, event_type: str,
               aggregate_type: str, aggregate_id: str | int,
               payload: dict[str, Any]) -> str:
        previous = connection.execute(
            "SELECT event_hash FROM audit_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else None
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        canonical = "|".join([previous_hash or "", event_type, aggregate_type,
                              str(aggregate_id), payload_json])
        event_hash = hashlib.sha256(canonical.encode()).hexdigest()
        connection.execute(
            "INSERT INTO audit_events (event_type,aggregate_type,aggregate_id,payload_json,previous_hash,event_hash) VALUES (?,?,?,?,?,?)",
            (event_type, aggregate_type, str(aggregate_id), payload_json, previous_hash, event_hash),
        )
        return event_hash

