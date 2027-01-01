"""Temporary, read-only: copies the saved tables an audit needs, locks them with a one-time public
key and prints only the locked text. Never prints a value, a count or a total. Removed after use."""
import base64, json, lzma, os, sqlite3, subprocess, sys, tempfile
MODE = sys.argv[1]
src = sqlite3.connect("file:data/weather.db?mode=ro", uri=True)
tabs = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
BIG = {"raw_responses", "evaluations", "props_lines", "forecast_members", "market_snapshots", "novig_lines",
       "poly_props", "observations", "weather_blend", "point_forecasts", "player_games", "ingame_snaps", "obs_max6",
       "decided_today", "sports_odds", "injury_reports", "official_forecasts", "combo_checks"}
tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "o.db")
dst = sqlite3.connect(out)
inv = {"size": os.path.getsize("data/weather.db"), "tables": {}}
for t in tabs:
    cols = [r[1] + " " + (r[2] or "") for r in src.execute(f'PRAGMA table_info("{t}")')]
    inv["tables"][t] = {"n": src.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0], "cols": cols}
sql = [r[0] for r in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")]
dst.execute("CREATE TABLE _inv (j TEXT)"); dst.execute("INSERT INTO _inv VALUES (?)", (json.dumps({"inv": inv, "sql": sql}),))
def copy(name, q):
    cur = src.execute(q); cols = [d[0] for d in cur.description]
    dst.execute(f'CREATE TABLE "{name}" ({",".join(chr(34)+c+chr(34) for c in cols)})')
    dst.executemany(f'INSERT INTO "{name}" VALUES ({",".join("?"*len(cols))})', cur)
for t in (tabs if MODE == 'all' else []):
    if t not in BIG:
        copy(t, f'SELECT * FROM "{t}"')
for name, q in (json.load(open("audit_tmp/queries.json")) if MODE == "all" else {}).items():
    copy(name, q)
# The app's own page and counts, built on this throwaway copy. Nothing is published or saved back.
import contextlib, io, traceback
app = {}
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(open(os.devnull, 'w')):
    try:
        sys.path.insert(0, os.getcwd())
        import yaml
        from kweather import digest, learning, closing
        from kweather.storage import DB
        from kweather.config import load_config
        cfg = load_config("config.yaml"); db = DB("data/weather.db")
        try: closing.use_db(db)
        except Exception: pass
        digest.write_digest(db, cfg, os.path.join(tmp, "today.html"))
        app["page"] = open(os.path.join(tmp, "today.html")).read()
        app["health"] = {k: {a: b for a, b in v.items() if isinstance(b, (int, float, str, bool, type(None)))} for k, v in learning.kind_health(db, cfg).items()}
        app["reason"] = {str(r["id"]): learning.practice_reason(r, cfg) for r in db.q("SELECT * FROM picks")}
    except Exception:
        app["err"] = traceback.format_exc()
dst.execute("CREATE TABLE _app (j TEXT)"); dst.execute("INSERT INTO _app VALUES (?)", (json.dumps(app, default=str),))
dst.commit(); dst.execute("VACUUM"); dst.close()
x = os.path.join(tmp, "o.xz")
with lzma.open(x, "wb", preset=9 | lzma.PRESET_EXTREME) as f: f.write(open(out, "rb").read())
key = os.urandom(32).hex()
kf = os.path.join(tmp, "k"); open(kf, "w").write(key)
subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "file:" + kf, "-in", x, "-out", x + ".enc"], check=True)
subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", "audit_tmp/pub.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", kf, "-out", kf + ".enc"], check=True)
print("KEY " + base64.b64encode(open(kf + ".enc", "rb").read()).decode())
b = base64.b64encode(open(x + ".enc", "rb").read()).decode()
for i in range(0, len(b), 8000): print("DAT " + b[i:i+8000])
print("END")
