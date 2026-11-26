import os
import socket
import threading
import time
from contextlib import contextmanager
from random import choice, uniform

import psycopg2
from flask import Flask, Response, g, redirect, render_template_string, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

app = Flask(__name__)

DB = dict(
    host=os.environ.get("DB_HOST", "db"),
    user=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"],
    dbname=os.environ["POSTGRES_DB"],
)
HOSTNAME = socket.gethostname()
LOKASI = ["Sumbersari", "Kaliwates", "Patrang", "Ajung", "Rambipuji"]
SIMULATE = os.environ.get("SIMULATE_SENSOR", "1") == "1"

# Metrik Prometheus
REQUESTS = Counter("http_requests_total", "Total request HTTP", ["method", "endpoint", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Durasi request HTTP", ["endpoint"])
INFLIGHT = Gauge("http_requests_in_flight", "Request yang sedang diproses")


@app.before_request
def _start():
    g.t0 = time.perf_counter()
    g.counted = request.path != "/metrics"
    if g.counted:
        INFLIGHT.inc()


@app.after_request
def _end(resp):
    if g.get("counted"):
        ep = request.url_rule.rule if request.url_rule else "unknown"
        LATENCY.labels(ep).observe(time.perf_counter() - g.t0)
        REQUESTS.labels(request.method, ep, resp.status_code).inc()
    return resp


@app.teardown_request
def _done(exc):
    if g.get("counted"):
        INFLIGHT.dec()


# Database
@contextmanager
def db():
    c = None
    for _ in range(10):
        try:
            c = psycopg2.connect(**DB)
            break
        except psycopg2.OperationalError:
            time.sleep(2)
    if c is None:
        raise RuntimeError("Tidak bisa konek ke database")
    try:
        with c:
            with c.cursor() as cur:
                yield cur
    finally:
        c.close()


def insert_reading(cur, lokasi, suhu=None, lembap=None, menit_lalu=0):
    suhu = suhu if suhu is not None else round(uniform(26, 34), 1)
    lembap = lembap if lembap is not None else round(uniform(60, 90), 1)
    cur.execute(
        "INSERT INTO log_sensor (lokasi, suhu, kelembapan, waktu) "
        "VALUES (%s, %s, %s, NOW() - (%s || ' minutes')::interval)",
        (lokasi, suhu, lembap, str(menit_lalu)),
    )


def init_db():
    try:
        with db() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS log_sensor (
                    id SERIAL PRIMARY KEY,
                    nama TEXT,
                    nim TEXT,
                    lokasi TEXT,
                    suhu REAL,
                    kelembapan REAL,
                    waktu TIMESTAMP DEFAULT NOW()
                )
                """
            )
            cur.execute("SELECT COUNT(*) FROM log_sensor")
            if cur.fetchone()[0] == 0:
                # data awal 3 jam terakhir supaya halaman tidak kosong
                for m in range(180, 0, -10):
                    for l in LOKASI:
                        insert_reading(cur, l, menit_lalu=m)
    except Exception as e:
        print("init_db dilewati:", e, flush=True)


def simulator():
    """Meniru sensor: tiap 20 detik mengirim satu pembacaan baru."""
    time.sleep(10)
    while True:
        try:
            with db() as cur:
                insert_reading(cur, choice(LOKASI))
        except Exception as e:
            print("simulator error:", e, flush=True)
        time.sleep(20)


HTML = """
<!DOCTYPE html>
<html lang="id"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="refresh" content="15">
<title>Cuaca Kota Jember - Smart City</title>
<style>
 *{box-sizing:border-box;margin:0;padding:0}
 body{font-family:"Segoe UI",Arial,sans-serif;background:#f1f7fd;color:#12354f}
 header{background:linear-gradient(135deg,#1b78d0,#4db3ff);color:#fff;padding:28px 16px 70px}
 .wrap{max-width:980px;margin:0 auto}
 .top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;font-size:14px;opacity:.95}
 .live{background:rgba(255,255,255,.2);padding:4px 12px;border-radius:999px;font-size:13px}
 .live i{display:inline-block;width:8px;height:8px;background:#7dffb0;border-radius:50%;margin-right:6px}
 header h1{font-size:30px;margin-top:22px}
 header p{margin-top:6px;font-size:15px;opacity:.95}
 main{margin-top:-46px;padding:0 16px 40px}
 .summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-bottom:18px}
 .stat{background:#fff;border-radius:14px;padding:18px;box-shadow:0 4px 16px rgba(30,120,190,.12)}
 .stat .l{font-size:12px;color:#6a8ba6;text-transform:uppercase;letter-spacing:.8px}
 .stat .v{font-size:30px;font-weight:700;color:#1565b0;margin-top:4px}
 .stat .s{font-size:13px;color:#6a8ba6;margin-top:2px}
 h2{font-size:18px;margin:22px 0 12px;color:#0f4c81}
 .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px}
 .loc{background:#fff;border-radius:14px;padding:16px;border-top:4px solid #4db3ff;box-shadow:0 2px 10px rgba(30,120,190,.08)}
 .loc.sejuk{border-top-color:#38bdf8}.loc.normal{border-top-color:#4ade80}.loc.panas{border-top-color:#fb923c}
 .loc .n{font-weight:600}
 .loc .t{font-size:32px;font-weight:700;color:#1565b0;margin:6px 0 2px}
 .loc .h{font-size:13px;color:#4f7391}
 .tag{display:inline-block;margin-top:8px;font-size:12px;padding:2px 10px;border-radius:999px;font-weight:600}
 .sejuk .tag{background:#e0f4ff;color:#0369a1}.normal .tag{background:#dcfce7;color:#15803d}.panas .tag{background:#ffedd5;color:#c2410c}
 .tablebox{background:#fff;border-radius:14px;box-shadow:0 2px 10px rgba(30,120,190,.08);overflow:hidden}
 table{width:100%;border-collapse:collapse;font-size:14px}
 th{background:#eaf5ff;color:#0f4c81;text-align:left;padding:10px 14px;font-weight:600}
 td{padding:10px 14px;border-top:1px solid #e8f1f9}
 footer{text-align:center;font-size:12px;color:#6a8ba6;padding:0 16px 30px}
</style></head><body>
<header><div class="wrap">
 <div class="top"><span>Pemerintah Kabupaten Jember &middot; Smart City</span>
 <span class="live"><i></i>Sistem aktif</span></div>
 <h1>Cuaca Kota Jember</h1>
 <p>Pantauan suhu dan kelembapan terkini dari sensor di lima kecamatan.</p>
</div></header>
<main><div class="wrap">
 <div class="summary">
  <div class="stat"><div class="l">Rata-rata suhu</div><div class="v">{{ avg_t }} °C</div><div class="s">dari {{ locs|length }} kecamatan</div></div>
  <div class="stat"><div class="l">Rata-rata kelembapan</div><div class="v">{{ avg_h }} %</div><div class="s">kondisi saat ini</div></div>
  <div class="stat"><div class="l">Terpanas</div><div class="v">{{ hot[1] }} °C</div><div class="s">{{ hot[0] }}</div></div>
  <div class="stat"><div class="l">Pembacaan 24 jam</div><div class="v">{{ total24 }}</div><div class="s">data sensor tercatat</div></div>
 </div>

 <h2>Kondisi per kecamatan</h2>
 <div class="grid">
 {% for l in locs %}
  <div class="loc {{ l.kelas }}">
   <div class="n">{{ l.lokasi }}</div>
   <div class="t">{{ l.suhu }}°C</div>
   <div class="h">Kelembapan {{ l.lembap }}%</div>
   <span class="tag">{{ l.label }}</span>
   <div class="h" style="margin-top:8px">Update {{ l.jam }}</div>
  </div>
 {% endfor %}
 </div>

 <h2>Riwayat pembacaan terbaru</h2>
 <div class="tablebox"><table>
  <tr><th>Waktu (WIB)</th><th>Kecamatan</th><th>Suhu</th><th>Kelembapan</th></tr>
  {% for r in rows %}
  <tr><td>{{ r[0] }}</td><td>{{ r[1] }}</td><td>{{ r[2] }} °C</td><td>{{ r[3] }} %</td></tr>
  {% endfor %}
 </table></div>
</div></main>
<footer>Halaman diperbarui otomatis setiap 15 detik &middot; Server: {{ host }}</footer>
</body></html>
"""


def kategori(t):
    if t < 28:
        return "sejuk", "Sejuk"
    if t < 32:
        return "normal", "Normal"
    return "panas", "Panas"


@app.route("/")
def index():
    with db() as cur:
        cur.execute(
            "SELECT DISTINCT ON (lokasi) lokasi, suhu, kelembapan, "
            "to_char((waktu AT TIME ZONE 'UTC') AT TIME ZONE 'Asia/Jakarta','HH24:MI:SS') "
            "FROM log_sensor ORDER BY lokasi, id DESC"
        )
        latest = {r[0]: r for r in cur.fetchall()}
        cur.execute(
            "SELECT COUNT(*) FROM log_sensor WHERE waktu > NOW() - interval '24 hours'"
        )
        total24 = cur.fetchone()[0]
        cur.execute(
            "SELECT to_char((waktu AT TIME ZONE 'UTC') AT TIME ZONE 'Asia/Jakarta','DD-MM-YYYY HH24:MI:SS'), "
            "lokasi, round(suhu::numeric,1), round(kelembapan::numeric,1) "
            "FROM log_sensor ORDER BY id DESC LIMIT 10"
        )
        rows = cur.fetchall()

    locs = []
    for nama in LOKASI:
        if nama in latest:
            _, t, h, jam = latest[nama]
            kelas, label = kategori(t)
            locs.append(dict(lokasi=nama, suhu=round(t, 1), lembap=round(h, 1),
                             kelas=kelas, label=label, jam=jam))
    if locs:
        avg_t = round(sum(l["suhu"] for l in locs) / len(locs), 1)
        avg_h = round(sum(l["lembap"] for l in locs) / len(locs), 1)
        top = max(locs, key=lambda l: l["suhu"])
        hot = (top["lokasi"], top["suhu"])
    else:
        avg_t = avg_h = "-"
        hot = ("-", "-")

    return render_template_string(
        HTML, locs=locs, rows=rows, avg_t=avg_t, avg_h=avg_h,
        hot=hot, total24=total24, host=HOSTNAME,
    )


@app.route("/tambah")
def tambah():
    # endpoint masukan data sensor (dipakai load test k6)
    with db() as cur:
        insert_reading(cur, choice(LOKASI))
    return redirect("/")


@app.route("/health")
def health():
    return "ok"


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


init_db()
if SIMULATE:
    threading.Thread(target=simulator, daemon=True).start()