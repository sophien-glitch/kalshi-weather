"""Gives the page's live-bets reader (functions/api/mybets.js) what it needs.

Each run writes a small JSON file of Cloudflare Pages secrets, which the
publish step uploads with wrangler and then deletes:

  KALSHI_API_KEY_ID, KALSHI_PRIVATE_KEY_PKCS8, KALSHI_KEY_TYPE
      your view-only Kalshi key, re-encoded in the format Cloudflare's code
      can read. Same key, same read-only rights.
  ACCESS_TEAM_DOMAIN, ACCESS_AUD
      which Cloudflare Access team and app sign you in to the page, so the
      reader can refuse any visit Access hasn't signed in.

The Access settings come from Cloudflare's API with the token the run already
has, or from the optional CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD secrets. If
neither works, nothing is written: the key is not copied and the page simply
shows bets as of the last run, as before. Nothing here is ever printed.
"""
import json
import os
import urllib.error
import urllib.request

from .sources.kalshi_account import KEY_ID_ENV, AccountKeyError, _load_private_key, key_configured

CF_API = "https://api.cloudflare.com/client/v4"
PAGE_HOST = "kalshi-weather.pages.dev"


def _cf_get(path, token):
    req = urllib.request.Request(CF_API + path, headers={"Authorization": f"Bearer {token}",
                                                        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _hosts(app):
    """Every hostname an Access app covers."""
    out = [app.get("domain") or ""]
    out += list(app.get("self_hosted_domains") or [])
    out += [d.get("uri") or "" for d in app.get("destinations") or [] if isinstance(d, dict)]
    return [h.strip().lower().split("/")[0] for h in out if h]


def pick_app(apps, host=PAGE_HOST):
    """The Access app that covers the page's own address: an exact match first, then a wildcard."""
    exact = [a for a in apps if host in _hosts(a) and a.get("aud")]
    if exact:
        return exact[0]
    wild = [a for a in apps if a.get("aud") and any(h.startswith("*.") and host.endswith(h[1:]) for h in _hosts(a))]
    return wild[0] if wild else None


def access_settings(environ, fetch=_cf_get):
    """(team domain, AUD tag, where they came from), or (None, None, why not)."""
    team = (environ.get("CF_ACCESS_TEAM_DOMAIN") or "").strip()
    aud = (environ.get("CF_ACCESS_AUD") or "").strip()
    if team and aud:
        return team.replace("https://", "").rstrip("/"), aud, "the CF_ACCESS_* secrets"
    token = (environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    acct = (environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    if not token or not acct:
        return None, None, "the Cloudflare secrets aren't set"
    try:
        org = (fetch(f"/accounts/{acct}/access/organizations", token) or {}).get("result") or {}
        apps = (fetch(f"/accounts/{acct}/access/apps", token) or {}).get("result") or []
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return None, None, ("the Cloudflare token can't read Access settings (it needs "
                                "Access: Organizations, Identity Providers, and Groups Read and "
                                "Access: Apps and Policies Read)")
        return None, None, f"Cloudflare answered {e.code}"
    except Exception:
        return None, None, "couldn't reach Cloudflare"
    team = (org.get("auth_domain") or "").strip()
    app = pick_app(apps)
    if not team:
        return None, None, "Cloudflare didn't return the Access team"
    if not app:
        return None, None, f"no Access app covers {PAGE_HOST}"
    return team, app["aud"], "Cloudflare"


def build(environ, fetch=_cf_get):
    """(secrets dict, message). The dict is empty when live bets should stay off."""
    if not key_configured(environ):
        return {}, "Live bets on the page are off: no view-only Kalshi key is set."
    team, aud, where = access_settings(environ, fetch)
    if not team:
        return {}, f"Live bets on the page are off: {where}."
    try:
        key = _load_private_key(environ)
    except AccountKeyError as e:
        return {}, f"Live bets on the page are off: {e}"
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
    if isinstance(key, ed25519.Ed25519PrivateKey):
        kind = "ed25519"
    elif isinstance(key, rsa.RSAPrivateKey):
        kind = "rsa"
    else:
        return {}, "Live bets on the page are off: the key is neither RSA nor Ed25519."
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return ({"KALSHI_API_KEY_ID": environ[KEY_ID_ENV].strip(), "KALSHI_PRIVATE_KEY_PKCS8": pem,
             "KALSHI_KEY_TYPE": kind, "ACCESS_TEAM_DOMAIN": team, "ACCESS_AUD": aud},
            f"Live bets on the page are on (Access settings from {where}).")


def write(path, environ=None, fetch=_cf_get):
    """Writes the secrets file (owner-only) when live bets can be on. Returns the message."""
    env = os.environ if environ is None else environ
    secrets, msg = build(env, fetch)
    if secrets:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(secrets, f)
    return msg
