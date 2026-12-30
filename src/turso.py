"""Minimal client for Turso's HTTP API (POST /v2/pipeline).

Used instead of the native libsql library, which waits with no time limit for
a server that doesn't answer and freezes the whole Python process while it
does. Every request here has a timeout.
"""
import math

import requests

TIMEOUT = (10, 30)  # seconds to connect, seconds to wait for data
# Turso gives a transaction about 5 seconds, so long saves are split up.
STATEMENTS_PER_TRANSACTION = 20


class TursoError(Exception):
    pass


def _encode(v):
    if hasattr(v, "item"):  # numpy scalar
        v = v.item()
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return {"type": "null"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    return {"type": "text", "value": str(v)}


def _decode(cell):
    if cell["type"] == "null":
        return None
    if cell["type"] == "integer":
        return int(cell["value"])
    if cell["type"] == "float":
        return float(cell["value"])
    return cell.get("value")


class Client:
    def __init__(self, url: str, token: str):
        url = url.strip().rstrip("/")
        for scheme in ("libsql://", "turso://"):
            if url.startswith(scheme):
                url = "https://" + url[len(scheme):]
        self._base = url
        self._http = requests.Session()
        self._http.headers["Authorization"] = f"Bearer {token.strip()}"

    def _send(self, statements, baton=None, base=None, close=True):
        """Runs (sql, args) statements in order on one connection. Returns
        (per-statement results, baton, base url, errors). An open connection
        must be continued with the baton, at the base url if one is given.
        """
        body = {"requests": [
            {"type": "execute", "stmt": {"sql": sql, "args": [_encode(a) for a in args]}}
            for sql, args in statements
        ]}
        if close:
            body["requests"].append({"type": "close"})
        if baton:
            body["baton"] = baton
        resp = self._http.post((base or self._base) + "/v2/pipeline", json=body, timeout=TIMEOUT)
        if resp.status_code != 200:
            raise TursoError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        results = data["results"][:len(statements)]
        errors = [r.get("error", r) for r in results if r.get("type") != "ok"]
        return results, data.get("baton"), data.get("base_url"), errors

    def query(self, sql: str, args=()) -> list[tuple]:
        results, _, _, errors = self._send([(sql, args)])
        if errors:
            raise TursoError(str(errors[0])[:200])
        rows = results[0]["response"]["result"]["rows"]
        return [tuple(_decode(c) for c in row) for row in rows]

    def write(self, statements):
        """Saves in transactions of up to STATEMENTS_PER_TRANSACTION, each all
        or nothing. A delete and its re-insert fit in one.
        """
        statements = list(statements)
        for start in range(0, len(statements), STATEMENTS_PER_TRANSACTION):
            chunk = statements[start:start + STATEMENTS_PER_TRANSACTION]
            _, baton, base, errors = self._send([("BEGIN", ())] + chunk, close=False)
            self._send([("ROLLBACK" if errors else "COMMIT", ())], baton=baton, base=base)
            if errors:
                raise TursoError(str(errors[0])[:200])
