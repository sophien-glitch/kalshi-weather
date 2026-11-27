import io
import json
import os
import tempfile
import unittest
import urllib.error

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa

from kweather import pagesecrets
from kweather.digest import LIVE_JS, _newbets_box


def rsa_pem(pkcs1=True):
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    fmt = serialization.PrivateFormat.TraditionalOpenSSL if pkcs1 else serialization.PrivateFormat.PKCS8
    return k.private_bytes(serialization.Encoding.PEM, fmt, serialization.NoEncryption()).decode()


def env(**kw):
    e = {"KALSHI_API_KEY_ID": "key-id", "KALSHI_PRIVATE_KEY": rsa_pem(),
         "CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "acct"}
    e.update(kw)
    return e


def fake_cf(apps, team="sophie.cloudflareaccess.com"):
    def fetch(path, token):
        if path.endswith("/access/organizations"):
            return {"result": {"auth_domain": team}}
        if path.endswith("/access/apps"):
            return {"result": apps}
        raise AssertionError(path)
    return fetch


def denied(path, token):
    raise urllib.error.HTTPError(path, 403, "forbidden", {}, io.BytesIO(b""))


class PageSecretsTest(unittest.TestCase):
    def test_writes_pkcs8_key_and_access_settings(self):
        apps = [{"domain": "other.example.com", "aud": "nope"},
                {"domain": "kalshi-weather.pages.dev", "aud": "aud-1"}]
        s, msg = pagesecrets.build(env(), fake_cf(apps))
        self.assertIn("on", msg)
        self.assertEqual(s["ACCESS_TEAM_DOMAIN"], "sophie.cloudflareaccess.com")
        self.assertEqual(s["ACCESS_AUD"], "aud-1")
        self.assertEqual(s["KALSHI_KEY_TYPE"], "rsa")
        self.assertTrue(s["KALSHI_PRIVATE_KEY_PKCS8"].startswith("-----BEGIN PRIVATE KEY-----"))
        self.assertEqual(s["KALSHI_API_KEY_ID"], "key-id")

    def test_ed25519_key(self):
        k = ed25519.Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        s, _ = pagesecrets.build(env(KALSHI_PRIVATE_KEY=k), fake_cf([{"domain": "kalshi-weather.pages.dev", "aud": "a"}]))
        self.assertEqual(s["KALSHI_KEY_TYPE"], "ed25519")

    def test_wildcard_app_counts(self):
        s, _ = pagesecrets.build(env(), fake_cf([{"domain": "*.pages.dev", "aud": "w"}]))
        self.assertEqual(s["ACCESS_AUD"], "w")

    def test_off_without_access_settings(self):
        s, msg = pagesecrets.build(env(), fake_cf([{"domain": "else.pages.dev", "aud": "x"}]))
        self.assertEqual(s, {})
        self.assertIn("no Access app covers", msg)
        s, msg = pagesecrets.build(env(), denied)
        self.assertEqual(s, {})
        self.assertIn("can't read Access settings", msg)

    def test_secrets_win_over_api(self):
        s, msg = pagesecrets.build(env(CF_ACCESS_TEAM_DOMAIN="https://t.cloudflareaccess.com/",
                                       CF_ACCESS_AUD="manual"), denied)
        self.assertEqual((s["ACCESS_TEAM_DOMAIN"], s["ACCESS_AUD"]), ("t.cloudflareaccess.com", "manual"))

    def test_off_without_key(self):
        s, msg = pagesecrets.build({"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "a"}, denied)
        self.assertEqual(s, {})
        self.assertIn("no view-only Kalshi key", msg)

    def test_write_is_owner_only_and_message_has_no_key(self):
        e = env()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            msg = pagesecrets.write(p, e, fake_cf([{"domain": "kalshi-weather.pages.dev", "aud": "a"}]))
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            self.assertEqual(json.load(open(p))["ACCESS_AUD"], "a")
            self.assertNotIn("PRIVATE", msg)
            p2 = os.path.join(d, "none.json")
            pagesecrets.write(p2, e, denied)
            self.assertFalse(os.path.exists(p2))


class NewBetsBoxTest(unittest.TestCase):
    def test_box_and_script(self):
        box = _newbets_box({"updated_at": "2026-11-27T15:00:00+00:00"})
        self.assertIn("id='newbets'", box)
        self.assertIn("data-asof='1795791600000'", box)
        self.assertIn(" hidden", box)
        self.assertIn("data-asof=''", _newbets_box({}))
        self.assertIn("/api/mybets?since=", LIVE_JS)
        # Kalshi's titles go in as text, never as HTML.
        self.assertNotIn("innerHTML=b.title", LIVE_JS)


if __name__ == "__main__":
    unittest.main()
