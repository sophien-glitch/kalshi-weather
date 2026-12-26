"""Temporary, read-only: builds the page from a copy of the saved data, locks it with a one-time
public key and prints only the locked text. Nothing is published or saved. Removed after use."""
import base64, contextlib, io, lzma, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "p.html")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    from kweather.config import load_config
    from kweather.digest import write_digest
    from kweather.storage import DB
    write_digest(DB("data/weather.db"), load_config(), out)
x = os.path.join(tmp, "o.xz")
with lzma.open(x, "wb", preset=9) as f: f.write(open(out, "rb").read())
key = os.urandom(32).hex(); kf = os.path.join(tmp, "k"); open(kf, "w").write(key)
subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "file:" + kf, "-in", x, "-out", x + ".enc"], check=True)
subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", "audit_tmp/pub.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", kf, "-out", kf + ".enc"], check=True)
print("KEY " + base64.b64encode(open(kf + ".enc", "rb").read()).decode())
b = base64.b64encode(open(x + ".enc", "rb").read()).decode()
for i in range(0, len(b), 8000): print("DAT " + b[i:i+8000])
print("END")
