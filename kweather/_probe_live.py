"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwjmLlFb8OjXoS849RbWA
AVMX7MprBNs98awgBgDzlcpfA0ovbVck5X7JBK/I+bUzJO3ZHXGSkRc2Y5EBs6ma
/NGtHWftNEqBNMv0nPAbyMgn9vkYxlr4PEA+USP2e2wP88HXPIl4iBexJbROcDVX
qE0x5+TnIBSzoXNCCWgJ+Tmqdoj+3riSERPqowKMjjUBOI74EPzxxE1YvsdS2xhk
74wP/xriO27PFTzmfAJlYwicXMg1EBf98i5/sdBGkg3goRdVIekCS7K57ZXcWJgb
h/B7XUsoWndt7jkgp9XVPvttFoeecAjHc7WIJg6RNoNdlDEJjEqo71LrLonCSOV2
4UtPbI4peFfoVDfKbQ65wPDe7Qs4Xz0xA5Je1uB9HGwVS9mSADGSL55FvPDKq9kB
izRqGNQ4Y67NRpPkLqBQj8GS8zxmkdkC8PQvjQv1bnq74OD2UiMyxFbYtMdYPUwK
TcXFzR34L/YYjMpptuIveqJwpaYBN5ZrooXLicCHMvM/AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    try:
        runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-28T18:30' ORDER BY id")
        out.append("RUNS " + json.dumps([[r["id"], r["started_at"][11:16]] for r in runs]))
        ids = [r["id"] for r in runs]
        from .gameday import _still_listed, load
        from .closing import game_start, practice_only
        from .betnow import off_bet_now
        rows = db.q("""SELECT * FROM picks WHERE market_date='2026-12-28' AND category IN ('props','sports')
                       AND (tier='smaller' OR last_flagged_at >= '2026-12-28T18:30') ORDER BY ticker""")
        for p in rows:
            ev = db.q(f"""SELECT run_id, flagged, price, ev_cents, skip_reason FROM evaluations WHERE ticker=? AND side=?
                         AND run_id IN ({','.join('?'*len(ids))}) ORDER BY run_id""", (p["ticker"], p["side"], *ids))
            seq = "".join("F" if e["flagged"] else "." for e in ev)
            last = ev[-1] if ev else None
            try:
                po = bool(practice_only(dict(p), cfg))
            except Exception:
                po = None
            out.append("P " + json.dumps({"tk": p["ticker"][-34:], "side": p["side"], "tier": p["tier"], "tag": p["rule_set"],
                "made": (p["created_at"] or "")[11:16], "lastf": (p["last_flagged_at"] or "")[11:16], "price": p["price"],
                "start": str(game_start(p["ticker"]) or "")[11:16], "res": p["result"], "po": po, "seq": seq,
                "last": [last["price"], round(last["ev_cents"] or 0, 1), (last["skip_reason"] or "")[:60]] if last else None}))
        d = load(db) or {}
        out.append("GDWATCH " + json.dumps([(w["tk"][-30:], w["side"]) for w in d.get("watch") or []]) + " built " + str(d.get("built_at")))
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("HTML " + open(p).read())
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:]); out.append("HTML x")
    return "\n".join(out)
def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception:
            import traceback
            t = "ERR " + traceback.format_exc()
    data = zlib.compress(t.encode(), 9)
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    ct = Fernet(key).encrypt(data)
    pub = serialization.load_pem_public_key(PUB)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    print("PROBEKEY " + base64.b64encode(ek).decode())
    s = ct.decode()
    for i in range(0, len(s), 3000):
        print("PROBECT %04d %s" % (i // 3000, s[i:i + 3000]))
