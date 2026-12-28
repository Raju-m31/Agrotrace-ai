from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Dict, List


def supabase_sync_enabled() -> bool:
    if os.getenv("AGROTRACE_SYNC_SUPABASE", "0").strip() != "1":
        return False
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


def upsert_supabase_row(table: str, row: Dict[str, Any], on_conflict: str) -> bool:
    if not supabase_sync_enabled():
        return False
    base_url = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    q = urllib.parse.urlencode({"on_conflict": on_conflict})
    url = f"{base_url}/rest/v1/{table}?{q}"
    body = json.dumps(row).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6):
            return True
    except Exception:
        return False


def fetch_supabase_rows(table: str, filters: Dict[str, str] | None = None) -> List[Dict[str, Any]]:
    if not supabase_sync_enabled():
        return []
    base_url = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    params: Dict[str, str] = {"select": "*"}
    for k, v in (filters or {}).items():
        params[k] = f"eq.{v}"
    url = f"{base_url}/rest/v1/{table}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, list) else []
    except Exception:
        return []