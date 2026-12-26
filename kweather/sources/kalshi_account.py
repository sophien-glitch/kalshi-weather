"""Optional: reads your own Kalshi fills (recent and archived), settlements and waiting orders with a
view-only API key.

Read-only by design:
- The only HTTP method in this file is GET. There is no POST, PUT or DELETE.
- Only the paths in ALLOWED_PATHS can be requested; anything else is refused
  before a request is made. None of them can place, change or cancel an order.
- The key is read from environment variables (GitHub Actions secrets in the
  cloud), never from a file in the repo, and is never printed, logged or put
  on the page. Errors say what went wrong without repeating the key.

Environment variables:
  KALSHI_API_KEY_ID    the key's ID from Kalshi
  KALSHI_PRIVATE_KEY   the whole private key file, BEGIN and END lines included
  (on a laptop you can instead set KALSHI_PRIVATE_KEY_FILE to the file's path)

Signing follows Kalshi's docs: timestamp in milliseconds + "GET" + the path
from /trade-api/v2 (no query string), signed with the key (Ed25519, or RSA-PSS
with SHA-256), base64-encoded, sent in the KALSHI-ACCESS-* headers.
"""
import base64
import os
import time
from urllib.parse import urlparse

from ..http import HttpError

ALLOWED_PATHS = ("/portfolio/fills", "/portfolio/settlements", "/portfolio/orders", "/historical/fills")
KEY_ID_ENV = "KALSHI_API_KEY_ID"
KEY_ENV = "KALSHI_PRIVATE_KEY"
KEY_FILE_ENV = "KALSHI_PRIVATE_KEY_FILE"


class AccountKeyError(Exception):
    pass


def key_configured(environ=None):
    env = os.environ if environ is None else environ
    return bool((env.get(KEY_ID_ENV) or "").strip()
                and ((env.get(KEY_ENV) or "").strip() or (env.get(KEY_FILE_ENV) or "").strip()))


def _load_private_key(environ):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    pem = (environ.get(KEY_ENV) or "").strip()
    if not pem and environ.get(KEY_FILE_ENV):
        try:
            with open(os.path.expanduser(environ[KEY_FILE_ENV])) as f:
                pem = f.read().strip()
        except OSError:
            raise AccountKeyError(f"couldn't open the file named in {KEY_FILE_ENV}")
    # GitHub secrets sometimes arrive with literal \n instead of line breaks.
    if "\\n" in pem and "\n" not in pem:
        pem = pem.replace("\\n", "\n")
    try:
        return load_pem_private_key(pem.encode(), password=None)
    except Exception:
        # Deliberately no detail: the error text must never echo the key.
        raise AccountKeyError(f"couldn't read {KEY_ENV}. Paste the whole private key file, "
                              "including the BEGIN and END lines.")


class KalshiAccount:
    def __init__(self, http, base_urls, environ=None):
        env = os.environ if environ is None else environ
        if not key_configured(env):
            raise AccountKeyError("no API key set")
        self.key_id = env[KEY_ID_ENV].strip()
        self.key = _load_private_key(env)
        self.http = http
        self.base_urls = list(base_urls)

    def _sign(self, text):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
        data = text.encode()
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            sig = self.key.sign(data)
        elif isinstance(self.key, rsa.RSAPrivateKey):
            sig = self.key.sign(data, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                  salt_length=padding.PSS.DIGEST_LENGTH),
                                hashes.SHA256())
        else:
            raise AccountKeyError("the private key is neither Ed25519 nor RSA")
        return base64.b64encode(sig).decode()

    def get(self, path, params=None):
        """GET one of the read-only portfolio endpoints. Nothing else is possible."""
        if path not in ALLOWED_PATHS:
            raise ValueError(f"{path} is not a read-only endpoint this app allows")
        last = None
        for base in self.base_urls:
            url = base.rstrip("/") + path
            ts = str(int(time.time() * 1000))
            headers = {"KALSHI-ACCESS-KEY": self.key_id, "KALSHI-ACCESS-TIMESTAMP": ts,
                       "KALSHI-ACCESS-SIGNATURE": self._sign(ts + "GET" + urlparse(url).path)}
            try:
                return self.http.get_json(url, params=params, headers=headers)
            except HttpError as e:
                last = e
                if e.status in (401, 403):
                    raise HttpError(path, e.status,
                                    "Kalshi refused the key. Check the key ID and that it can read your portfolio.")
                if e.status and e.status < 500 and e.status not in (404, 429):
                    raise
        raise last

    def _paged(self, path, field, min_ts):
        out, cursor = [], None
        for _ in range(50):
            p = {"limit": 1000, "min_ts": int(min_ts)}
            if cursor:
                p["cursor"] = cursor
            data = self.get(path, p)
            out.extend(data.get(field) or [])
            cursor = data.get("cursor")
            if not cursor or not data.get(field):
                break
        return out

    def fills(self, min_ts):
        return self._paged("/portfolio/fills", "fills", min_ts)

    def historical_fills(self, min_ts):
        """Your older fills, which Kalshi moves out of /portfolio/fills into its archive (Dec 26, her
        "Yes to all": 71 of her Nov 3 bets dropped out of the live lists). Read only."""
        return self._paged("/historical/fills", "fills", min_ts)

    def settlements(self, min_ts):
        return self._paged("/portfolio/settlements", "settlements", min_ts)

    def resting_orders(self):
        """Your orders still waiting to fill. Read only: this app can't cancel or change them."""
        return self._orders("resting")

    def canceled_orders(self, min_ts):
        """Dec 21 (her "Do it"): your orders that ended without filling (cancelled by you, or expired at
        the event start) since min_ts (seconds), so the page can say they didn't fill. Read only."""
        return self._orders("canceled", min_ts)

    def _orders(self, status, min_ts=None):
        out, cursor = [], None
        for _ in range(10):
            p = {"status": status, "limit": 200}
            if min_ts:
                p["min_ts"] = int(min_ts)
            if cursor:
                p["cursor"] = cursor
            data = self.get("/portfolio/orders", p)
            out.extend(data.get("orders") or [])
            cursor = data.get("cursor")
            if not cursor or not data.get("orders"):
                break
        return out
