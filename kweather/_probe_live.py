"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1Vd7j+xZeaU/u0E6BUQ3
+4SCEqRIDGXnM2izL40C1r3R2UI9sa/ePMFuMnpXUbbHNiNDNZi7RE2eTPH6LzeV
UTY0VtnqO75pyLt+vCfDryYe2nG9MTxRD19yRMa+PNnvTtarp6jJpGUA3VSQeX37
nP82mO3zdA1zPSKiCmSvAkIR2en1MDuhNnnnNVS2rrAPRHace859sVuCqPZ/+dp7
AFBwIKmWRkiXyAz73ayCleflNMZnh9prYcnAnxfeOAO1mvSX83RFLGbVWCDncyXy
8UUP8BkO/3so8/WAipddOFwVaoQLFX9769xOgDBGzwqwK4qjZ6Hl16kfnJRLzpHu
HQF89XZ6uaOx/xLAABLkDuFDx32dRODkhIWgF30LIAa4ON86/YpLIgOlvmf9NdCO
FcG6Ng9z+4H+s6MfW8vqgfHPulq773rQ7Awj/EyOoyG1x49tE0ZAx7UavBHVmGwi
W3sLMvYK9iwRaPGyhU6sULmLERS7CIHGJBOQSb3qMQDTAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    try:
        from .fees import taker_fee_total, fee_per_contract
        up = lambda p: taker_fee_total(float(p), 1)
        near = lambda p: round(0.07 * float(p) * (1 - float(p)) + 1e-9, 2)
        rows = db.q("""SELECT price, fees FROM bet_results WHERE contracts=1 AND price>0 AND price<1 AND fees>0
                       AND status IN ('won','lost','open')""")
        t = {"n": len(rows), "real": 0.0, "f10": 0.0, "up": 0.0, "near": 0.0, "differ": 0, "differ_real_near": 0, "differ_real_up": 0}
        for r in rows:
            fr = round(float(r["fees"]), 4); p = r["price"]
            t["real"] += fr; t["f10"] += fee_per_contract(float(p), 10); t["up"] += up(p); t["near"] += near(p)
            if abs(up(p) - near(p)) > 1e-9:
                t["differ"] += 1
                t["differ_real_near"] += abs(fr - near(p)) < 1e-9
                t["differ_real_up"] += abs(fr - up(p)) < 1e-9
        out.append("BUYONLY " + json.dumps({k: (round(v, 2) if isinstance(v, float) else v) for k, v in t.items()}))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
