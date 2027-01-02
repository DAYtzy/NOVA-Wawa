import os, re, json, time, base64, hashlib, secrets, string, threading, traceback, hmac
from datetime import datetime, timedelta
from functools import wraps
import bcrypt
from dotenv import load_dotenv
load_dotenv()
from flask import Flask, request, jsonify, send_from_directory, Response
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sqlalchemy import or_, func
from sqlalchemy.exc import IntegrityError
import mailer, push
from tzmap import TZ_CC
from security import apply_headers, pw_problem, enc, dec, crypto_status, safe_data_url
from database import ChildGuard, OtpCode, LibTrack, Track, Session, User, Contact, Message, Profile, ProfileExt, Sticker, AppSetting, UserFlag, Media, Block, RateHit, PwChange, EmailOk, PrivPref, Report, PushSub, MsgMeta, Reaction, Typing, RoomExt, ChatPref, Disappear, Role, AuditLog, Geo, Story, Room, RoomMember, Call, MsgEdit, ChatPin, UserMeta, init_db
from database import url as DB_URL

START_TS = time.time()

BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)


@app.before_request
def guard_secret():
    if ON_VERCEL and not SECRET_OK and request.path.startswith("/api/"):
        return jsonify(error="Server belum aman: SECRET_KEY belum diisi di Vercel (minimal 16 karakter).", config=True), 503


@app.after_request
def sec_headers(r):
    return apply_headers(r, request.path)


@app.errorhandler(Exception)
def handle_any_error(e):
    """Kalau ada bug tak terduga di endpoint manapun, tetap balas JSON (bukan halaman error HTML bawaan Flask)
    supaya frontend bisa nunjukin pesan yang jelas, bukan 'Terjadi kesalahan' kosong, dan supaya traceback
    aslinya tetap kecatat di log server buat ditelusuri."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    traceback.print_exc()
    if request.path.startswith("/api/admin/") or request.path.startswith("/api/rooms/"):
        # bagian ini cuma diakses staff; pesan error asli ditampilkan biar gampang dilacak tanpa perlu buka log server
        detail = str(e)
        return jsonify(error="Terjadi kesalahan di server (" + type(e).__name__ + "): " + detail[:300]), 500
    if request.path.startswith("/api/"):
        return jsonify(error="Terjadi kesalahan di server (" + type(e).__name__ + "). Coba lagi; kalau berulang, kabari ownernya."), 500
    raise e


SECRET = os.getenv("SECRET_KEY", "").strip()
SECRET_OK = len(SECRET) >= 16
ON_VERCEL = bool(os.getenv("VERCEL"))
ser = URLSafeTimedSerializer(SECRET if SECRET_OK else "dev-secret-change-me")  # kunci cadangan HANYA untuk komputer lokal
init_db()

STK_RE = re.compile(r"^\[stk:([0-9a-f]{24})\]$")
STK_DATA = re.compile(r"^data:image/(png|webp);base64,[A-Za-z0-9+/=]+$")
OFFICIAL = "NOVA"  # akun resmi pengirim pengumuman (tidak bisa login)
OWNER_IDS = {x.strip().upper() for x in os.getenv("OWNER_IDS", "").split(",") if x.strip()}  # kosong = akun pertama yang mendaftar
MED_RE = re.compile(r"^\[med:(i|v|a)(o?):([0-9a-f]{24})\]$")
KIND_OF = {"i": "image", "v": "video", "a": "audio"}
AUD_DATA = re.compile(r"^data:audio/(?:webm|ogg|mp4|mpeg|aac|x-m4a)(?:;codecs=[A-Za-z0-9.,=_-]+)?;base64,[A-Za-z0-9+/]+={0,2}$")
RX = {"👍", "❤️", "😂", "😮", "😢", "🙏"}
IMG_DATA = re.compile(r"^data:image/jpeg;base64,[A-Za-z0-9+/=]+$")
EXT_OK = {"mp4", "mov", "webm", "m4v", "3gp", "mkv", "jpg", "jpeg", "png", "webp"}
ONLINE_SEC = 25
VERIFIED = {x.strip().upper() for x in os.getenv("VERIFIED_IDS", "").split(",") if x.strip()}  # ID yang dapat centang biru
ANNOUNCE = os.getenv("ANNOUNCEMENT", "Selamat datang di NOVA WAWA. Simpan ID temanmu lalu mulai chat, telpon, atau video call.")
PUBLIC_FILES = {"index.html", "login.html", "dashboard.html", "forgot.html", "reset.html", "verify.html", "terms.html", "privacy.html", "about.html", "theme-boot.js",
                "style.css", "script.js", "sw.js", "manifest.json", "icon-192.png", "icon-512.png", "logo.png", "logo-wide.png", "download.js", "app.html", "login.mp4", "intro.mp4"}


def new_pid(db):
    while True:  # ID angka acak 8 digit (tanpa awalan 0), diulang sampai belum dipakai
        pid = str(secrets.randbelow(90_000_000) + 10_000_000)
        if not db.query(User.id).filter_by(player_id=pid).first():
            return pid


ID_COLS = [(User, "player_id"), (Contact, "owner"), (Contact, "contact_pid"), (Message, "sender"), (Message, "to_id"),
           (Profile, "player_id"), (ProfileExt, "player_id"), (Story, "owner"), (Room, "owner"),
           (RoomMember, "player_id"), (Call, "caller"), (Call, "callee"), (Media, "owner")]


def migrate_ids():
    """Sekali jalan: ganti ID lama NOVA-XXXXXX jadi angka, di semua tabel (kontak, pesan, grup, dll)."""
    try:
        with Session() as db:
            for o in [u.player_id for u in db.query(User).filter(User.player_id.like("NOVA-%"))]:
                n = new_pid(db)
                for M, col in ID_COLS:
                    c = getattr(M, col)
                    db.query(M).filter(c == o).update({c: n}, synchronize_session=False)
            db.commit()
    except Exception as e:  # jangan sampai aplikasi gagal start karena migrasi
        print("migrate_ids gagal:", e)


migrate_ids()


_cache = {"t": 0.0, "banned": set(), "vfy": {}, "first": None, "announce": "", "pwchg": set(), "mods": set(),
          "ccs": set(), "resmis": set(), "badges": {}, "muted": {}, "warns": {}, "maint": False, "maint_text": ""}


def flags(db):
    """Daftar blokir, centang manual, dan banner. Disimpan di memori ~15 detik supaya tidak membebani database."""
    if time.time() - _cache["t"] > 15:
        try:  # cabut blokir sementara yang udah lewat waktunya, sebelum baca status blokir di bawah
            now = datetime.utcnow()
            expired = db.query(UserMeta).filter(UserMeta.banned_until.isnot(None), UserMeta.banned_until <= now).all()
            if expired:
                ids = [m.player_id for m in expired]
                for m in expired:
                    m.banned_until = None
                for f in db.query(UserFlag).filter(UserFlag.player_id.in_(ids)):
                    f.banned = False
                db.commit()
        except Exception as e:
            db.rollback()
            print("auto-unban gagal:", e)
        try:
            rows = db.query(UserFlag).all()
            a = db.get(AppSetting, "announce")
            m_on = db.get(AppSetting, "maint_on")
            m_tx = db.get(AppSetting, "maint_text")
            _cache.update(t=time.time(), banned={r.player_id for r in rows if r.banned},
                          vfy={r.player_id: r.verified for r in rows if r.verified is not None},
                          announce=(a.value if a and a.value else ""), pwchg={r.player_id for r in db.query(PwChange)},
                          mods={r.player_id for r in db.query(Role) if r.role == "mod"},
                          ccs={r.player_id for r in db.query(Role) if r.role == "cc"},
                          resmis={r.player_id for r in db.query(Role) if r.role == "resmi"},
                          maint=bool(m_on and m_on.value == "1"), maint_text=(m_tx.value if m_tx else ""))
            if _cache["first"] is None:
                _cache["first"] = db.query(func.min(User.id)).filter(User.player_id != OFFICIAL).scalar()
        except Exception as e:
            db.rollback()
            print("flags gagal:", e)
        try:  # tabel baru (user_meta): dipisah supaya kalau ini gagal, cache di atas tetap kepakai
            metas = db.query(UserMeta).all()
            _cache.update(badges={r.player_id: r.badge for r in metas if r.badge},
                          muted={r.player_id: r.muted_until for r in metas if r.muted_until and r.muted_until > datetime.utcnow()},
                          warns={r.player_id: r.warns for r in metas if r.warns})
        except Exception as e:
            db.rollback()
            print("flags (user_meta) gagal:", e)
    return _cache


def is_owner(u):
    if OWNER_IDS:
        return u.player_id in OWNER_IDS
    return _cache["first"] is not None and u.id == _cache["first"]


def is_mod(u):
    return u.player_id in _cache["mods"]


def is_cc(u):
    return u.player_id in _cache["ccs"]


def is_resmi(u):
    return u.player_id in _cache["resmis"]


def is_staff(u):
    return is_owner(u) or is_mod(u) or is_resmi(u)


def is_security(u):
    """RESMI: title keamanan - khusus buka panel security/maintenance & ban berdurasi, selain hak staff biasa."""
    return is_owner(u) or is_resmi(u)


def badge_of(u):
    return visual_badge(_cache["badges"].get(u.player_id, ""), is_verified(u))


def visual_badge(manual, verified):
    """MOD/CC sudah punya label sendiri (tag merah/emas) - jangan dobel dikasih centang juga.
    Centang cuma buat title warna manual (merah/abu/emas lain) atau centang biru (verified)."""
    if manual:
        return manual
    if verified:
        return "blue"
    return ""


def muted_until(u):
    return _cache["muted"].get(u.player_id)


def warn_count(u):
    return _cache["warns"].get(u.player_id, 0)


def audit(db, u, action, target="", detail=""):
    db.add(AuditLog(actor=u.player_id, action=action, target=str(target)[:40], detail=str(detail)[:200], ts=datetime.utcnow()))
    if secrets.randbelow(50) == 0:
        db.query(AuditLog).filter(AuditLog.ts < datetime.utcnow() - timedelta(days=180)).delete(synchronize_session=False)


def is_verified(u):
    v = _cache["vfy"].get(u.player_id)
    if v is not None:
        return v
    return u.player_id == OFFICIAL or is_owner(u) or u.id == _cache["first"] or u.player_id in VERIFIED


def client_ip():
    return (request.headers.get("x-real-ip") or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or request.remote_addr or "?")[:45]


def too_many(db, key, limit, secs):
    since = datetime.utcnow() - timedelta(seconds=secs)
    return (db.query(func.count(RateHit.id)).filter(RateHit.key == key, RateHit.ts > since).scalar() or 0) >= limit


def note_hit(db, key):
    db.add(RateHit(key=key[:120], ts=datetime.utcnow()))
    db.commit()
    if secrets.randbelow(40) == 0:  # sesekali buang catatan lama
        db.query(RateHit).filter(RateHit.ts < datetime.utcnow() - timedelta(days=1)).delete(synchronize_session=False)
        db.commit()


def rl(db, key, limit, secs):
    """Pembatas laju berbasis database (berlaku lintas instance). True = boleh, False = sudah melewati batas."""
    if too_many(db, key, limit, secs):
        return False
    note_hit(db, key)
    return True


def tokver(u):
    return hashlib.sha256(u.password_hash.encode()).hexdigest()[:10]


def make_token(u):
    return ser.dumps([u.id, tokver(u)])  # berubah kalau password diganti, jadi sesi lama otomatis tidak berlaku


def load_user(db):
    try:
        v = ser.loads(request.headers.get("Authorization", "")[7:], max_age=7 * 86400)
        if isinstance(v, list) and len(v) == 2:
            u = db.get(User, v[0])
            return u if u and tokver(u) == v[1] else None
        u = db.get(User, v)  # token lama (hanya id): sah selama password belum pernah diganti lewat fitur baru
        return None if u and u.player_id in flags(db)["pwchg"] else u
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return None


def authed(f):
    @wraps(f)
    def w(*a, **k):
        with Session() as db:
            u = load_user(db)
            if not u:
                return jsonify(error="Unauthorized"), 401
            if u.player_id in flags(db)["banned"]:
                return jsonify(error="Akunmu diblokir oleh admin.", banned=True), 403
            return f(db, u, *a, **k)
    return w


def staff_only(f):
    @authed
    @wraps(f)
    def w(db, u, *a, **k):
        if not is_staff(u):
            return jsonify(error="Khusus owner, moderator, atau resmi."), 403
        return f(db, u, *a, **k)
    return w


def security_only(f):
    """RESMI + owner: panel security, maintenance, dan ban berdurasi."""
    @authed
    @wraps(f)
    def w(db, u, *a, **k):
        if not is_security(u):
            return jsonify(error="Khusus owner atau resmi."), 403
        return f(db, u, *a, **k)
    return w


def owner_only(f):
    @authed
    @wraps(f)
    def w(db, u, *a, **k):
        if not is_owner(u):
            return jsonify(error="Khusus owner."), 403
        return f(db, u, *a, **k)
    return w


def ensure_official():
    try:
        with Session() as db:
            if not db.query(User.id).filter_by(player_id=OFFICIAL).first():
                db.add(User(player_id=OFFICIAL, full_name="NOVA WAWA", birth_year=2024, email="official@nova.invalid",
                            password_hash=bcrypt.hashpw(secrets.token_hex(24).encode(), bcrypt.gensalt()).decode()))
                db.commit()
    except Exception as e:  # jangan sampai aplikasi gagal start
        print("ensure_official gagal:", e)


ensure_official()


EMPTY = {"avatar": "", "status": "", "cover": "", "public": True, "show_seen": True, "last_seen": None, "story_vis": "all", "seen_vis": "all", "msg_vis": "all", "email_ok": False, "vpn": False}


def vis_ok(vis, owner, viewer, mutual):
    """Apakah `viewer` (yang menyimpan ID `owner`) boleh melihat. mutual = pemilik juga menyimpan viewer."""
    return vis == "all" or (vis == "mutual" and (owner, viewer) in mutual)


def prof(db, ids):
    out = {i: dict(EMPTY) for i in ids}
    for p in db.query(Profile).filter(Profile.player_id.in_(ids)):
        out[p.player_id].update(avatar=p.avatar or "", status=p.status or "")
    for e in db.query(ProfileExt).filter(ProfileExt.player_id.in_(ids)):
        out[e.player_id].update(cover=e.cover or "", public=e.public is not False,
                                show_seen=e.show_seen is not False, last_seen=e.last_seen)
    for x in db.query(EmailOk).filter(EmailOk.player_id.in_(ids)):
        out[x.player_id]["email_ok"] = True
    pp = {x.player_id: x for x in db.query(PrivPref).filter(PrivPref.player_id.in_(ids))}
    for i, d in out.items():
        x = pp.get(i)
        d["story_vis"] = (x.story_vis if x and x.story_vis in ("all", "mutual", "none") else "all")
        d["seen_vis"] = (x.seen_vis if x and x.seen_vis in ("all", "mutual", "none") else ("all" if d["show_seen"] else "none"))
        d["msg_vis"] = (x.msg_vis if x and x.msg_vis in ("all", "contacts") else "all")
    return out


def pub(u, pr, mine=False):
    d = pr.get(u.player_id, EMPTY)
    o = {**u.public(), "verified": is_verified(u), "owner": is_owner(u), "mod": is_mod(u), "cc": is_cc(u), "resmi": is_resmi(u), "badge": badge_of(u)}
    if not mine:
        o.pop("birth_year", None)  # tahun lahir hanya terlihat oleh pemilik akun
    if mine:
        o.update(avatar=d["avatar"], status=d["status"], cover=d["cover"], public=d["public"],
                 show_seen=d["show_seen"], story_vis=d["story_vis"], seen_vis=d["seen_vis"], msg_vis=d["msg_vis"], mail=mailer.mail_ready(), email_verified=d["email_ok"], announce=_cache["announce"] or ANNOUNCE, is_owner=is_owner(u), is_mod=is_mod(u), is_staff=is_staff(u), official=OFFICIAL, cld=bool(cld_conf()))
    elif d["public"]:  # profil privat: foto & status disembunyikan dari orang lain
        o.update(avatar=d["avatar"], status=d["status"])
    else:
        o.update(avatar="", status="")
    return o


def touch(db, pid):
    now = datetime.utcnow()
    e = db.get(ProfileExt, pid)
    if not e:
        e = ProfileExt(player_id=pid, public=True, show_seen=True)
        db.add(e)
    if not e.last_seen or (now - e.last_seen).total_seconds() > 15:
        e.last_seen = now
        db.commit()


def log_call(db, me_id, to, body):
    try:
        s = json.loads(body)
        t = s.get("type")
    except ValueError:
        return
    if t == "offer":
        db.add(Call(caller=me_id, callee=to, video=bool((s.get("data") or {}).get("video")), status="missed"))
    elif t in ("answer", "reject"):
        c = db.query(Call).filter_by(caller=to, callee=me_id, status="missed").order_by(Call.id.desc()).first()
        if c:
            c.status = "answered" if t == "answer" else "rejected"


# ---------- kode 6 digit ke email (masuk & daftar) untuk mencegah bot ----------
OTP_TTL = 600        # kode berlaku 10 menit
OTP_COOLDOWN = 60    # jeda minimal sebelum minta kode lagi
OTP_TRIES = 5        # salah berapa kali sebelum kode hangus


def otp_hash(email, purpose, code):
    return hmac.new((SECRET or "dev-secret-change-me").encode(), ("%s|%s|%s" % (email, purpose, code)).encode(), hashlib.sha256).hexdigest()


def otp_issue(db, email, purpose, payload=""):
    """Buat kode baru, simpan hash-nya, lalu kirim ke email. True kalau email terkirim."""
    code = "%06d" % secrets.randbelow(1000000)
    now = datetime.utcnow()
    db.query(OtpCode).filter_by(email=email, purpose=purpose).delete(synchronize_session=False)
    db.add(OtpCode(email=email, purpose=purpose, code_hash=otp_hash(email, purpose, code), payload=payload or "",
                   attempts=0, expires_at=now + timedelta(seconds=OTP_TTL), created_at=now))
    db.commit()
    teks, html = mailer.otp_email(code, purpose)
    return mailer.send_mail(email, "Kode %s NOVA WAWA" % ("masuk" if purpose == "login" else "daftar"), teks, html)


def otp_check(db, email, purpose, code):
    """Cek kode. Mengembalikan (payload, None) kalau benar, atau (None, pesan_error) kalau tidak."""
    row = db.query(OtpCode).filter_by(email=email, purpose=purpose).order_by(OtpCode.id.desc()).first()
    if not row or row.expires_at < datetime.utcnow():
        return None, "Kode tidak ditemukan atau sudah kedaluwarsa. Minta kode baru."
    if row.attempts >= OTP_TRIES:
        return None, "Terlalu banyak salah. Minta kode baru."
    row.attempts += 1
    if not hmac.compare_digest(row.code_hash, otp_hash(email, purpose, code)):
        db.commit()
        return None, "Kode salah."
    payload = row.payload or ""
    db.delete(row)
    db.commit()
    return payload, None


# ---------- mode anak: akun di bawah 13 tahun harus disetujui orang tua ----------
CHILD_AGE = 13
child_ser = URLSafeTimedSerializer(SECRET if SECRET_OK else "dev-secret-change-me", salt="child-approve")


def child_year(year):
    """True kalau tahun lahir ini berarti usia di bawah 13 tahun (perkiraan dari tahun lahir saja)."""
    return time.gmtime().tm_year - int(year) < CHILD_AGE


def is_child(u):
    return u.player_id != OFFICIAL and child_year(u.birth_year)


def child_ids(db, pids):
    """ID akun anak (di bawah 13 tahun) dari daftar pids. Akun resmi tidak dihitung."""
    pids = [p for p in pids if p != OFFICIAL]
    if not pids:
        return set()
    return {x.player_id for x in db.query(User).filter(User.player_id.in_(pids)) if child_year(x.birth_year)}


def age_mismatch(db, a, b):
    """True kalau salah satu akun anak dan yang lain bukan."""
    if OFFICIAL in (a, b):
        return False
    ua = db.query(User).filter_by(player_id=a).first()
    ub = db.query(User).filter_by(player_id=b).first()
    return bool(ua and ub and child_year(ua.birth_year) != child_year(ub.birth_year))


def chat_blocked(db, a, b):
    """Anak tidak bisa chat atau menelepon orang dewasa. Dua anak hanya boleh kalau sudah saling menyimpan ID."""
    if age_mismatch(db, a, b):
        return True
    if OFFICIAL in (a, b):
        return False
    if child_ids(db, [a, b]) == {a, b}:
        ab = db.query(Contact.id).filter_by(owner=a, contact_pid=b).first()
        ba = db.query(Contact.id).filter_by(owner=b, contact_pid=a).first()
        return not (ab and ba)
    return False


def child_guard_ok(db, u):
    """Akun anak hanya bisa dipakai setelah orang tua menyetujui lewat email."""
    if not is_child(u):
        return True
    g = db.get(ChildGuard, u.player_id)
    return bool(g and g.approved)


@app.get("/api/child/approve")
def child_approve():
    """Link yang dikirim ke email orang tua. Mengaktifkan akun anak."""
    plain = {"Content-Type": "text/plain; charset=utf-8"}
    try:
        pid = child_ser.loads(request.args.get("t", ""), max_age=7 * 86400)
    except Exception:
        return "Link persetujuan tidak valid atau sudah kedaluwarsa.", 400, plain
    with Session() as db:
        g = db.get(ChildGuard, pid)
        if not g:
            return "Akun tidak ditemukan.", 404, plain
        g.approved = True
        db.commit()
    return "Akun anak sudah disetujui. Sekarang anak bisa masuk ke NOVA WAWA.", 200, plain


@app.post("/api/login/verify")
def login_verify():
    d = request.get_json(silent=True) or {}
    email = (d.get("email") or "").strip().lower()[:120]
    code = re.sub(r"\D", "", str(d.get("code") or ""))[:6]
    ip = client_ip()
    with Session() as db:
        if too_many(db, "OTPV:ip:" + ip, 60, 900) or too_many(db, "OTPV:em:" + email, 20, 900):
            return jsonify(error="Terlalu banyak percobaan kode. Tunggu sebentar."), 429
        note_hit(db, "OTPV:ip:" + ip)
        note_hit(db, "OTPV:em:" + email)
        payload, err = otp_check(db, email, "login", code)
        if err:
            return jsonify(error=err), 400
        u = db.query(User).filter_by(email=email).first()
        if not u or u.player_id == OFFICIAL:
            return jsonify(error="Kode salah."), 400
        if u.player_id in flags(db)["banned"]:
            return jsonify(error="Akunmu diblokir oleh admin.", banned=True), 403
        try:
            record_geo(db, u, d.get("tz"))
        except Exception as e:
            print("geo gagal:", e)
        if not child_guard_ok(db, u):
            return jsonify(error="Akun anak ini menunggu persetujuan orang tua.", pending=True), 403
        weak = bool((json.loads(payload or "{}") or {}).get("weak"))
        return jsonify(token=make_token(u), user=u.public(), weak=weak)


@app.post("/api/register/verify")
def register_verify():
    d = request.get_json(silent=True) or {}
    email = (d.get("email") or "").strip().lower()[:120]
    code = re.sub(r"\D", "", str(d.get("code") or ""))[:6]
    ip = client_ip()
    with Session() as db:
        if too_many(db, "OTPV:ip:" + ip, 60, 900) or too_many(db, "OTPV:em:" + email, 20, 900):
            return jsonify(error="Terlalu banyak percobaan kode. Tunggu sebentar."), 429
        note_hit(db, "OTPV:ip:" + ip)
        note_hit(db, "OTPV:em:" + email)
        payload, err = otp_check(db, email, "daftar", code)
        if err:
            return jsonify(error=err), 400
        info = json.loads(payload or "{}")
        if not info.get("hashed") or db.query(User.id).filter_by(email=email).first():
            return jsonify(error="Email sudah terdaftar. Silakan masuk."), 409
        u = None
        for _ in range(5):
            u = User(player_id=new_pid(db), full_name=info["name"], birth_year=int(info["year"]), email=email, password_hash=info["hashed"])
            db.add(u)
            try:
                db.commit()
                break
            except IntegrityError:
                db.rollback()
                u = None
        if u is None:
            return jsonify(error="Gagal membuat akun, coba lagi."), 500
        if not db.get(EmailOk, u.player_id):
            db.add(EmailOk(player_id=u.player_id, at=datetime.utcnow()))  # email sudah terbukti lewat kode
            db.commit()
        if child_year(info["year"]):  # akun anak: aktif setelah orang tua menyetujui lewat email
            db.add(ChildGuard(player_id=u.player_id, parent_email=info.get("pe") or "", approved=False))
            db.commit()
            link = public_url() + "/api/child/approve?t=" + child_ser.dumps(u.player_id)
            mailer.send_mail(info.get("pe") or "", "Setujui akun anak NOVA WAWA",
                             "Halo,\n\nAkun NOVA WAWA atas nama %s (ID %s) dibuat dengan email ini sebagai email orang tua.\n\n"
                             "Kalau kamu setuju, buka link ini untuk mengaktifkan akun:\n%s\n\n"
                             "Link berlaku 7 hari. Kalau kamu tidak merasa mendaftarkan anak, abaikan email ini."
                             % (info["name"], u.player_id, link))
            return jsonify(pending=True, msg="Akun sudah dibuat. Email persetujuan sudah dikirim ke orang tua. Akun bisa dipakai setelah disetujui."), 202
        try:
            record_geo(db, u, info.get("tz"))
        except Exception as e:
            print("geo gagal:", e)
        return jsonify(token=make_token(u), user=u.public(), verify_sent=False), 201


@app.post("/api/otp/resend")
def otp_resend():
    d = request.get_json(silent=True) or {}
    email = (d.get("email") or "").strip().lower()[:120]
    purpose = "login" if d.get("purpose") == "login" else "daftar"
    ip = client_ip()
    with Session() as db:
        if too_many(db, "OTP:ip:" + ip, 30, 3600) or too_many(db, "OTP:em:" + email, 6, 3600):
            return jsonify(error="Terlalu banyak permintaan kode. Coba lagi nanti."), 429
        row = db.query(OtpCode).filter_by(email=email, purpose=purpose).order_by(OtpCode.id.desc()).first()
        now = datetime.utcnow()
        if not row or row.expires_at < now:
            return jsonify(error="Minta kode baru dari halaman masuk."), 400
        if (now - row.created_at).total_seconds() < OTP_COOLDOWN:
            return jsonify(error="Tunggu sebentar sebelum minta kode lagi."), 429
        payload = row.payload or ""
        note_hit(db, "OTP:em:" + email)
        note_hit(db, "OTP:ip:" + ip)
        if not otp_issue(db, email, purpose, payload):
            return jsonify(error="Kode belum bisa dikirim ke email. Coba lagi nanti."), 503
        return jsonify(ok=True, msg="Kode baru sudah dikirim ke email kamu.")


@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw = (d.get("full_name") or "").strip(), (d.get("email") or "").strip().lower(), d.get("password") or ""
    try:
        year = int(d.get("birth_year"))
    except (TypeError, ValueError):
        year = 0
    if not name or "@" not in email or len(email) > 120 or len(name) > 60 or not 1900 <= year <= time.gmtime().tm_year:
        return jsonify(error="Data tidak valid."), 400
    pe = (d.get("parent_email") or "").strip().lower()[:120]
    anak = child_year(year)  # di bawah 13 tahun: wajib email orang tua, dan akun aktif setelah disetujui lewat email itu
    if anak and not mailer.mail_ready():
        return jsonify(error="Pendaftaran akun anak belum bisa dilakukan sekarang."), 503
    if anak and (not pe or "@" not in pe or pe == email):
        return jsonify(error="Akun di bawah 13 tahun perlu email orang tua yang berbeda dari emailmu."), 400
    if not d.get("agree"):
        return jsonify(error="Setujui Syarat dan Kebijakan Privasi dulu."), 400
    bad = pw_problem(pw, name, email)
    if bad:
        return jsonify(error=bad), 400
    hashed = bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()
    ip = client_ip()
    with Session() as db:
        if too_many(db, "R:" + ip, 6, 3600):
            return jsonify(error="Terlalu banyak pendaftaran dari jaringan ini. Coba lagi nanti."), 429
        note_hit(db, "R:" + ip)
        if db.query(User.id).filter_by(email=email).first():
            return jsonify(error="Email sudah terdaftar."), 409
        if mailer.mail_ready():  # akun dibuat hanya setelah kode dari email dimasukkan (anti-bot)
            if too_many(db, "OTP:em:" + email, 6, 3600) or too_many(db, "OTP:ip:" + ip, 30, 3600):
                return jsonify(error="Terlalu banyak permintaan kode. Coba lagi nanti."), 429
            note_hit(db, "OTP:em:" + email)
            note_hit(db, "OTP:ip:" + ip)
            payload = json.dumps({"name": name, "year": year, "hashed": hashed, "tz": d.get("tz") or "", "pe": pe if anak else ""})
            if not otp_issue(db, email, "daftar", payload):
                return jsonify(error="Kode belum bisa dikirim ke email. Coba lagi nanti."), 503
            return jsonify(otp=True, email=email), 200
        for _ in range(5):
            u = User(player_id=new_pid(db), full_name=name, birth_year=year, email=email, password_hash=hashed)
            db.add(u)
            try:
                db.commit()
                sent = send_verify(u)
                try:
                    record_geo(db, u, d.get("tz"))
                except Exception as e:  # pencatatan negara tidak boleh menggagalkan pendaftaran
                    print("geo gagal:", e)
                return jsonify(token=make_token(u), user=u.public(), verify_sent=sent), 201
            except IntegrityError:
                db.rollback()
        return jsonify(error="Gagal membuat akun, coba lagi."), 500


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    email, pw, ip = (d.get("email") or "").strip().lower()[:120], d.get("password") or "", client_ip()
    with Session() as db:
        if too_many(db, "L:ip:" + ip, 40, 900) or too_many(db, "L:em:" + email, 8, 900):
            return jsonify(error="Terlalu banyak percobaan masuk. Tunggu sekitar 15 menit lalu coba lagi."), 429
        u = db.query(User).filter_by(email=email).first()
        ok = False
        if u and u.player_id != OFFICIAL:
            try:
                ok = bcrypt.checkpw(pw.encode()[:72], u.password_hash.encode())
            except ValueError:
                ok = False
        if not ok:
            note_hit(db, "L:ip:" + ip)
            note_hit(db, "L:em:" + email)
            return jsonify(error="Email atau password salah."), 401
        if u.player_id in flags(db)["banned"]:
            return jsonify(error="Akunmu diblokir oleh admin.", banned=True), 403
        if not child_guard_ok(db, u):
            return jsonify(error="Akun anak ini menunggu persetujuan orang tua.", pending=True), 403
        if mailer.mail_ready():  # sesi dibuka hanya setelah kode dari email dimasukkan (anti-bot)
            if too_many(db, "OTP:em:" + email, 6, 3600) or too_many(db, "OTP:ip:" + ip, 30, 3600):
                return jsonify(error="Terlalu banyak permintaan kode. Coba lagi nanti."), 429
            note_hit(db, "OTP:em:" + email)
            note_hit(db, "OTP:ip:" + ip)
            if not otp_issue(db, email, "login", json.dumps({"weak": len(pw) < 8})):
                return jsonify(error="Kode belum bisa dikirim ke email. Coba lagi nanti."), 503
            return jsonify(otp=True, email=email), 200
        try:
            record_geo(db, u, d.get("tz"))
        except Exception as e:
            print("geo gagal:", e)
        return jsonify(token=make_token(u), user=u.public(), weak=len(pw) < 8)


@app.post("/api/password")
@authed
def change_password(db, u):
    d = request.get_json(silent=True) or {}
    old, new = d.get("old") or "", d.get("new") or ""
    if too_many(db, "P:" + u.player_id, 6, 3600):
        return jsonify(error="Terlalu banyak percobaan. Coba lagi nanti."), 429
    try:
        ok = bcrypt.checkpw(old.encode()[:72], u.password_hash.encode())
    except ValueError:
        ok = False
    if not ok:
        note_hit(db, "P:" + u.player_id)
        return jsonify(error="Password lama salah."), 400
    bad = pw_problem(new, u.full_name, u.email)
    if bad:
        return jsonify(error=bad), 400
    if new == old:
        return jsonify(error="Password baru harus berbeda dari yang lama."), 400
    u.password_hash = bcrypt.hashpw(new.encode(), bcrypt.gensalt()).decode()
    ch = db.get(PwChange, u.player_id) or PwChange(player_id=u.player_id)
    ch.at = datetime.utcnow()
    db.add(ch)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True, token=make_token(u))


@app.get("/api/me")
@authed
def me(db, u):
    return jsonify(user=pub(u, prof(db, [u.player_id]), True))


@app.get("/api/contacts")
@authed
def contacts(db, u):
    ids = [c.contact_pid for c in db.query(Contact).filter_by(owner=u.player_id).order_by(Contact.id.desc())]
    pr = prof(db, ids)
    us = {x.player_id: pub(x, pr) for x in db.query(User).filter(User.player_id.in_(ids))}
    return jsonify(contacts=[us[i] for i in ids if i in us])


@app.post("/api/contacts")
@authed
def add_contact(db, u):
    if not rl(db, "add:" + u.player_id, 30, 600):
        return jsonify(error="Terlalu banyak pencarian ID. Tunggu sebentar."), 429
    pid = ((request.get_json(silent=True) or {}).get("player_id") or "").strip().upper()
    t = db.query(User).filter_by(player_id=pid).first()
    if not t:
        return jsonify(error="ID tidak ditemukan."), 404
    if t.id == u.id:
        return jsonify(error="Itu ID kamu sendiri."), 400
    if age_mismatch(db, u.player_id, pid):
        return jsonify(error="ID ini tidak bisa disimpan karena aturan usia."), 403
    if not db.query(Contact.id).filter_by(owner=u.player_id, contact_pid=pid).first():
        db.add(Contact(owner=u.player_id, contact_pid=pid))
        db.commit()
    return jsonify(contact=pub(t, prof(db, [t.player_id])))


def msg_allowed(db, sender, to):
    """Pengguna yang memilih 'hanya yang sudah disimpan' hanya menerima pesan dari orang yang ID-nya sudah dia simpan."""
    p = db.get(PrivPref, to)
    if not p or p.msg_vis != "contacts":
        return True
    return bool(db.query(Contact.id).filter_by(owner=to, contact_pid=sender).first())


@app.post("/api/send")
@authed
def send(db, u):
    d = request.get_json(silent=True) or {}
    kind = "sig" if d.get("kind") == "sig" else "text"
    if kind == "text":
        mu = muted_until(u)
        if mu:
            return jsonify(error="Kamu sedang dibisukan sampai " + iso(mu) + "."), 403
    if not rl(db, "send:" + u.player_id, 400 if kind == "sig" else 60, 60):
        return jsonify(error="Terlalu cepat. Pelan-pelan ya."), 429
    body, to = (d.get("body") or "")[:20000 if kind == "sig" else 4000], d.get("to") or ""
    if kind == "text":
        body = body.strip()
        if body.startswith("[stk:"):
            mm = STK_RE.match(body)
            if not mm or not db.get(Sticker, mm.group(1)):
                return jsonify(error="Stiker tidak ditemukan."), 400
    med = None
    if kind == "text" and body.startswith("[med:"):
        mm = MED_RE.match(body)
        med = mm and db.get(Media, mm.group(3))
        if not med or med.owner != u.player_id or not med.ready or med.sent or med.gone \
                or KIND_OF[mm.group(1)] != med.kind or bool(mm.group(2)) != bool(med.once):
            return jsonify(error="Foto/video tidak valid."), 400
        if med.once and to.startswith("R-"):
            return jsonify(error="Sekali lihat hanya untuk chat pribadi."), 400
    if kind == "sig":
        try:
            sig_type = (json.loads(body) or {}).get("type")
        except (ValueError, AttributeError):
            sig_type = None
        if sig_type == "offer":
            if to == OFFICIAL or to.startswith("R-"):
                return jsonify(error="Panggilan hanya ke pengguna."), 400
            if not db.query(Contact.id).filter_by(owner=to, contact_pid=u.player_id).first():
                return jsonify(error="Hanya kontak yang bisa menelepon. Minta dia menyimpan ID-mu dulu."), 403
            if not rl(db, "call:" + u.player_id, 12, 600):
                return jsonify(error="Terlalu sering menelepon. Tunggu sebentar."), 429
    if kind == "text" and to == OFFICIAL:
        return jsonify(error="Akun resmi hanya mengirim pengumuman."), 400
    if kind == "text" and to.startswith("R-") and to[2:].isdigit():
        r = db.get(Room, int(to[2:]))
        ok = r and db.query(RoomMember.id).filter_by(room_id=r.id, player_id=u.player_id).first() \
            and (r.kind == "group" or r.owner == u.player_id)  # saluran: hanya pemilik yang boleh posting
    else:
        ok = db.query(User.id).filter_by(player_id=to).first()
    if ok and not to.startswith("R-") and to != OFFICIAL and chat_blocked(db, u.player_id, to):
        return jsonify(error="Akun ini tidak bisa dihubungi karena aturan usia."), 403
    if kind == "text" and ok and not to.startswith("R-") and not msg_allowed(db, u.player_id, to):
        return jsonify(error="Pengguna ini hanya menerima pesan dari orang yang ID-nya sudah dia simpan."), 403
    if not body or not ok:
        return jsonify(error="Pesan tidak valid."), 400
    reply = None
    if kind == "text" and d.get("reply_to"):
        q = db.get(Message, int(d["reply_to"])) if str(d["reply_to"]).isdigit() else None
        same = q and q.kind == "text" and (q.to_id == to if to.startswith("R-") else ((q.sender == u.player_id and q.to_id == to) or (q.sender == to and q.to_id == u.player_id)))
        if not same:
            return jsonify(error="Pesan yang dibalas tidak ditemukan."), 400
        reply = q.id
    if kind == "sig":
        log_call(db, u.player_id, to, body)
    if med:
        med.sent = True
        med.to_id = to
    m = Message(sender=u.player_id, to_id=to, kind=kind, body=enc(body) if kind == "text" else body)
    db.add(m)
    db.flush()
    if kind == "text":
        secs = disappear_secs(db, u.player_id, to)
        if reply or secs:
            db.add(MsgMeta(msg_id=m.id, reply_to=reply, deleted=False, expires_at=(datetime.utcnow() + timedelta(seconds=secs)) if secs else None))
        db.query(Typing).filter(Typing.player_id == u.player_id).delete(synchronize_session=False)
    db.commit()
    try:
        notify(db, u, to, kind, body)
    except Exception as e:  # notifikasi tidak boleh menggagalkan pengiriman pesan
        print("notify gagal:", e)
    return jsonify(decorate(db, [m], u.player_id)[0])


def disappear_key(me, to):
    return to if to.startswith("R-") else "|".join(sorted([me, to]))


def disappear_secs(db, me, to):
    x = db.get(Disappear, disappear_key(me, to))
    return x.secs if x and x.secs else 0


def free_media(db, body):
    mm = MED_RE.match(body or "")
    m = mm and db.get(Media, mm.group(3))
    if m and not m.gone:
        cld_destroy(m)
        m.data, m.gone = "", True


def purge_expired(db):
    rows = db.query(MsgMeta).filter(MsgMeta.expires_at.isnot(None), MsgMeta.expires_at < datetime.utcnow()).limit(60).all()
    if not rows:
        return
    ids = [r.msg_id for r in rows]
    for m in db.query(Message).filter(Message.id.in_(ids)):
        free_media(db, dec(m.body))
    db.query(Message).filter(Message.id.in_(ids)).delete(synchronize_session=False)
    db.query(Reaction).filter(Reaction.msg_id.in_(ids)).delete(synchronize_session=False)
    db.query(MsgMeta).filter(MsgMeta.msg_id.in_(ids)).delete(synchronize_session=False)
    db.commit()


def rx_counts(db, mid):
    out = {}
    for r in db.query(Reaction).filter(Reaction.msg_id == mid):
        out[r.emoji] = out.get(r.emoji, 0) + 1
    return out


DEL = "[del]"  # harus sama persis dengan konstanta DEL di script.js


def decorate(db, rows, me_id):
    """Pesan untuk klien: bentuknya harus cocok persis dengan yang dibaca addMsg() di script.js
    (reply:{id,sender,body}|{id,gone:true}, reactions:{emoji:[player_id,...]}, edited:bool, body==='[del]' kalau dihapus)."""
    out = [m.public() for m in rows]
    ids = [m.id for m in rows if m.kind == "text"]
    if not ids:
        return out
    meta = {x.msg_id: x for x in db.query(MsgMeta).filter(MsgMeta.msg_id.in_(ids))}
    edited = {x.msg_id for x in db.query(MsgEdit).filter(MsgEdit.msg_id.in_(ids))}
    rx = {}
    for r in db.query(Reaction).filter(Reaction.msg_id.in_(ids)):
        rx.setdefault(r.msg_id, {}).setdefault(r.emoji, []).append(r.player_id)
    qids = [x.reply_to for x in meta.values() if x.reply_to]
    quoted = {q.id: q for q in db.query(Message).filter(Message.id.in_(qids))} if qids else {}
    qdel = {x.msg_id for x in db.query(MsgMeta).filter(MsgMeta.msg_id.in_(qids), MsgMeta.deleted.is_(True))} if qids else set()
    for d in out:
        mt = meta.get(d["id"])
        if mt:
            if mt.deleted:
                d["body"] = DEL
            if mt.expires_at:
                d["exp"] = mt.expires_at.isoformat() + "Z"
            if mt.reply_to:
                q = quoted.get(mt.reply_to)
                if not q or q.id in qdel:
                    d["reply"] = {"id": mt.reply_to, "gone": True}
                else:
                    d["reply"] = {"id": mt.reply_to, "sender": q.sender, "body": preview(dec(q.body))}
        if d["id"] in edited:
            d["edited"] = True
        if d["id"] in rx:
            d["reactions"] = rx[d["id"]]
    return out


def ctl(db, sender, to, sig_type, data):
    """Peristiwa kontrol (hapus/edit/reaksi pesan, sematan, mengetik, ...) lewat jalur sinyal yang sama
    dengan panggilan suara/video. Harus kind='sig' - script.js hanya memproses kind='sig' lewat signal();
    kind lain akan salah dianggap pesan teks biasa dan muncul sebagai gelembung chat."""
    payload = json.dumps({"type": sig_type, "data": data}, separators=(",", ":"), ensure_ascii=False)
    db.add(Message(sender=sender, to_id=to, kind="sig", body=payload))


def in_conv(db, pid, m):
    if m.to_id.startswith("R-"):
        return m.to_id[2:].isdigit() and bool(db.query(RoomMember.id).filter_by(room_id=int(m.to_id[2:]), player_id=pid).first())
    return pid in (m.sender, m.to_id)


def cld_conf():
    """(cloud_name, api_key, api_secret) dari env, atau None kalau Cloudinary belum diisi."""
    name, key, sec = (os.getenv(k, "").strip() for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"))
    url = os.getenv("CLOUDINARY_URL", "").strip()
    if url and not (name and key and sec):
        mm = re.match(r"^cloudinary://([^:]+):([^@]+)@(.+)$", url)
        if mm:
            key, sec, name = mm.groups()
    return (name, key, sec) if name and key and sec else None


def cld_sign(params, secret):
    return hashlib.sha1(("&".join("%s=%s" % (k, params[k]) for k in sorted(params)) + secret).encode()).hexdigest()


def cld_destroy(m):
    cfg = cld_conf()
    if m.provider != "cld" or not cfg:
        return
    try:
        import urllib.parse, urllib.request
        params = {"invalidate": "true", "public_id": m.ref, "timestamp": str(int(time.time()))}
        data = urllib.parse.urlencode({**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])}).encode()
        urllib.request.urlopen("https://api.cloudinary.com/v1_1/%s/%s/destroy" % (cfg[0], "image" if m.kind == "image" else "video"), data=data, timeout=6).read()
    except Exception as e:
        print("hapus media gagal:", e)


def media_urls(m, cfg):
    """(url, thumb). Alamat dibuat di server dari public_id, bukan dari kiriman klien."""
    if m.provider == "db":
        u = "/api/media/%s/file?s=%s" % (m.id, ser.dumps(m.id, salt="media"))  # berlaku 6 jam
        return u, u
    base = "https://res.cloudinary.com/%s/%s/upload" % (cfg[0] if cfg else "", "video" if m.kind == "video" else "image")
    if m.kind == "image":
        u = "%s/%s.%s" % (base, m.ref, m.ext or "jpg")
        return u, u
    if m.kind == "audio":
        u = "%s/f_mp3/%s.mp3" % (base, m.ref)  # diubah ke mp3 supaya bisa diputar di semua browser
        return u, u
    native = m.ext in ("mp4", "webm")
    url = "%s/%s%s.%s" % (base, "" if native else "f_mp4,vc_h264/", m.ref, m.ext if native else "mp4")
    return url, "%s/so_0,w_480,c_limit,f_jpg/%s.jpg" % (base, m.ref)


def n0(x):
    try:
        return max(0, min(int(float(x)), 100000))
    except (TypeError, ValueError):
        return 0


def sweep_once(db):
    """Foto/video sekali lihat yang sudah dibuka lebih dari 10 menit lalu dihapus dari penyimpanan."""
    cut = datetime.utcnow() - timedelta(minutes=10)
    for m in db.query(Media).filter(Media.once.is_(True), Media.gone.is_(False), Media.viewed_at.isnot(None), Media.viewed_at < cut).limit(5).all():
        cld_destroy(m)
        m.data, m.gone = "", True
    db.commit()


@app.post("/api/media/new")
@authed
def media_new(db, u):
    if not rl(db, "med:" + u.player_id, 20, 600):
        return jsonify(error="Terlalu banyak unggahan. Tunggu sebentar."), 429
    d = request.get_json(silent=True) or {}
    kind, cfg = (d.get("kind") if d.get("kind") in ("video", "audio") else "image"), cld_conf()
    if kind == "video" and not cfg:
        return jsonify(error="Video butuh penyimpanan Cloudinary. Minta owner mengisi kuncinya di Vercel."), 400
    mid = secrets.token_hex(12)
    m = Media(id=mid, owner=u.player_id, kind=kind, provider="cld" if cfg else "db", ref=("nova/" + mid) if cfg else "",
              caption=(d.get("caption") or "").strip()[:200], once=bool(d.get("once")) and kind != "audio")
    db.add(m)
    db.commit()
    out = {"id": mid, "provider": m.provider}
    if cfg:
        params = {"public_id": m.ref, "timestamp": str(int(time.time()))}
        out["upload"] = {"url": "https://api.cloudinary.com/v1_1/%s/%s/upload" % (cfg[0], "image" if kind == "image" else "video"),
                         "fields": {**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])}}
    return jsonify(out)


@app.post("/api/media/<mid>/ready")
@authed
def media_ready(db, u, mid):
    m = db.get(Media, mid)
    if not m or m.owner != u.player_id or m.provider != "cld" or m.ready:
        return jsonify(error="Media tidak ditemukan."), 404
    d = request.get_json(silent=True) or {}
    ext = str(d.get("ext") or "").lower()
    m.ext = ext if ext in EXT_OK else ("mp4" if m.kind == "video" else "jpg")
    m.w, m.h, m.dur, m.ready = n0(d.get("w")), n0(d.get("h")), n0(d.get("dur")), True
    db.commit()
    return jsonify(ok=True)


@app.post("/api/media/<mid>/data")
@authed
def media_data(db, u, mid):
    m = db.get(Media, mid)
    d = request.get_json(silent=True) or {}
    data = d.get("data") or ""
    if not m or m.owner != u.player_id or m.provider != "db" or m.kind not in ("image", "audio") or m.ready:
        return jsonify(error="Media tidak ditemukan."), 404
    if m.kind == "audio":
        if len(data) > 500000 or not AUD_DATA.match(data):
            return jsonify(error="Pesan suara terlalu panjang atau formatnya tidak didukung."), 400
    elif len(data) > 300000 or not IMG_DATA.match(data):
        return jsonify(error="Foto terlalu besar."), 400
    m.data, m.w, m.h, m.ready = data, n0(d.get("w")), n0(d.get("h")), True
    db.commit()
    return jsonify(ok=True)


@app.get("/api/media/<mid>/file")
def media_file(mid):
    if not re.fullmatch(r"[0-9a-f]{24}", mid):
        return "", 404
    try:
        if ser.loads(request.args.get("s", ""), salt="media", max_age=21600) != mid:
            return "", 403
    except (BadSignature, SignatureExpired):
        return "", 403
    with Session() as db:
        m = db.get(Media, mid)
        data = m.data if m and m.provider == "db" and not m.once and not m.gone else ""
    if not data:
        return "", 404
    head = data.split(",", 1)[0]
    r = Response(base64.b64decode(data.split(",", 1)[1]), mimetype=head[5:head.index(";")])
    r.headers["Cache-Control"] = "private, max-age=3600"
    return r


def media_access(db, m, pid):
    """Media chat hanya boleh diambil pengirim, penerima, atau anggota grup/saluran tujuannya.
    Media status (story) tidak punya penerima, jadi tetap bisa diambil pengguna yang sudah login."""
    to = m.to_id or ""
    if m.owner == pid or to == pid:
        return True
    if to.startswith("R-") and to[2:].isdigit():
        return bool(db.query(RoomMember.id).filter_by(room_id=int(to[2:]), player_id=pid).first())
    return to == "" and bool(m.sent)


@app.post("/api/media/meta")
@authed
def media_meta(db, u):
    raw = (request.get_json(silent=True) or {}).get("ids") or []
    ids = [i for i in raw[:40] if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{24}", i)]
    sweep_once(db)
    cfg, out = cld_conf(), {}
    for m in db.query(Media).filter(Media.id.in_(ids)):
        if not m.ready or not media_access(db, m, u.player_id):
            continue
        o = {"kind": m.kind, "once": bool(m.once), "caption": m.caption or "", "w": m.w, "h": m.h, "dur": m.dur, "mine": m.owner == u.player_id}
        if m.once:
            o["state"] = "gone" if m.gone else ("opened" if m.viewed_at else "new")
        elif not m.gone:
            o["url"], o["thumb"] = media_urls(m, cfg)
        out[m.id] = o
    return jsonify(media=out)


@app.post("/api/media/<mid>/open")
@authed
def media_open(db, u, mid):
    m = db.get(Media, mid)
    if not m or not m.once or not m.ready:
        return jsonify(error="Media tidak ditemukan."), 404
    if m.owner == u.player_id or m.to_id != u.player_id:
        return jsonify(error="Tidak bisa dibuka."), 403
    # pembaruan bersyarat: hanya satu permintaan yang berhasil menandai "sudah dibuka"
    n = db.query(Media).filter(Media.id == mid, Media.viewed_at.is_(None), Media.gone.is_(False)).update({"viewed_at": datetime.utcnow()}, synchronize_session=False)
    db.commit()
    if not n:
        return jsonify(error="Sudah dibuka dan tidak bisa dilihat lagi."), 410
    if m.provider == "db":
        return jsonify(kind=m.kind, data=m.data, caption=m.caption or "")
    return jsonify(kind=m.kind, url=media_urls(m, cld_conf())[0], caption=m.caption or "")


@app.post("/api/media/<mid>/done")
@authed
def media_done(db, u, mid):
    m = db.get(Media, mid)
    if m and m.once and m.to_id == u.player_id and m.viewed_at and not m.gone:
        cld_destroy(m)
        m.data, m.gone = "", True
        db.commit()
    return jsonify(ok=True)


@app.post("/api/stickers")
@authed
def sticker_up(db, u):
    if not rl(db, "stk:" + u.player_id, 40, 600):
        return jsonify(error="Terlalu banyak unggahan stiker. Tunggu sebentar."), 429
    d = (request.get_json(silent=True) or {}).get("data") or ""
    if len(d) > 120000 or not STK_DATA.match(d):
        return jsonify(error="Stiker tidak valid atau terlalu besar."), 400
    sid = hashlib.sha256(d.encode()).hexdigest()[:24]
    if not db.get(Sticker, sid):
        db.add(Sticker(id=sid, data=d))
        db.commit()
    return jsonify(id=sid)


def purge_room(db, rid):
    db.query(RoomExt).filter(RoomExt.room_id == rid).delete(synchronize_session=False)
    db.query(Message).filter(Message.to_id == "R-%d" % rid).delete(synchronize_session=False)
    db.query(RoomMember).filter(RoomMember.room_id == rid).delete(synchronize_session=False)
    db.query(Room).filter(Room.id == rid).delete(synchronize_session=False)


def purge_user(db, pid):
    for m in db.query(Media).filter(Media.owner == pid, Media.provider == "cld").limit(15).all():
        cld_destroy(m)  # hapus juga berkas di Cloudinary (maks 15 sekali jalan)
    for r in db.query(Room).filter_by(owner=pid).all():
        purge_room(db, r.id)
    for M, col in ID_COLS:
        c = getattr(M, col)
        db.query(M).filter(c == pid).delete(synchronize_session=False)
    for M, col in ((Geo, "player_id"), (Role, "player_id"), (ChatPref, "owner"), (Typing, "player_id"), (Reaction, "player_id"), (UserFlag, "player_id"), (EmailOk, "player_id"), (PrivPref, "player_id"), (PushSub, "player_id"), (PwChange, "player_id"),
                   (Block, "owner"), (Block, "target"), (Report, "reporter")):
        c = getattr(M, col)
        db.query(M).filter(c == pid).delete(synchronize_session=False)
    # User sudah terhapus lewat ID_COLS (User.player_id)


def target_user(db, u, pid, allow_self=False):
    """Pengguna yang boleh dikenai tindakan owner (bukan akun resmi / owner / diri sendiri)."""
    t = db.query(User).filter_by(player_id=pid).first()
    if not t or t.player_id == OFFICIAL:
        return None, (jsonify(error="Pengguna tidak ditemukan."), 404)
    if not allow_self and (is_owner(t) or t.id == u.id or ((is_mod(t) or is_resmi(t)) and not is_owner(u))):
        return None, (jsonify(error="Akun owner tidak bisa dikenai tindakan ini."), 400)
    return t, None


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


def mask_email(e):
    """Sensor email buat panel owner: 2 huruf pertama + titik-titik + domain tetap kelihatan."""
    if not e or "@" not in e:
        return "•" * 6
    name, _, dom = e.partition("@")
    vis = name[:2] if len(name) > 2 else name[:1]
    return vis + "•" * max(3, len(name) - len(vis)) + "@" + dom


@app.get("/api/admin/stats")
@staff_only
def adm_stats(db, u):
    now = datetime.utcnow()
    day = now - timedelta(days=1)
    real = User.player_id != OFFICIAL
    return jsonify(
        users=db.query(func.count(User.id)).filter(real).scalar() or 0,
        new24=db.query(func.count(User.id)).filter(real, User.created_at > day).scalar() or 0,
        online=db.query(func.count(ProfileExt.player_id)).filter(ProfileExt.last_seen > now - timedelta(seconds=90)).scalar() or 0,
        msgs24=db.query(func.count(Message.id)).filter(Message.kind == "text", Message.created_at > day).scalar() or 0,
        groups=db.query(func.count(Room.id)).filter(Room.kind == "group").scalar() or 0,
        channels=db.query(func.count(Room.id)).filter(Room.kind == "channel").scalar() or 0,
        banned=len(_cache["banned"]), maint=(_cache["maint_text"] or "Aktif") if _cache["maint"] else "")


@app.get("/api/admin/users")
@staff_only
def adm_users(db, u):
    q = (request.args.get("q") or "").strip().replace("%", "").replace("_", "")[:40]
    qs = db.query(User).filter(User.player_id != OFFICIAL)
    if q:
        qs = qs.filter(or_(User.full_name.ilike("%" + q + "%"), User.player_id.like(q + "%")))
    rows = qs.order_by(User.id.desc()).limit(60).all()
    ids = [x.player_id for x in rows]
    # dibaca langsung dari database (bukan dari _cache yang 15 detik) supaya aksi staff (jadikan mod/cc,
    # kasih badge, mute, dll) langsung kelihatan efeknya pas daftar ini dimuat ulang - cache per-instance
    # di serverless bikin "butuh klik berkali-kali" kalau baca lewat _cache
    ext = {e.player_id: e for e in db.query(ProfileExt).filter(ProfileExt.player_id.in_(ids))}
    geo = {g.player_id: g for g in db.query(Geo).filter(Geo.player_id.in_(ids))}
    roles = {r.player_id: r.role for r in db.query(Role).filter(Role.player_id.in_(ids))}
    metas = {m.player_id: m for m in db.query(UserMeta).filter(UserMeta.player_id.in_(ids))}
    flagz = {f.player_id: f for f in db.query(UserFlag).filter(UserFlag.player_id.in_(ids))}
    now, out = datetime.utcnow(), []
    for x in rows:
        ls = ext[x.player_id].last_seen if x.player_id in ext else None
        g = geo.get(x.player_id)
        meta = metas.get(x.player_id)
        flag = flagz.get(x.player_id)
        xb = (meta.badge if meta else "") or ""
        mu = meta.muted_until if meta and meta.muted_until and meta.muted_until > now else None
        verified = flag.verified if flag and flag.verified is not None else is_verified(x)
        xmod, xcc, xresmi = roles.get(x.player_id) == "mod", roles.get(x.player_id) == "cc", roles.get(x.player_id) == "resmi"
        bu = meta.banned_until if meta and meta.banned_until and meta.banned_until > now else None
        out.append({"player_id": x.player_id, "full_name": x.full_name, "created_at": iso(x.created_at), "last_seen": iso(ls),
                    "online": bool(ls and (now - ls).total_seconds() < 90), "verified": verified,
                    "owner": is_owner(x), "mod": xmod, "cc": xcc, "resmi": xresmi, "badge": xb, "vb": visual_badge(xb, verified),
                    "red": xb == "red", "gray": xb == "gray", "yellow": xb == "yellow",
                    "banned": bool(flag and flag.banned), "banned_until": iso(bu) if bu else "",
                    "muted": bool(mu), "warns": (meta.warns if meta else 0) or 0,
                    "country": (g.country if g else "") or "", "vpn": bool(g and g.vpn and is_owner(u)),
                    "email": mask_email(x.email), "pw": "••••••••"})
    return jsonify(users=out)


def set_flag(db, pid, **kw):
    f = db.get(UserFlag, pid) or UserFlag(player_id=pid, banned=False)
    for k, v in kw.items():
        setattr(f, k, v)
    db.add(f)
    db.commit()
    _cache["t"] = 0.0  # muat ulang cache pada permintaan berikutnya


@app.post("/api/admin/users/<pid>/verify")
@owner_only
def adm_verify(db, u, pid):
    t, err = target_user(db, u, pid, allow_self=True)
    if err:
        return err
    val = bool((request.get_json(silent=True) or {}).get("value"))
    set_flag(db, t.player_id, verified=val)
    if val:  # cuma boleh pegang satu title/centang - kasih biru berarti cabut centang warna yang lain
        m = db.get(UserMeta, t.player_id)
        if m and m.badge:
            m.badge = ""
            db.add(m)
    audit(db, u, "verify_on" if val else "verify_off", t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.post("/api/admin/users/<pid>/block")
@staff_only
def adm_block(db, u, pid):
    """Blokir permanen (tanpa "hours") atau sementara (jam/hari/minggu dikonversi ke jam di frontend,
    dikirim sebagai "hours"). Buka blokir juga lewat sini (value=false) - sekalian hapus batas waktunya."""
    t, err = target_user(db, u, pid)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    val = bool(d.get("value"))
    hours = d.get("hours")
    set_flag(db, t.player_id, banned=val)
    m = db.get(UserMeta, t.player_id) or UserMeta(player_id=t.player_id)
    if val and hours:
        try:
            hours = max(1, min(int(hours), 24 * 365))
        except (TypeError, ValueError):
            hours = None
        m.banned_until = datetime.utcnow() + timedelta(hours=hours) if hours else None
    else:
        m.banned_until = None
    db.add(m)
    detail = t.full_name + (" (sementara, " + str(hours) + " jam)" if val and hours else " (permanen)" if val else "")
    audit(db, u, "block" if val else "unblock", t.player_id, detail)
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/admin/users/<pid>")
@owner_only
def adm_delete_user(db, u, pid):
    t, err = target_user(db, u, pid)
    if err:
        return err
    audit(db, u, "hapus_akun", t.player_id, t.full_name)
    purge_user(db, t.player_id)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.get("/api/admin/rooms")
@staff_only
def adm_rooms(db, u):
    rooms = db.query(Room).order_by(Room.id.desc()).limit(100).all()
    cnt = {rid: n for rid, n in db.query(RoomMember.room_id, func.count(RoomMember.id)).group_by(RoomMember.room_id)}
    names = {x.player_id: x.full_name for x in db.query(User).filter(User.player_id.in_([r.owner for r in rooms]))}
    return jsonify(rooms=[{"id": r.id, "kind": r.kind, "name": r.name, "owner": names.get(r.owner, r.owner), "count": cnt.get(r.id, 0), "bdg": r.badge or ""} for r in rooms])


@app.delete("/api/admin/rooms/<int:rid>")
@staff_only
def adm_delete_room(db, u, rid):
    if not db.get(Room, rid):
        return jsonify(error="Tidak ditemukan."), 404
    audit(db, u, "hapus_ruang", "R-%d" % rid, db.get(Room, rid).name)
    purge_room(db, rid)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/admin/rooms/<int:rid>/badge")
@staff_only
def adm_room_badge(db, u, rid):
    """Centang grup/saluran: "blue" (resmi) atau "yellow" (pilihan). Beda dari centang akun pengguna."""
    r = db.get(Room, rid)
    if not r:
        return jsonify(error="Tidak ditemukan."), 404
    color = (request.get_json(silent=True) or {}).get("color") or ""
    if color not in ("blue", "yellow", ""):
        return jsonify(error="Warna tidak dikenali."), 400
    r.badge = color
    audit(db, u, "rbadge_" + (color or "off"), "R-%d" % r.id, r.name)
    db.commit()
    return jsonify(ok=True)


@app.get("/api/admin/security")
@security_only
def adm_security(db, u):
    cs, cld = crypto_status(), cld_conf()
    turn = bool(os.getenv("METERED_API_KEY") or os.getenv("TURN_URL"))
    return jsonify(items=[
        {"name": "Kunci sesi (SECRET_KEY)", "ok": SECRET_OK, "note": "terisi" if SECRET_OK else "BELUM diisi atau terlalu pendek"},
        {"name": "Enkripsi pesan di database", "ok": cs == "aktif", "note": cs},
        {"name": "Penyimpanan video (Cloudinary)", "ok": bool(cld), "note": "terhubung" if cld else "belum diisi"},
        {"name": "Server TURN untuk panggilan", "ok": turn, "note": "terhubung" if turn else "belum diisi"},
        {"name": "Owner ditetapkan manual (OWNER_IDS)", "ok": bool(OWNER_IDS), "note": "ya" if OWNER_IDS else "belum, memakai akun pertama"}])


@app.post("/api/admin/users/<pid>/role")
@owner_only
def adm_role(db, u, pid):
    t, err = target_user(db, u, pid)
    if err:
        return err
    on = bool((request.get_json(silent=True) or {}).get("value"))
    cur = db.get(Role, t.player_id)
    if on:
        if cur:
            cur.role = "mod"
        else:
            db.add(Role(player_id=t.player_id, role="mod"))
    elif cur and cur.role == "mod":
        db.delete(cur)
    audit(db, u, "mod_on" if on else "mod_off", t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.post("/api/admin/users/<pid>/cc")
@owner_only
def adm_cc(db, u, pid):
    """Co-Chief: cuma gelar/titel, tidak menambah kewenangan apa pun."""
    t, err = target_user(db, u, pid)
    if err:
        return err
    on = bool((request.get_json(silent=True) or {}).get("value"))
    cur = db.get(Role, t.player_id)
    if on:
        if cur:
            cur.role = "cc"
        else:
            db.add(Role(player_id=t.player_id, role="cc"))
    elif cur and cur.role == "cc":
        db.delete(cur)
    audit(db, u, "cc_on" if on else "cc_off", t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.post("/api/admin/users/<pid>/resmi")
@owner_only
def adm_resmi(db, u, pid):
    """RESMI: title keamanan - buka panel security/maintenance & bisa ban berdurasi, selain hak staff biasa."""
    t, err = target_user(db, u, pid)
    if err:
        return err
    on = bool((request.get_json(silent=True) or {}).get("value"))
    cur = db.get(Role, t.player_id)
    if on:
        if cur:
            cur.role = "resmi"
        else:
            db.add(Role(player_id=t.player_id, role="resmi"))
    elif cur and cur.role == "resmi":
        db.delete(cur)
    audit(db, u, "resmi_on" if on else "resmi_off", t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.post("/api/admin/users/<pid>/badge")
@owner_only
def adm_badge(db, u, pid):
    t, err = target_user(db, u, pid)
    if err:
        return err
    color = (request.get_json(silent=True) or {}).get("color") or ""
    on = bool((request.get_json(silent=True) or {}).get("value"))
    if color not in ("red", "gray", "yellow"):
        return jsonify(error="Warna tidak dikenali."), 400
    m = db.get(UserMeta, t.player_id) or UserMeta(player_id=t.player_id)
    m.badge = color if on else ("" if m.badge == color else m.badge)
    db.add(m)
    if on:  # cuma boleh pegang satu title/centang - kasih warna berarti cabut centang biru (verified) yang lain
        set_flag(db, t.player_id, verified=False)
    audit(db, u, "badge_" + color + ("_on" if on else "_off"), t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.post("/api/admin/users/<pid>/warn")
@staff_only
def adm_warn(db, u, pid):
    t, err = target_user(db, u, pid)
    if err:
        return err
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:300]
    if not text:
        return jsonify(error="Isi peringatan kosong."), 400
    m = db.get(UserMeta, t.player_id) or UserMeta(player_id=t.player_id, warns=0)
    m.warns = (m.warns or 0) + 1
    auto_mute = m.warns > 0 and m.warns % 3 == 0
    if auto_mute:
        m.muted_until = datetime.utcnow() + timedelta(hours=24)
    db.add(m)
    db.add(Message(sender=OFFICIAL, to_id=t.player_id, kind="text",
                    body=enc("Peringatan dari NOVA WAWA: " + text + (" Akun kamu otomatis dibisukan 24 jam karena sudah 3 peringatan." if auto_mute else ""))))
    audit(db, u, "warn", t.player_id, t.full_name + (" (auto-bisu)" if auto_mute else ""))
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True, warns=m.warns, muted=auto_mute)


@app.post("/api/admin/users/<pid>/mute")
@staff_only
def adm_mute(db, u, pid):
    t, err = target_user(db, u, pid)
    if err:
        return err
    mins = int((request.get_json(silent=True) or {}).get("minutes") or 0)
    m = db.get(UserMeta, t.player_id) or UserMeta(player_id=t.player_id)
    m.muted_until = (datetime.utcnow() + timedelta(minutes=mins)) if mins > 0 else None
    db.add(m)
    audit(db, u, "mute_on" if mins > 0 else "mute_off", t.player_id, t.full_name)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.get("/api/admin/audit")
@owner_only
def adm_audit(db, u):
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(80).all()
    ids = list({x.actor for x in rows})
    nm = {x.player_id: x.full_name for x in db.query(User).filter(User.player_id.in_(ids))} if ids else {}
    return jsonify(log=[{"t": iso(x.ts), "actor": x.actor, "actor_name": nm.get(x.actor, x.actor), "action": x.action, "target": x.target, "detail": x.detail or ""} for x in rows])


@app.post("/api/admin/banner")
@owner_only
def adm_banner(db, u):
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:300]
    s_ = db.get(AppSetting, "announce") or AppSetting(key="announce")
    s_.value = text
    db.add(s_)
    audit(db, u, "banner", "", text)
    db.commit()
    _cache["announce"] = text
    return jsonify(announce=text or ANNOUNCE)


@app.post("/api/admin/maint")
@security_only
def adm_maint(db, u):
    d = request.get_json(silent=True) or {}
    on = bool(d.get("on"))
    text = (d.get("text") or "").strip()[:300]
    on_row = db.get(AppSetting, "maint_on") or AppSetting(key="maint_on")
    on_row.value = "1" if on else "0"
    tx_row = db.get(AppSetting, "maint_text") or AppSetting(key="maint_text")
    tx_row.value = text
    db.add_all([on_row, tx_row])
    audit(db, u, "maint_on" if on else "maint_off", "", text)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.get("/api/admin/activity")
@staff_only
def adm_activity(db, u):
    """Jumlah pesan per jam (24 jam) dan per hari (7 hari), buat grafik panel owner."""
    now = datetime.utcnow()
    since_h, since_d = now - timedelta(hours=24), now - timedelta(days=7)
    real_msg = Message.kind == "text"
    hr_counts, day_counts = {}, {}
    for (t,) in db.query(Message.created_at).filter(real_msg, Message.created_at > since_h):
        k = t.replace(minute=0, second=0, microsecond=0)
        hr_counts[k] = hr_counts.get(k, 0) + 1
    for (t,) in db.query(Message.created_at).filter(real_msg, Message.created_at > since_d):
        k = t.replace(hour=0, minute=0, second=0, microsecond=0)
        day_counts[k] = day_counts.get(k, 0) + 1
    return jsonify(hours=[{"t": iso(k), "n": n} for k, n in sorted(hr_counts.items())],
                   days=[{"t": iso(k), "n": n} for k, n in sorted(day_counts.items())])


@app.get("/api/admin/health")
@owner_only
def adm_health(db, u):
    t0 = time.time()
    db.query(func.count(User.id)).scalar()
    ping = int((time.time() - t0) * 1000)
    dbmb = None
    try:
        if DB_URL.startswith("sqlite:///"):
            p = DB_URL.replace("sqlite:///", "", 1)
            dbmb = round(os.path.getsize(p) / 1048576, 1) if os.path.exists(p) else None
    except Exception:
        dbmb = None
    try:
        vn_bytes = db.query(func.coalesce(func.sum(func.length(Media.data)), 0)).filter(Media.provider == "db").scalar() or 0
    except Exception as e:
        db.rollback()  # penting: di Postgres, query gagal bikin transaksi "aborted" - tanpa rollback, SEMUA query berikutnya di request ini ikut gagal
        print("adm_health vn_bytes gagal:", e)
        vn_bytes = 0
    return jsonify(up=int(time.time() - START_TS), ping=ping, dbmb=dbmb, vnmb=round(vn_bytes / 1048576, 2),
                   users=db.query(func.count(User.id)).scalar() or 0,
                   msgs=db.query(func.count(Message.id)).scalar() or 0,
                   media=db.query(func.count(Media.id)).scalar() or 0)


ROLE_KEYS = ("owner", "mod", "cc")
ROLE_LABEL = {"owner": "Pemilik", "mod": "Moderator", "cc": "Co-Chief"}


def role_of(u):
    """Peran yang boleh mengirim pesan ke akun resmi: owner, mod, atau cc. Selain itu kosong."""
    if is_owner(u):
        return "owner"
    if is_mod(u):
        return "mod"
    if is_cc(u):
        return "cc"
    return ""


def get_ident(db):
    s_ = db.get(AppSetting, "ident")
    try:
        d_ = json.loads(s_.value) if s_ and s_.value else {}
    except Exception:
        d_ = {}
    return d_ if isinstance(d_, dict) else {}


@app.get("/api/identity")
@authed
def identity_get(db, u):
    return jsonify(ident=get_ident(db))


@app.post("/api/admin/identity")
@owner_only
def adm_identity(db, u):
    d_ = request.get_json(silent=True) or {}
    role = d_.get("role")
    if role not in ROLE_KEYS:
        return jsonify(error="Peran tidak dikenal."), 400
    name = clean(d_.get("name"), 30) or ROLE_LABEL[role]
    title = clean(d_.get("title"), 40)
    avatar = d_.get("avatar") or ""
    if avatar and not safe_data_url(avatar, 80000):
        return jsonify(error="Foto tidak valid atau terlalu besar."), 400
    data = get_ident(db)
    data[role] = {"name": name, "title": title, "avatar": avatar}
    s_ = db.get(AppSetting, "ident") or AppSetting(key="ident")
    s_.value = json.dumps(data, ensure_ascii=False)
    db.add(s_)
    audit(db, u, "identity", role, name)
    db.commit()
    return jsonify(ident=data)


@app.post("/api/admin/announce")
@staff_only
def adm_announce(db, u):
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:500]
    if not text:
        return jsonify(error="Isi pengumuman kosong."), 400
    pids = [p for (p,) in db.query(User.player_id).filter(User.player_id != OFFICIAL) if p not in _cache["banned"]]
    tag = ("[[role:%s]]" % role_of(u)) if role_of(u) else ""
    db.add_all([Message(sender=OFFICIAL, to_id=p, kind="text", body=enc(tag + text)) for p in pids])
    audit(db, u, "announce", "%d pengguna" % len(pids), text)
    db.commit()
    return jsonify(sent=len(pids))


@app.get("/api/stickers/<sid>")
def sticker_get(sid):
    if not re.fullmatch(r"[0-9a-f]{24}", sid):
        return "", 404
    with Session() as db:
        st = db.get(Sticker, sid)
        data = st.data if st else None
    if not data:
        return "", 404
    head, b64 = data.split(",", 1)
    r = Response(base64.b64decode(b64), mimetype=head[5:head.index(";")])
    r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return r


@app.get("/api/history")
@authed
def history(db, u):
    p, me_id = request.args.get("peer", ""), u.player_id
    purge_expired(db)
    if p.startswith("R-"):
        if not (p[2:].isdigit() and db.query(RoomMember.id).filter_by(room_id=int(p[2:]), player_id=me_id).first()):
            return jsonify(messages=[])
        cond = Message.to_id == p
    else:
        cond = or_((Message.sender == me_id) & (Message.to_id == p),
                   (Message.sender == p) & (Message.to_id == me_id))
    bl = blocked_list(db, me_id)
    blk = [~Message.sender.in_(bl)] if bl else []
    rows = db.query(Message).filter(Message.kind == "text", cond, *blk).order_by(Message.id.desc()).limit(200).all()
    return jsonify(messages=decorate(db, list(reversed(rows)), me_id), disappear=disappear_secs(db, me_id, p) if p else 0)


@app.get("/api/poll")
@authed
def poll(db, u):
    """Long polling: server menunggu (maks ~6 dtk) sampai ada pesan/peristiwa baru atau status "mengetik" berubah.
    Tanpa ?after= hanya mengembalikan id terakhir."""
    touch(db, u.player_id)
    after = request.args.get("after", type=int)
    if after is None:
        return jsonify(events=[], last=db.query(func.max(Message.id)).scalar() or 0, typing=[])
    deadline = time.time() + (6 if request.args.get("wait", type=int) else 0)
    cut = datetime.utcnow() - timedelta(seconds=90)
    known = {x for x in (request.args.get("ty") or "").split(",") if x}
    bl = blocked_list(db, u.player_id)
    blk = [~Message.sender.in_(bl)] if bl else []  # pesan dari pengguna yang kamu blokir tidak diterima
    while True:
        tags = ["R-%d" % m.room_id for m in db.query(RoomMember).filter_by(player_id=u.player_id)]
        rows = (db.query(Message).filter(Message.id > after, or_(
                (Message.to_id == u.player_id) & or_(Message.kind == "text", Message.created_at > cut),
                Message.to_id.in_(tags) & (Message.sender != u.player_id)), *blk)
                .order_by(Message.id).limit(100).all())
        tq = db.query(Typing.player_id).filter(Typing.to_id == u.player_id, Typing.ts > datetime.utcnow() - timedelta(seconds=6))
        ty = sorted(x[0] for x in tq if x[0] not in bl)
        if rows or set(ty) != known or time.time() >= deadline:
            break
        db.rollback()  # lepas koneksi database selama menunggu
        time.sleep(0.4)
    return jsonify(events=decorate(db, rows, u.player_id), last=rows[-1].id if rows else after, typing=ty)


_ice = {"t": 0.0, "v": None}


@app.get("/api/ice")
@authed
def ice(db, u):
    """Daftar server STUN/TURN untuk panggilan. TURN (relay) diisi lewat env METERED_DOMAIN + METERED_API_KEY,
    atau TURN_URL + TURN_USER + TURN_PASS. Tanpa TURN, panggilan antar jaringan seluler sering gagal tersambung."""
    now = time.time()
    if _ice["v"] and now - _ice["t"] < 600:
        return jsonify(iceServers=_ice["v"], turn=any("turn" in str(x.get("urls")) for x in _ice["v"]))
    servers, dom, key = [{"urls": "stun:stun.l.google.com:19302"}], os.getenv("METERED_DOMAIN", "").strip(), os.getenv("METERED_API_KEY", "").strip()
    dom = dom.replace("https://", "").replace("http://", "").strip("/")
    if dom and key:
        try:
            import urllib.parse, urllib.request
            url = "https://%s/api/v1/turn/credentials?apiKey=%s" % (dom, urllib.parse.quote(key))
            with urllib.request.urlopen(url, timeout=4) as r:
                got = json.loads(r.read().decode())
            if isinstance(got, list) and got:
                servers = got
        except Exception as e:
            print("ambil TURN gagal:", e)
    elif os.getenv("TURN_URL"):
        servers.append({"urls": [x.strip() for x in os.getenv("TURN_URL").split(",")],
                        "username": os.getenv("TURN_USER", ""), "credential": os.getenv("TURN_PASS", "")})
    _ice.update(t=now, v=servers)
    return jsonify(iceServers=servers, turn=any("turn" in str(x.get("urls")) for x in servers))


@app.post("/api/profile")
@authed
def profile_post(db, u):
    d = request.get_json(silent=True) or {}
    p = db.get(Profile, u.player_id) or Profile(player_id=u.player_id)
    e = db.get(ProfileExt, u.player_id) or ProfileExt(player_id=u.player_id, public=True, show_seen=True)
    db.add(p)
    db.add(e)
    if "full_name" in d:  # nama tampilan bisa diganti sendiri (1-60 karakter, sama seperti saat daftar)
        nm = (d.get("full_name") or "").strip()
        if not nm or len(nm) > 60:
            return jsonify(error="Nama harus 1 sampai 60 karakter."), 400
        u.full_name = nm
    if "avatar" in d:
        a = d["avatar"] or ""
        p.avatar = a if safe_data_url(a, 150000) else ""
    if "status" in d:
        p.status = (d["status"] or "")[:80]
    if "cover" in d:
        c = d["cover"] or ""
        e.cover = c if safe_data_url(c, 200000) else ""
    if "public" in d:
        e.public = bool(d["public"])
    if "show_seen" in d:
        e.show_seen = bool(d["show_seen"])
    if d.get("msg_vis") in ("all", "contacts"):
        pm = db.get(PrivPref, u.player_id) or PrivPref(player_id=u.player_id, story_vis="all", seen_vis="all", msg_vis="all")
        db.add(pm)
        pm.msg_vis = d["msg_vis"]
    if d.get("story_vis") in ("all", "mutual", "none") or d.get("seen_vis") in ("all", "mutual", "none"):
        pr = db.get(PrivPref, u.player_id) or PrivPref(player_id=u.player_id, story_vis="all", seen_vis="all")
        db.add(pr)
        if d.get("story_vis") in ("all", "mutual", "none"):
            pr.story_vis = d["story_vis"]
        if d.get("seen_vis") in ("all", "mutual", "none"):
            pr.seen_vis = d["seen_vis"]
            e.show_seen = d["seen_vis"] != "none"
    db.commit()
    return jsonify(user=pub(u, prof(db, [u.player_id]), True))


def req_country():
    """Kode negara dari alamat IP, dibaca dari header yang dipasang Vercel (atau Cloudflare). Tanpa izin lokasi, tanpa layanan luar."""
    c = (request.headers.get("x-vercel-ip-country") or request.headers.get("cf-ipcountry") or "").strip().upper()
    return c if re.fullmatch(r"[A-Z]{2}", c) and c not in ("XX", "T1") else ""


def vpn_hint(cc, tz):
    """Petunjuk (bukan bukti): negara dari IP berbeda dengan negara zona waktu perangkat."""
    z = TZ_CC.get(tz or "")
    return bool(cc and z and z != cc)


def record_geo(db, u, tz=""):
    cc, tz = req_country(), re.sub(r"[^A-Za-z0-9_/+-]", "", str(tz or ""))[:40]
    g = db.get(Geo, u.player_id)
    if g and not cc and not tz:
        return g
    if not g:
        g = Geo(player_id=u.player_id, country="", tz="", vpn=False, show_flag=True)
        db.add(g)
    if cc:
        g.country = cc
    if tz:
        g.tz = tz
    g.vpn = vpn_hint(g.country, g.tz)
    g.updated_at = datetime.utcnow()
    db.commit()
    return g


@app.post("/api/geo")
@authed
def geo_post(db, u):
    g = db.get(Geo, u.player_id)
    cc = req_country()
    if g and g.updated_at and (datetime.utcnow() - g.updated_at).total_seconds() < 600 and (not cc or cc == g.country):
        return jsonify(country=g.country or "")
    g = record_geo(db, u, (request.get_json(silent=True) or {}).get("tz"))
    return jsonify(country=g.country or "")


@app.get("/api/admin/geo")
@owner_only
def adm_geo(db, u):
    rows = [(c, n) for c, n in db.query(Geo.country, func.count(Geo.player_id)).group_by(Geo.country) if c]
    total = db.query(func.count(User.id)).filter(User.player_id != OFFICIAL).scalar() or 0
    known = sum(n for _, n in rows)
    vpn = db.query(func.count(Geo.player_id)).filter(Geo.vpn.is_(True)).scalar() or 0
    return jsonify(countries=[{"cc": c, "n": n} for c, n in sorted(rows, key=lambda x: (-x[1], x[0]))], total=total, known=known, unknown=max(0, total - known), vpn=vpn)


def blocked_list(db, pid):
    return [b.target for b in db.query(Block).filter_by(owner=pid)]


def public_url():
    base = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    if base:
        return base
    prod = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
    return ("https://" + prod) if prod else request.host_url.rstrip("/")


def fire(fn, *a, wait=3.0):
    """Jalankan pekerjaan jaringan (email/push) di latar belakang, tunggu sebentar saja supaya respons tetap cepat."""
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    t.join(wait)


def vtoken(u):
    return ser.dumps([u.id, hashlib.sha256(u.email.encode()).hexdigest()[:8]], salt="verify")


def send_verify(u):
    if not mailer.mail_ready():
        return False
    link = "%s/verify.html?t=%s" % (public_url(), vtoken(u))
    fire(mailer.send_mail, u.email, "Verifikasi email NOVA WAWA",
         "Halo %s,\n\nTap tautan ini untuk memverifikasi emailmu (berlaku 3 hari):\n%s\n\nKalau bukan kamu yang mendaftar, abaikan email ini.\n" % (u.full_name, link))
    return True


@app.post("/api/email/verify")
def email_verify():
    tok = (request.get_json(silent=True) or {}).get("token") or ""
    try:
        uid, h = ser.loads(tok, salt="verify", max_age=3 * 86400)
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return jsonify(error="Tautan tidak valid atau sudah kedaluwarsa."), 400
    with Session() as db:
        u = db.get(User, uid)
        if not u or hashlib.sha256(u.email.encode()).hexdigest()[:8] != h:
            return jsonify(error="Tautan tidak valid."), 400
        if not db.get(EmailOk, u.player_id):
            db.add(EmailOk(player_id=u.player_id, at=datetime.utcnow()))
            db.commit()
        return jsonify(ok=True)


@app.post("/api/email/resend")
@authed
def email_resend(db, u):
    if db.get(EmailOk, u.player_id):
        return jsonify(error="Emailmu sudah terverifikasi."), 400
    if not mailer.mail_ready():
        return jsonify(error="Pengiriman email belum diaktifkan oleh owner."), 503
    if not rl(db, "V:" + u.player_id, 3, 3600):
        return jsonify(error="Terlalu sering. Coba lagi nanti."), 429
    send_verify(u)
    return jsonify(ok=True)


@app.post("/api/forgot")
def forgot():
    email, ip = ((request.get_json(silent=True) or {}).get("email") or "").strip().lower()[:120], client_ip()
    if not mailer.mail_ready():
        return jsonify(error="Pemulihan lewat email belum diaktifkan. Hubungi owner NOVA WAWA."), 503
    with Session() as db:
        if too_many(db, "F:ip:" + ip, 6, 3600) or too_many(db, "F:em:" + email, 3, 3600):
            return jsonify(error="Terlalu banyak permintaan. Coba lagi nanti."), 429
        note_hit(db, "F:ip:" + ip)
        note_hit(db, "F:em:" + email)
        u = db.query(User).filter_by(email=email).first()
        if u and u.player_id != OFFICIAL and u.player_id not in flags(db)["banned"]:
            link = "%s/reset.html?t=%s" % (public_url(), ser.dumps([u.id, tokver(u)], salt="reset"))
            fire(mailer.send_mail, u.email, "Atur ulang password NOVA WAWA",
                 "Halo %s,\n\nTap tautan ini untuk membuat password baru (berlaku 1 jam, hanya sekali pakai):\n%s\n\nKalau bukan kamu yang meminta, abaikan email ini. Passwordmu tidak berubah.\n" % (u.full_name, link))
        return jsonify(ok=True)  # jawaban sama untuk email terdaftar maupun tidak (mencegah menebak email)


@app.post("/api/reset")
def reset_password():
    d, ip = request.get_json(silent=True) or {}, client_ip()
    with Session() as db:
        if not rl(db, "X:ip:" + ip, 15, 3600):
            return jsonify(error="Terlalu banyak percobaan. Coba lagi nanti."), 429
        try:
            uid, tv = ser.loads(d.get("token") or "", salt="reset", max_age=3600)
        except (BadSignature, SignatureExpired, TypeError, ValueError):
            return jsonify(error="Tautan tidak valid atau sudah kedaluwarsa. Minta tautan baru."), 400
        u = db.get(User, uid)
        if not u or tokver(u) != tv or u.player_id == OFFICIAL:
            return jsonify(error="Tautan sudah dipakai atau tidak valid. Minta tautan baru."), 400
        new = d.get("password") or ""
        bad = pw_problem(new, u.full_name, u.email)
        if bad:
            return jsonify(error=bad), 400
        u.password_hash = bcrypt.hashpw(new.encode(), bcrypt.gensalt()).decode()
        ch = db.get(PwChange, u.player_id) or PwChange(player_id=u.player_id)
        ch.at = datetime.utcnow()
        db.add(ch)
        if not db.get(EmailOk, u.player_id):  # tautan sampai ke emailnya, berarti email terbukti miliknya
            db.add(EmailOk(player_id=u.player_id, at=datetime.utcnow()))
        db.commit()
        _cache["t"] = 0.0
        return jsonify(ok=True)


def vapid(db):
    if not push.READY:
        return None
    if _cache.get("vapid"):
        return _cache["vapid"]
    row = db.get(AppSetting, "vapid")
    if row and row.value:
        k = json.loads(row.value)
    else:
        pr, pb = push.new_vapid()
        k = {"priv": pr, "pub": pb}
        db.add(AppSetting(key="vapid", value=json.dumps(k)))
        db.commit()
    _cache["vapid"] = k
    return k


def preview(body):
    if STK_RE.match(body or ""):
        return "Stiker"
    mm = MED_RE.match(body or "")
    if mm:
        return {"v": "Video", "a": "Pesan suara"}.get(mm.group(1), "Foto") + (" sekali lihat" if mm.group(2) else "")
    return (body or "")[:120]


def notify(db, u, to, kind, body):
    """Kirim notifikasi push ke penerima yang sedang tidak membuka aplikasi."""
    k = vapid(db)
    if not k:
        return
    if to.startswith("R-") and to[2:].isdigit():
        r = db.get(Room, int(to[2:]))
        if not r:
            return
        targets, title, url = [m.player_id for m in db.query(RoomMember).filter_by(room_id=r.id) if m.player_id != u.player_id], r.name, to
    else:
        targets, title, url = [to], u.full_name, u.player_id
    if kind == "sig":
        try:
            sg = json.loads(body)
        except ValueError:
            return
        if sg.get("type") != "offer":
            return
        text, tag = ("Panggilan video masuk" if (sg.get("data") or {}).get("video") else "Panggilan suara masuk"), "call"
    else:
        text, tag = preview(body), "chat-" + url
        if to.startswith("R-"):
            text = u.full_name + ": " + text
    if not targets:
        return
    blocked = {b.owner for b in db.query(Block).filter(Block.target == u.player_id, Block.owner.in_(targets))}
    cut = datetime.utcnow() - timedelta(seconds=20)
    active = {e.player_id for e in db.query(ProfileExt).filter(ProfileExt.player_id.in_(targets), ProfileExt.last_seen > cut)}
    targets = [t for t in targets if t not in blocked and t not in active]
    if not targets:
        return
    subs = [{"endpoint": x.endpoint, "p256dh": x.p256dh, "auth": x.auth} for x in db.query(PushSub).filter(PushSub.player_id.in_(targets)).limit(200)]
    if not subs:
        return
    payload = {"title": title[:60], "body": text, "url": "/dashboard.html#chat=" + url, "tag": tag}
    subject = os.getenv("VAPID_SUBJECT", "").strip() or public_url()
    dead, threads = [], []

    def work(sub):
        if push.send_push(sub, payload, k["priv"], k["pub"], subject) == "gone":
            dead.append(sub["endpoint"])
    for sub in subs:
        t = threading.Thread(target=work, args=(sub,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(2.5)
    if dead:
        db.query(PushSub).filter(PushSub.endpoint.in_(dead)).delete(synchronize_session=False)
        db.commit()


@app.get("/api/push/key")
@authed
def push_key(db, u):
    k = vapid(db)
    return (jsonify(key=k["pub"]) if k else (jsonify(error="Notifikasi belum didukung server."), 503))


@app.post("/api/push/subscribe")
@authed
def push_subscribe(db, u):
    d = request.get_json(silent=True) or {}
    ep, ks = d.get("endpoint") or "", d.get("keys") or {}
    p256, au = ks.get("p256dh") or "", ks.get("auth") or ""
    if not push.host_ok(ep) or not (80 <= len(p256) <= 100) or not (16 <= len(au) <= 40):
        return jsonify(error="Langganan notifikasi tidak valid."), 400
    row = db.query(PushSub).filter_by(endpoint=ep).first()
    if row:
        row.player_id, row.p256dh, row.auth = u.player_id, p256, au
    else:
        old = db.query(PushSub).filter_by(player_id=u.player_id).order_by(PushSub.id).all()
        for x in old[:max(0, len(old) - 4)]:  # simpan maksimal 5 perangkat
            db.delete(x)
        db.add(PushSub(player_id=u.player_id, endpoint=ep, p256dh=p256, auth=au))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/push/unsubscribe")
@authed
def push_unsubscribe(db, u):
    ep = (request.get_json(silent=True) or {}).get("endpoint") or ""
    db.query(PushSub).filter(PushSub.endpoint == ep, PushSub.player_id == u.player_id).delete(synchronize_session=False)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/push/test")
@authed
def push_test(db, u):
    k = vapid(db)
    subs = [{"endpoint": x.endpoint, "p256dh": x.p256dh, "auth": x.auth} for x in db.query(PushSub).filter_by(player_id=u.player_id)]
    if not k or not subs:
        return jsonify(error="Notifikasi belum aktif di perangkat ini."), 400
    res = [push.send_push(s_, {"title": "NOVA WAWA", "body": "Notifikasi berhasil diaktifkan.", "url": "/dashboard.html", "tag": "test"}, k["priv"], k["pub"], public_url()) for s_ in subs]
    return jsonify(ok="ok" in res, results=res)


REASONS = {"spam", "pelecehan", "penipuan", "tidak_pantas", "lainnya"}


@app.post("/api/reports")
@authed
def report_post(db, u):
    d = request.get_json(silent=True) or {}
    target, reason = str(d.get("target") or "").strip().upper(), d.get("reason")
    if reason not in REASONS or target in (u.player_id, OFFICIAL) or not db.query(User.id).filter_by(player_id=target).first():
        return jsonify(error="Laporan tidak valid."), 400
    if not rl(db, "report:" + u.player_id, 10, 86400):
        return jsonify(error="Batas laporan harian tercapai."), 429
    db.add(Report(reporter=u.player_id, target=target, reason=reason, detail=clean(d.get("detail"), 300)))
    db.commit()
    return jsonify(ok=True)


@app.get("/api/admin/reports")
@staff_only
def adm_reports(db, u):
    st = request.args.get("status") or "baru"
    rows = db.query(Report).filter(Report.status == st).order_by(Report.id.desc()).limit(60).all()
    ids = list({x for r in rows for x in (r.reporter, r.target)})
    names = {x.player_id: x.full_name for x in db.query(User).filter(User.player_id.in_(ids))} if ids else {}
    total = {t: n for t, n in db.query(Report.target, func.count(Report.id)).group_by(Report.target)} if rows else {}
    return jsonify(reports=[{"id": r.id, "reporter": r.reporter, "reporter_name": names.get(r.reporter, r.reporter), "target": r.target,
                             "target_name": names.get(r.target, r.target), "reason": r.reason, "detail": r.detail or "",
                             "t": iso(r.created_at), "count": total.get(r.target, 1), "blocked": r.target in _cache["banned"]} for r in rows])


@app.post("/api/admin/reports/<int:rid>")
@staff_only
def adm_report_set(db, u, rid):
    r = db.get(Report, rid)
    if not r:
        return jsonify(error="Tidak ditemukan."), 404
    r.status = "selesai" if (request.get_json(silent=True) or {}).get("status") == "selesai" else "diabaikan"
    audit(db, u, "laporan_" + r.status, r.target, "laporan #%d" % rid)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/account/delete")
@authed
def account_delete(db, u):
    if is_owner(u):
        return jsonify(error="Akun owner tidak bisa dihapus dari sini."), 400
    if too_many(db, "D:" + u.player_id, 5, 3600):
        return jsonify(error="Terlalu banyak percobaan. Coba lagi nanti."), 429
    try:
        ok = bcrypt.checkpw(((request.get_json(silent=True) or {}).get("password") or "").encode()[:72], u.password_hash.encode())
    except ValueError:
        ok = False
    if not ok:
        note_hit(db, "D:" + u.player_id)
        return jsonify(error="Password salah."), 400
    purge_user(db, u.player_id)
    db.commit()
    _cache["t"] = 0.0
    return jsonify(ok=True)


@app.get("/api/health")
def health():
    with Session() as db:
        db.query(func.count(User.id)).scalar()
    return jsonify(ok=True, t=int(time.time()))


@app.post("/api/messages/<int:mid>/delete")
@authed
def msg_delete(db, u, mid):
    m = db.get(Message, mid)
    if not m or m.kind != "text":
        return jsonify(error="Pesan tidak ditemukan."), 404
    room_owner = False
    if m.to_id.startswith("R-") and m.to_id[2:].isdigit():
        r = db.get(Room, int(m.to_id[2:]))
        room_owner = bool(r and r.owner == u.player_id)
    if m.sender != u.player_id and not room_owner:
        return jsonify(error="Hanya pengirim yang bisa menghapus pesan ini."), 403
    if m.sender == u.player_id and not room_owner and datetime.utcnow() - m.created_at > timedelta(hours=48):
        return jsonify(error="Pesan lebih dari 2 hari tidak bisa dihapus untuk semua orang."), 400
    free_media(db, dec(m.body))
    mt = db.get(MsgMeta, mid) or MsgMeta(msg_id=mid, deleted=False)
    mt.deleted = True
    db.add(mt)
    m.body = ""
    db.query(Reaction).filter(Reaction.msg_id == mid).delete(synchronize_session=False)
    ctl(db, u.player_id, m.to_id, "del", {"id": mid})
    db.commit()
    return jsonify(ok=True)


@app.post("/api/messages/<int:mid>/react")
@authed
def msg_react(db, u, mid):
    emoji = (request.get_json(silent=True) or {}).get("emoji") or ""
    m = db.get(Message, mid)
    if not m or m.kind != "text" or emoji not in RX:
        return jsonify(error="Reaksi tidak valid."), 400
    if not in_conv(db, u.player_id, m):
        return jsonify(error="Tidak bisa bereaksi di sini."), 403
    gone = db.get(MsgMeta, mid)
    if gone and gone.deleted:
        return jsonify(error="Pesan sudah dihapus."), 400
    if not rl(db, "rx:" + u.player_id, 120, 600):
        return jsonify(error="Terlalu cepat."), 429
    cur, now = db.get(Reaction, (mid, u.player_id)), emoji
    if cur and cur.emoji == emoji:
        db.delete(cur)
        now = None
    elif cur:
        cur.emoji = emoji
    else:
        db.add(Reaction(msg_id=mid, player_id=u.player_id, emoji=emoji))
    db.flush()
    counts = rx_counts(db, mid)
    peer = m.to_id if (m.to_id.startswith("R-") or m.sender == u.player_id) else m.sender
    ctl(db, u.player_id, peer, "react", {"id": mid, "emoji": now})
    db.commit()
    return jsonify(counts=counts, mine=now, emoji=now)


@app.post("/api/messages/<int:mid>/edit")
@authed
def msg_edit(db, u, mid):
    body = ((request.get_json(silent=True) or {}).get("body") or "").strip()[:4000]
    if not body:
        return jsonify(error="Pesan tidak boleh kosong."), 400
    m = db.get(Message, mid)
    if not m or m.kind != "text" or m.sender != u.player_id:
        return jsonify(error="Pesan tidak ditemukan."), 404
    mt = db.get(MsgMeta, mid)
    if mt and mt.deleted:
        return jsonify(error="Pesan sudah dihapus."), 400
    if datetime.utcnow() - m.created_at > timedelta(minutes=15):
        return jsonify(error="Pesan lebih dari 15 menit tidak bisa diedit."), 400
    cur = dec(m.body)
    if MED_RE.match(cur) or STK_RE.match(cur) or cur.startswith("[vn:") or cur.startswith("[poll:"):
        return jsonify(error="Media, stiker, atau pesan suara tidak bisa diedit."), 400
    m.body = enc(body)
    if not db.get(MsgEdit, mid):
        db.add(MsgEdit(msg_id=mid))
    ctl(db, u.player_id, m.to_id, "edit", {"id": mid, "body": body})
    db.commit()
    return jsonify(ok=True, body=body)


@app.post("/api/voice")
@authed
def voice_new(db, u):
    if not rl(db, "med:" + u.player_id, 20, 600):
        return jsonify(error="Terlalu banyak unggahan. Tunggu sebentar."), 429
    d = request.get_json(silent=True) or {}
    data = d.get("data") or ""
    if len(data) > 500000 or not AUD_DATA.match(data):
        return jsonify(error="Pesan suara terlalu panjang atau formatnya tidak didukung."), 400
    mid = secrets.token_hex(12)
    db.add(Media(id=mid, owner=u.player_id, kind="audio", provider="db", ref="", caption="",
                 once=False, data=data, dur=n0(d.get("dur")), ready=True))
    db.commit()
    return jsonify(id=mid)


@app.post("/api/typing")
@authed
def typing_set(db, u):
    to = ((request.get_json(silent=True) or {}).get("to") or "").strip().upper()
    if to.startswith("R-") or to in (OFFICIAL, u.player_id) or not db.query(User.id).filter_by(player_id=to).first():
        return jsonify(ok=False)
    row = db.get(Typing, u.player_id) or Typing(player_id=u.player_id)
    row.to_id, row.ts = to, datetime.utcnow()
    db.add(row)
    db.commit()
    return jsonify(ok=True)


@app.get("/api/chatpins")
@authed
def chatpins_get(db, u):
    """Chat yang disematkan pengguna ini sendiri di atas daftar chat (maks 3), punya script.js sebagai #chatpins."""
    return jsonify(pins=[x.key for x in db.query(ChatPref).filter_by(owner=u.player_id)])


@app.post("/api/chatpins")
@authed
def chatpins_set(db, u):
    d = request.get_json(silent=True) or {}
    key = str(d.get("chat") or "").strip().upper()[:16]
    cur = db.get(ChatPref, (u.player_id, key))
    if d.get("value") and not cur:
        if db.query(func.count(ChatPref.key)).filter(ChatPref.owner == u.player_id).scalar() >= 3:
            return jsonify(error="Maksimal 3 chat yang disematkan."), 400
        db.add(ChatPref(owner=u.player_id, key=key))
    elif not d.get("value") and cur:
        db.delete(cur)
    db.commit()
    return jsonify(ok=True)


@app.get("/api/pins")
@authed
def pins_get(db, u):
    """Satu pesan yang disematkan di atas sebuah chat/grup/saluran (beda dari /api/chatpins).
    Aman tanpa pengecekan keanggotaan tambahan: key selalu memuat player_id pemanggil sendiri,
    jadi hanya menyingkap sematan dari percakapan yang memang melibatkan dia."""
    chat = (request.args.get("chat") or "").strip().upper()
    if not chat:
        return jsonify(pin=None)
    row = db.get(ChatPin, disappear_key(u.player_id, chat))
    if not row:
        return jsonify(pin=None)
    m = db.get(Message, row.msg_id)
    mt = m and db.get(MsgMeta, m.id)
    if not m or m.kind != "text" or (mt and mt.deleted):
        return jsonify(pin=None)
    return jsonify(pin={"id": m.id, "sender": m.sender, "body": preview(dec(m.body))})


@app.post("/api/pins")
@authed
def pins_set(db, u):
    d = request.get_json(silent=True) or {}
    chat = str(d.get("chat") or "").strip().upper()[:16]
    key = disappear_key(u.player_id, chat)
    room_owner = False
    if chat.startswith("R-") and chat[2:].isdigit():
        r = db.get(Room, int(chat[2:]))
        if not r or not db.query(RoomMember.id).filter_by(room_id=r.id, player_id=u.player_id).first():
            return jsonify(error="Tidak ditemukan."), 404
        room_owner = r.owner == u.player_id
    elif not chat or chat == OFFICIAL or not db.query(User.id).filter_by(player_id=chat).first():
        return jsonify(error="Tidak ditemukan."), 404
    mid = d.get("message_id")
    cur = db.get(ChatPin, key)
    if mid is None:
        if cur:
            if chat.startswith("R-") and not room_owner:
                return jsonify(error="Hanya pemilik saluran/grup yang bisa melepas sematan."), 403
            db.delete(cur)
    else:
        if not str(mid).lstrip("-").isdigit():
            return jsonify(error="Pesan tidak valid."), 400
        mid = int(mid)
        m = db.get(Message, mid)
        same = m and m.kind == "text" and (m.to_id == chat if chat.startswith("R-") else
               ((m.sender == u.player_id and m.to_id == chat) or (m.sender == chat and m.to_id == u.player_id)))
        if not same:
            return jsonify(error="Pesan tidak ditemukan."), 404
        if chat.startswith("R-") and not room_owner:
            return jsonify(error="Hanya pemilik saluran/grup yang bisa menyematkan pesan."), 403
        if cur:
            cur.msg_id, cur.by, cur.at = mid, u.player_id, datetime.utcnow()
        else:
            db.add(ChatPin(key=key, msg_id=mid, by=u.player_id, at=datetime.utcnow()))
    ctl(db, u.player_id, chat, "pin", {})
    db.commit()
    return jsonify(ok=True)


@app.post("/api/disappear")
@authed
def disappear_set(db, u):
    d = request.get_json(silent=True) or {}
    key, secs = str(d.get("key") or "").strip().upper(), d.get("secs")
    if secs not in (0, 86400, 604800):
        return jsonify(error="Pilihan waktu tidak valid."), 400
    if key.startswith("R-") and key[2:].isdigit():
        r = db.get(Room, int(key[2:]))
        if not r or r.owner != u.player_id:
            return jsonify(error="Hanya pemilik yang bisa mengatur ini."), 403
        conv, notify_to = key, key
    elif key not in (OFFICIAL, u.player_id) and db.query(User.id).filter_by(player_id=key).first():
        conv, notify_to = disappear_key(u.player_id, key), key
    else:
        return jsonify(error="Percakapan tidak valid."), 400
    row = db.get(Disappear, conv) or Disappear(key=conv)
    row.secs = secs
    db.add(row)
    ctl(db, u.player_id, notify_to, "dis", {"key": key if key.startswith("R-") else u.player_id, "secs": secs})
    db.commit()
    return jsonify(ok=True, secs=secs)


def own_room(db, u, rid, allow_staff=False, allow_admin=False):
    r = db.get(Room, rid)
    if not r:
        return None, (jsonify(error="Tidak ditemukan."), 404)
    if r.owner == u.player_id or (allow_staff and is_staff(u)):
        return r, None
    if allow_admin and db.query(RoomMember.id).filter_by(room_id=rid, player_id=u.player_id, room_admin=True).first():
        return r, None
    msg = "Hanya pemilik atau admin yang bisa melakukan ini." if allow_admin else "Hanya pemilik yang bisa melakukan ini."
    return None, (jsonify(error=msg), 403)


@app.get("/api/rooms/<int:rid>/members")
@authed
def room_members(db, u, rid):
    r = db.get(Room, rid)
    staff = r and is_staff(u)  # mod/owner boleh lihat & kelola anggota grup/saluran mana pun, bukan cuma yang dia ikuti
    if not r or not (staff or db.query(RoomMember.id).filter_by(room_id=rid, player_id=u.player_id).first()):
        return jsonify(error="Tidak ditemukan."), 404
    if r.kind == "channel" and r.owner != u.player_id and not staff:
        return jsonify(members=[], count=db.query(func.count(RoomMember.id)).filter(RoomMember.room_id == rid).scalar())
    ids = [m.player_id for m in db.query(RoomMember).filter_by(room_id=rid)]
    nm = {x.player_id: x.full_name for x in db.query(User).filter(User.player_id.in_(ids))}
    adm = {m.player_id for m in db.query(RoomMember).filter_by(room_id=rid, room_admin=True)}
    return jsonify(members=[{"player_id": i, "full_name": nm.get(i, i), "owner": i == r.owner, "room_admin": i in adm} for i in ids], count=len(ids))


@app.post("/api/rooms/<int:rid>/leave")
@authed
def room_leave(db, u, rid):
    r = db.get(Room, rid)
    if not r:
        return jsonify(error="Tidak ditemukan."), 404
    if r.owner == u.player_id:
        return jsonify(error="Pemilik tidak bisa keluar. Hapus grup/saluran kalau ingin menutupnya."), 400
    db.query(RoomMember).filter(RoomMember.room_id == rid, RoomMember.player_id == u.player_id).delete(synchronize_session=False)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/rooms/<int:rid>/kick")
@authed
def room_kick(db, u, rid):
    r, err = own_room(db, u, rid, allow_staff=True, allow_admin=True)  # mod boleh kick anggota dari grup/saluran mana pun, bukan cuma pemilik grup itu
    if err:
        return err
    pid = str((request.get_json(silent=True) or {}).get("player_id") or "").strip().upper()
    if pid == r.owner:
        return jsonify(error="Pemilik tidak bisa dikeluarkan."), 400
    if r.owner != u.player_id and db.query(RoomMember.id).filter_by(room_id=rid, player_id=pid, room_admin=True).first():
        return jsonify(error="Admin hanya bisa dikeluarkan oleh pemilik."), 403
    db.query(RoomMember).filter(RoomMember.room_id == rid, RoomMember.player_id == pid).delete(synchronize_session=False)
    if r.owner != u.player_id:
        audit(db, u, "kick_member", pid, "dari grup/saluran #%d (%s)" % (rid, r.name))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/rooms/<int:rid>/add")
@app.post("/api/rooms/<int:rid>/members")
@authed
def room_add(db, u, rid):
    r, err = own_room(db, u, rid, allow_admin=True)
    if err:
        return err
    if r.kind != "group":
        return jsonify(error="Anggota saluran bergabung sendiri."), 400
    _jd = request.get_json(silent=True) or {}
    raw = _jd.get("add") or _jd.get("members") or []
    want = {str(x).strip().upper() for x in raw if isinstance(x, (str, int))} if isinstance(raw, list) else set()
    have = {m.player_id for m in db.query(RoomMember).filter_by(room_id=rid)}
    found = {x.player_id for x in db.query(User).filter(User.player_id.in_(list(want)))} if want else set()
    nope = {b.owner for b in db.query(Block).filter(Block.target == u.player_id, Block.owner.in_(list(found)))} if found else set()
    new = found - have - nope - {OFFICIAL} - child_ids(db, found)
    if len(have) + len(new) > 256:
        return jsonify(error="Anggota maksimal 256 orang."), 400
    for p in new:
        db.add(RoomMember(room_id=rid, player_id=p))
    db.commit()
    return jsonify(added=len(new))


@app.post("/api/rooms/<int:rid>/admin")
@authed
def room_admin_set(db, u, rid):
    r, err = own_room(db, u, rid)  # hanya pemilik yang bisa mengangkat dan mencabut admin
    if err:
        return err
    d_ = request.get_json(silent=True) or {}
    pid = str(d_.get("player_id") or "").strip().upper()
    val = bool(d_.get("value"))
    if pid == r.owner:
        return jsonify(error="Pemilik selalu admin."), 400
    m = db.query(RoomMember).filter_by(room_id=rid, player_id=pid).first()
    if not m:
        return jsonify(error="Dia belum jadi anggota."), 400
    m.room_admin = val
    audit(db, u, "jadi_admin" if val else "cabut_admin", pid, "di grup/saluran #%d (%s)" % (rid, r.name))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/rooms/<int:rid>/rename")
@authed
def room_rename(db, u, rid):
    r, err = own_room(db, u, rid, allow_admin=True)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    name = clean(d.get("name"), 60)
    if not name:
        return jsonify(error="Nama wajib diisi."), 400
    r.name = name
    if "about" in d:
        r.about = clean(d.get("about"), 200)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/rooms/<int:rid>/edit")
@authed
def room_edit(db, u, rid):
    """Dipakai web untuk ganti nama, deskripsi, dan foto grup/saluran. Hanya pemilik. Field yang tidak dikirim tidak diubah."""
    r, err = own_room(db, u, rid, allow_admin=True)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    if "name" in d:
        name = clean(d.get("name"), 60)
        if not name:
            return jsonify(error="Nama wajib diisi."), 400
        r.name = name
    if "about" in d:
        r.about = clean(d.get("about"), 200)
    if "avatar" in d:
        a = d.get("avatar") or ""
        if a and not safe_data_url(a, 100000):
            return jsonify(error="Gambar tidak valid atau terlalu besar."), 400
        x = db.get(RoomExt, rid) or RoomExt(room_id=rid)
        x.avatar = a
        db.add(x)
    db.commit()
    return jsonify(ok=True)


@app.post("/api/rooms/<int:rid>/avatar")
@authed
def room_avatar(db, u, rid):
    r, err = own_room(db, u, rid, allow_admin=True)
    if err:
        return err
    a = (request.get_json(silent=True) or {}).get("data") or ""
    if a and not safe_data_url(a, 40000):
        return jsonify(error="Gambar tidak valid atau terlalu besar."), 400
    x = db.get(RoomExt, rid) or RoomExt(room_id=rid)
    x.avatar = a
    db.add(x)
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/rooms/<int:rid>")
@authed
def room_delete(db, u, rid):
    r, err = own_room(db, u, rid)
    if err:
        return err
    purge_room(db, rid)
    db.commit()
    return jsonify(ok=True)


@app.get("/api/blocks")
@authed
def blocks_get(db, u):
    ids = blocked_list(db, u.player_id)
    names = {x.player_id: x.full_name for x in db.query(User).filter(User.player_id.in_(ids))} if ids else {}
    return jsonify(blocks=[{"player_id": i, "full_name": names.get(i, i)} for i in ids])


@app.post("/api/blocks/<pid>")
@authed
def blocks_set(db, u, pid):
    pid = pid.strip().upper()
    if pid == OFFICIAL or pid == u.player_id or not db.query(User.id).filter_by(player_id=pid).first():
        return jsonify(error="Pengguna ini tidak bisa diblokir."), 400
    on, cur = bool((request.get_json(silent=True) or {}).get("value")), db.get(Block, (u.player_id, pid))
    if on and not cur:
        db.add(Block(owner=u.player_id, target=pid))
    elif not on and cur:
        db.delete(cur)
    db.commit()
    return jsonify(ok=True)


@app.get("/api/presence")
@authed
def presence(db, u):
    """Status online / terakhir dilihat teman yang tersimpan (hanya yang mengizinkan)."""
    ids = [c.contact_pid for c in db.query(Contact).filter_by(owner=u.player_id)]
    now, out = datetime.utcnow(), {}
    mu = {(c.owner, c.contact_pid) for c in db.query(Contact).filter(Contact.contact_pid == u.player_id, Contact.owner.in_(ids))} if ids else set()
    for pid, d in prof(db, ids).items():
        if d["last_seen"] and vis_ok(d["seen_vis"], pid, u.player_id, mu):
            out[pid] = {"online": (now - d["last_seen"]).total_seconds() < ONLINE_SEC,
                        "seen": d["last_seen"].isoformat() + "Z"}
    return jsonify(presence=out, announce=_cache["announce"] or ANNOUNCE)


@app.get("/api/chats")
@authed
def chats(db, u):
    """Pesan terakhir tiap percakapan, untuk daftar chat."""
    me_id = u.player_id
    tags = ["R-%d" % m.room_id for m in db.query(RoomMember).filter_by(player_id=me_id)]
    bl = blocked_list(db, me_id)
    blk = [~Message.sender.in_(bl)] if bl else []
    purge_expired(db)
    rows = (db.query(Message).filter(Message.kind == "text", or_(
            Message.sender == me_id, Message.to_id == me_id, Message.to_id.in_(tags)), *blk)
            .order_by(Message.id.desc()).limit(400).all())
    gone = {x.msg_id for x in db.query(MsgMeta).filter(MsgMeta.msg_id.in_([m.id for m in rows]), MsgMeta.deleted.is_(True))} if rows else set()
    seen, out = set(), []
    for m in rows:
        key = m.to_id if (m.to_id.startswith("R-") or m.sender == me_id) else m.sender
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "body": "Pesan dihapus" if m.id in gone else dec(m.body)[:120], "t": m.created_at.isoformat() + "Z", "mine": m.sender == me_id})
    return jsonify(chats=out)


@app.get("/api/stories")
@authed
def stories_get(db, u):
    mine = [c.contact_pid for c in db.query(Contact).filter_by(owner=u.player_id)]
    pv, mu = prof(db, mine), {(c.owner, c.contact_pid) for c in db.query(Contact).filter(Contact.contact_pid == u.player_id, Contact.owner.in_(mine))} if mine else set()
    ids = [u.player_id] + [p for p in mine if vis_ok(pv[p]["story_vis"], p, u.player_id, mu)]
    kid = child_ids(db, ids)  # status hanya terlihat dari akun seumuran
    ids = [p for p in ids if p == u.player_id or (p in kid) == is_child(u)]
    cut = datetime.utcnow() - timedelta(hours=24)
    if rl(db, "story-purge", 1, 600):  # story yang sudah lewat 24 jam dihapus dari database (paling sering sekali per 10 menit)
        db.query(Story).filter(Story.created_at <= cut).delete(synchronize_session=False)
        db.commit()
    rows = db.query(Story).filter(Story.owner.in_(ids), Story.created_at > cut).order_by(Story.id).all()
    return jsonify(stories=[{"id": s.id, "owner": s.owner, "kind": s.kind, "body": s.body,
                             "t": s.created_at.isoformat() + "Z"} for s in rows])


@app.post("/api/stories")
@authed
def stories_post(db, u):
    if is_child(u):
        return jsonify(error="Akun anak tidak bisa membuat status."), 403
    d = request.get_json(silent=True) or {}
    kind, body = (d.get("kind") if d.get("kind") in ("img", "vid") else "text"), d.get("body") or ""
    if not body or (kind == "text" and len(body) > 300) or \
            (kind == "img" and not safe_data_url(body, 200000)):
        return jsonify(error="Story tidak valid atau terlalu besar."), 400
    if kind == "vid":
        mm = MED_RE.match(body)
        med = mm and db.get(Media, mm.group(3))
        if not med or med.owner != u.player_id or not med.ready or med.sent or med.kind != "video" or med.once:
            return jsonify(error="Video tidak valid."), 400
        med.sent = True
    db.add(Story(owner=u.player_id, kind=kind, body=body))
    db.commit()
    return jsonify(ok=True), 201


@app.get("/api/rooms")
@authed
def rooms_get(db, u):
    mine = {m.room_id for m in db.query(RoomMember).filter_by(player_id=u.player_id)}
    cnt = dict(db.query(RoomMember.room_id, func.count(RoomMember.id)).group_by(RoomMember.room_id).all())
    av = {x.room_id: x.avatar for x in db.query(RoomExt).filter(RoomExt.room_id.in_(list(mine)))} if mine else {}
    madm = {m.room_id for m in db.query(RoomMember).filter_by(player_id=u.player_id, room_admin=True)}
    return jsonify(rooms=[{"id": r.id, "kind": r.kind, "name": r.name, "about": r.about, "owner": r.owner,
                           "count": cnt.get(r.id, 0), "joined": r.id in mine, "avatar": av.get(r.id, ""), "bdg": r.badge or "", "admin": r.id in madm}
                          for r in db.query(Room).order_by(Room.id.desc()) if r.kind == "channel" or r.id in mine])


def clean(t, n):
    return re.sub(r"[\x00-\x1f\x7f]", "", (t or "")).strip()[:n]


@app.post("/api/rooms")
@authed
def rooms_post(db, u):
    if is_child(u):
        return jsonify(error="Akun anak tidak bisa membuat grup atau saluran."), 403
    d = request.get_json(silent=True) or {}
    kind, name = ("channel" if d.get("kind") == "channel" else "group"), clean(d.get("name"), 60)
    if not name:
        return jsonify(error="Nama wajib diisi."), 400
    if not rl(db, "room:" + u.player_id, 10, 3600):
        return jsonify(error="Terlalu banyak membuat grup/saluran. Coba lagi nanti."), 429
    if db.query(func.count(Room.id)).filter(Room.owner == u.player_id).scalar() >= 30:
        return jsonify(error="Batas 30 grup/saluran per akun tercapai."), 400
    raw = d.get("members") or []
    if not isinstance(raw, list) or len(raw) > 255:
        return jsonify(error="Anggota maksimal 255 orang."), 400
    r = Room(kind=kind, name=name, about=clean(d.get("about"), 200), owner=u.player_id)
    db.add(r)
    db.flush()
    ids = {u.player_id}
    if kind == "group":
        want = {str(x).strip().upper() for x in raw if isinstance(x, (str, int))}
        found = {x.player_id for x in db.query(User).filter(User.player_id.in_(list(want)))} if want else set()
        nope = {b.owner for b in db.query(Block).filter(Block.target == u.player_id, Block.owner.in_(list(found)))} if found else set()
        ids |= (found - nope - {OFFICIAL} - child_ids(db, found))  # yang memblokirmu dan akun anak tidak ikut ditambahkan
    for p in ids:
        db.add(RoomMember(room_id=r.id, player_id=p))
    db.commit()
    return jsonify(id=r.id), 201


@app.post("/api/rooms/<int:rid>/join")
@authed
def rooms_join(db, u, rid):
    if is_child(u):
        return jsonify(error="Akun anak tidak bisa bergabung ke saluran."), 403
    if not rl(db, "join:" + u.player_id, 40, 3600):
        return jsonify(error="Terlalu banyak. Coba lagi nanti."), 429
    r = db.get(Room, rid)
    if not r or r.kind != "channel":
        return jsonify(error="Saluran tidak ditemukan."), 404
    if not db.query(RoomMember.id).filter_by(room_id=rid, player_id=u.player_id).first():
        db.add(RoomMember(room_id=rid, player_id=u.player_id))
        db.commit()
    return jsonify(ok=True)


@app.get("/api/calls")
@authed
def calls(db, u):
    me_id = u.player_id
    rows = db.query(Call).filter(or_(Call.caller == me_id, Call.callee == me_id)).order_by(Call.id.desc()).limit(50).all()
    return jsonify(calls=[{"peer": c.callee if c.caller == me_id else c.caller, "out": c.caller == me_id,
                           "video": bool(c.video), "status": c.status,
                           "t": c.created_at.isoformat() + "Z"} for c in rows])


# ---------- tema pribadi per akun (latar foto/video + animasi) ----------
TH_ID = re.compile(r"^[a-z]{2,12}$")
TH_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
TH_FONTS = {"", "sans", "serif", "round"}
TH_ANIMS = {"none", "fade", "pop", "slide", "float"}
TH_MAX = {"image": 5 * 1024 * 1024, "video": 10 * 1024 * 1024}
TH_FORMATS = {"image": {"jpg", "jpeg", "png", "webp", "gif"}, "video": {"mp4", "webm", "mov"}}
TH_VIDEO_SEC = 15


def _th_int(v, lo, hi, dflt):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return dflt


def _th_opt(v, lo, hi):
    """Angka opsional: None kalau kosong (artinya pakai standar)."""
    if v is None or v == "":
        return None
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return None


def _th_pid_ok(public_id, pid):
    return bool(re.fullmatch(r"nova/theme/%s/[0-9a-f]{24}" % re.escape(pid), str(public_id or "")))


def cld_check_asset(public_id, kind):
    """Info berkas dari Cloudinary (ukuran, format, durasi). Mengembalikan (info, None) atau (None, pesan)."""
    cfg = cld_conf()
    if not cfg:
        return None, "Upload latar belum diatur di server."
    try:
        import base64, urllib.parse, urllib.request
        url = "https://api.cloudinary.com/v1_1/%s/resources/%s/upload/%s" % (cfg[0], kind, urllib.parse.quote(public_id, safe="/"))
        auth = base64.b64encode(("%s:%s" % (cfg[1], cfg[2])).encode()).decode()
        req = urllib.request.Request(url, headers={"Authorization": "Basic " + auth})
        return json.loads(urllib.request.urlopen(req, timeout=8).read()), None
    except Exception as e:
        print("cek berkas latar gagal:", e)
        return None, "Berkas latar tidak ditemukan. Coba unggah lagi."


def cld_destroy_pid(public_id, kind):
    cfg = cld_conf()
    if not cfg or kind not in ("image", "video") or not public_id:
        return
    try:
        import urllib.parse, urllib.request
        params = {"invalidate": "true", "public_id": public_id, "timestamp": str(int(time.time()))}
        data = urllib.parse.urlencode({**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])}).encode()
        urllib.request.urlopen("https://api.cloudinary.com/v1_1/%s/%s/destroy" % (cfg[0], kind), data=data, timeout=6).read()
    except Exception as e:
        print("hapus latar gagal:", e)


@app.get("/api/theme")
@authed
def theme_get(db, u):
    s = db.get(AppSetting, "th:" + u.player_id)
    return jsonify(theme=json.loads(s.value) if s and s.value else None)


@app.post("/api/theme/sign")
@authed
def theme_sign(db, u):
    kind = (request.get_json(silent=True) or {}).get("kind")
    if kind not in ("image", "video"):
        return jsonify(error="Jenis berkas tidak valid."), 400
    cfg = cld_conf()
    if not cfg:
        return jsonify(error="Upload latar belum diatur di server."), 503
    if not rl(db, "thsign:" + u.player_id, 20, 3600):
        return jsonify(error="Terlalu sering mengunggah. Coba lagi nanti."), 429
    public_id = "nova/theme/%s/%s" % (u.player_id, secrets.token_hex(12))
    params = {"public_id": public_id, "timestamp": str(int(time.time()))}
    return jsonify(kind=kind, public_id=public_id,
                   upload_url="https://api.cloudinary.com/v1_1/%s/%s/upload" % (cfg[0], kind),
                   fields={**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])})


@app.post("/api/theme")
@authed
def theme_set(db, u):
    d = request.get_json(silent=True) or {}
    key = "th:" + u.player_id
    old = db.get(AppSetting, key)
    old_bg = ((json.loads(old.value) if old and old.value else {}).get("bg")) or {}
    t = {}
    preset = str(d.get("preset") or "neon")
    if not TH_ID.match(preset):
        return jsonify(error="Tema tidak valid."), 400
    t["preset"] = preset
    for k in ("acc", "acc2", "ink"):
        v = d.get(k) or ""
        if v and not (isinstance(v, str) and TH_HEX.match(v)):
            return jsonify(error="Warna tidak valid."), 400
        t[k] = v
    font = d.get("font") or ""
    if font not in TH_FONTS:
        return jsonify(error="Font tidak valid."), 400
    t["font"] = font
    an = d.get("anim") if isinstance(d.get("anim"), dict) else {}
    t["anim"] = {"anim": an.get("anim") if an.get("anim") in TH_ANIMS else "none",
                 "speed": _th_int(an.get("speed", 100), 50, 200, 100)}
    it = d.get("item") if isinstance(d.get("item"), dict) else {}
    bgc = it.get("bg") if isinstance(it.get("bg"), str) else ""
    bdc = it.get("bdc") if isinstance(it.get("bdc"), str) else ""
    if (bgc and not TH_HEX.match(bgc)) or (bdc and not TH_HEX.match(bdc)):
        return jsonify(error="Warna kartu atau garis tidak valid."), 400
    t["item"] = {"bg": bgc, "bdc": bdc, "r": _th_opt(it.get("r"), 0, 28),
                 "bw": _th_opt(it.get("bw"), 0, 3), "sh": _th_opt(it.get("sh"), 0, 100)}
    bg = d.get("bg") if isinstance(d.get("bg"), dict) else {}
    btype = bg.get("type", "none")
    if btype not in ("none", "image", "video"):
        return jsonify(error="Jenis latar tidak valid."), 400
    if btype == "none":
        t["bg"] = {"type": "none", "url": "", "public_id": "", "opacity": 100, "blur": 0}
    else:
        pid_ = str(bg.get("public_id") or "")
        if not _th_pid_ok(pid_, u.player_id):
            return jsonify(error="Berkas latar tidak valid."), 400
        if old_bg.get("public_id") == pid_ and old_bg.get("type") == btype and old_bg.get("url"):
            url = old_bg["url"]
        else:
            info, err = cld_check_asset(pid_, btype)
            if err:
                return jsonify(error=err), 400
            too_big = int(info.get("bytes") or 0) > TH_MAX[btype]
            bad_fmt = str(info.get("format") or "").lower() not in TH_FORMATS[btype]
            too_long = btype == "video" and float(info.get("duration") or 0) > TH_VIDEO_SEC + 0.5
            if too_big or bad_fmt or too_long:
                cld_destroy_pid(pid_, btype)
                msg = "Video maksimal 15 detik." if too_long else "Berkas terlalu besar atau formatnya tidak didukung."
                return jsonify(error=msg), 400
            url = str(info.get("secure_url") or "")
            if not url.startswith("https://res.cloudinary.com/"):
                return jsonify(error="Berkas latar tidak valid."), 400
        t["bg"] = {"type": btype, "url": url, "public_id": pid_,
                   "opacity": _th_int(bg.get("opacity", 100), 10, 100, 100),
                   "blur": _th_int(bg.get("blur", 0), 0, 20, 0)}
    s = old or AppSetting(key=key)
    s.value = json.dumps(t)
    db.add(s)
    db.commit()
    new_pid = t["bg"].get("public_id", "")
    if old_bg.get("public_id") and old_bg.get("public_id") != new_pid:
        cld_destroy_pid(old_bg["public_id"], old_bg.get("type"))
    return jsonify(theme=t)


@app.post("/api/theme/discard")
@authed
def theme_discard(db, u):
    d = request.get_json(silent=True) or {}
    pid_, kind = str(d.get("public_id") or ""), d.get("kind")
    if not _th_pid_ok(pid_, u.player_id) or kind not in ("image", "video"):
        return jsonify(ok=True)
    s = db.get(AppSetting, "th:" + u.player_id)
    saved = ((json.loads(s.value) if s and s.value else {}).get("bg")) or {}
    if saved.get("public_id") != pid_:
        cld_destroy_pid(pid_, kind)
    return jsonify(ok=True)


# ---------- musik: lagu sendiri, diputar di dashboard (bisa dihidupkan/dimatikan) ----------
MUSIC_MAX = 30           # jumlah lagu per akun
MUSIC_MB = 12             # ukuran maksimal per lagu
MUSIC_EXT = {"mp3", "m4a", "aac", "ogg", "wav"}


def _mu_on(db, pid):
    s = db.get(AppSetting, "mu:" + pid)
    return not (s and s.value == "0")


@app.get("/api/music")
@authed
def music_get(db, u):
    rows = db.query(Track).filter_by(owner=u.player_id).order_by(Track.id).all()
    return jsonify(on=_mu_on(db, u.player_id), max=MUSIC_MAX, mb=MUSIC_MB,
                   tracks=[{"id": t.id, "title": t.title, "url": t.url, "dur": t.dur or 0} for t in rows])


@app.post("/api/music/toggle")
@authed
def music_toggle(db, u):
    on = bool((request.get_json(silent=True) or {}).get("on"))
    key = "mu:" + u.player_id
    s = db.get(AppSetting, key) or AppSetting(key=key)
    s.value = "1" if on else "0"
    db.add(s)
    db.commit()
    return jsonify(on=on)


@app.post("/api/music/sign")
@authed
def music_sign(db, u):
    cfg = cld_conf()
    if not cfg:
        return jsonify(error="Unggah lagu belum diatur di server."), 503
    if db.query(Track).filter_by(owner=u.player_id).count() >= MUSIC_MAX:
        return jsonify(error="Lagu sudah penuh (maks %d). Hapus dulu sebagian." % MUSIC_MAX), 400
    if not rl(db, "musign:" + u.player_id, 200, 3600):
        return jsonify(error="Terlalu sering mengunggah. Coba lagi nanti."), 429
    public_id = "nova/music/%s/%s" % (u.player_id, secrets.token_hex(12))
    params = {"public_id": public_id, "timestamp": str(int(time.time()))}
    return jsonify(public_id=public_id, upload_url="https://api.cloudinary.com/v1_1/%s/video/upload" % cfg[0],
                   fields={**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])})


@app.post("/api/music")
@authed
def music_add(db, u):
    d = request.get_json(silent=True) or {}
    pid_ = str(d.get("public_id") or "")
    if not re.fullmatch(r"nova/music/%s/[0-9a-f]{24}" % re.escape(u.player_id), pid_):
        return jsonify(error="Berkas lagu tidak valid."), 400
    if db.query(Track).filter_by(owner=u.player_id).count() >= MUSIC_MAX:
        cld_destroy_pid(pid_, "video")
        return jsonify(error="Lagu sudah penuh (maks %d)." % MUSIC_MAX), 400
    info, err = cld_check_asset(pid_, "video")
    if err:
        return jsonify(error=err), 400
    fmt = str(info.get("format") or "").lower()
    size = int(info.get("bytes") or 0)
    dur = float(info.get("duration") or 0)
    url = str(info.get("secure_url") or "")
    if (fmt not in MUSIC_EXT or size > MUSIC_MB * 1024 * 1024
            or not url.startswith("https://res.cloudinary.com/")):
        cld_destroy_pid(pid_, "video")
        return jsonify(error="Lagu harus MP3/M4A/AAC/OGG/WAV, maks %d MB." % MUSIC_MB), 400
    title = " ".join(str(d.get("title") or "").split())[:80] or "Lagu"
    t = Track(owner=u.player_id, title=title, public_id=pid_, url=url, dur=int(dur), size=size, created_at=datetime.utcnow())
    db.add(t)
    db.commit()
    return jsonify(ok=True, id=t.id)


@app.post("/api/music/delete")
@authed
def music_delete(db, u):
    tid = (request.get_json(silent=True) or {}).get("id")
    t = db.get(Track, tid) if isinstance(tid, int) else None
    if not t or t.owner != u.player_id:
        return jsonify(error="Lagu tidak ditemukan."), 404
    pid_ = t.public_id
    db.delete(t)
    db.commit()
    cld_destroy_pid(pid_, "video")
    return jsonify(ok=True)


# ---------- perpustakaan lagu bebas hak cipta (ditambah pemilik, bisa diputar semua pengguna) ----------
LIB_MAX = 200
LIB_LICENSES = ["CC0 1.0", "CC BY 4.0", "CC BY-SA 4.0", "CC BY-NC 4.0", "CC BY-NC-SA 4.0", "Public Domain"]


@app.get("/api/library")
@authed
def library_get(db, u):
    rows = db.query(LibTrack).order_by(LibTrack.id.desc()).all()
    return jsonify(owner=is_owner(u), max=LIB_MAX, licenses=LIB_LICENSES,
                   tracks=[{"id": t.id, "title": t.title, "artist": t.artist, "license": t.license,
                            "source": t.source, "url": t.url, "dur": t.dur or 0} for t in rows])


@app.post("/api/library/sign")
@authed
def library_sign(db, u):
    if not is_owner(u):
        return jsonify(error="Hanya pemilik yang bisa menambah lagu ke perpustakaan."), 403
    cfg = cld_conf()
    if not cfg:
        return jsonify(error="Unggah lagu belum diatur di server."), 503
    if db.query(LibTrack).count() >= LIB_MAX:
        return jsonify(error="Perpustakaan sudah penuh (maks %d)." % LIB_MAX), 400
    public_id = "nova/lib/%s" % secrets.token_hex(12)
    params = {"public_id": public_id, "timestamp": str(int(time.time()))}
    return jsonify(public_id=public_id, upload_url="https://api.cloudinary.com/v1_1/%s/video/upload" % cfg[0],
                   fields={**params, "api_key": cfg[1], "signature": cld_sign(params, cfg[2])})


@app.post("/api/library")
@authed
def library_add(db, u):
    if not is_owner(u):
        return jsonify(error="Hanya pemilik yang bisa menambah lagu ke perpustakaan."), 403
    d = request.get_json(silent=True) or {}
    pid_ = str(d.get("public_id") or "")
    if not re.fullmatch(r"nova/lib/[0-9a-f]{24}", pid_):
        return jsonify(error="Berkas lagu tidak valid."), 400
    title = " ".join(str(d.get("title") or "").split())[:120] or "Lagu"
    artist = " ".join(str(d.get("artist") or "").split())[:120]
    lic = str(d.get("license") or "").strip()
    src = str(d.get("source") or "").strip()[:300]
    problem = None
    if lic not in LIB_LICENSES:
        problem = "Lisensi harus salah satu dari daftar CC atau Public Domain."
    elif not artist:
        problem = "Nama artis wajib diisi untuk atribusi."
    elif not src.startswith("https://"):
        problem = "Link sumber harus https:// untuk atribusi."
    elif db.query(LibTrack).count() >= LIB_MAX:
        problem = "Perpustakaan sudah penuh (maks %d)." % LIB_MAX
    if problem:
        cld_destroy_pid(pid_, "video")
        return jsonify(error=problem), 400
    info, err = cld_check_asset(pid_, "video")
    if err:
        return jsonify(error=err), 400
    fmt = str(info.get("format") or "").lower()
    size = int(info.get("bytes") or 0)
    url = str(info.get("secure_url") or "")
    if fmt not in MUSIC_EXT or size > MUSIC_MB * 1024 * 1024 or not url.startswith("https://res.cloudinary.com/"):
        cld_destroy_pid(pid_, "video")
        return jsonify(error="Lagu harus MP3/M4A/AAC/OGG/WAV, maks %d MB." % MUSIC_MB), 400
    t = LibTrack(title=title, artist=artist, license=lic, source=src, public_id=pid_, url=url,
                 dur=int(float(info.get("duration") or 0)), size=size, added_by=u.player_id, created_at=datetime.utcnow())
    db.add(t)
    db.commit()
    return jsonify(ok=True, id=t.id)


@app.post("/api/library/delete")
@authed
def library_delete(db, u):
    if not is_owner(u):
        return jsonify(error="Hanya pemilik yang bisa menghapus lagu dari perpustakaan."), 403
    tid = (request.get_json(silent=True) or {}).get("id")
    t = db.get(LibTrack, tid) if isinstance(tid, int) else None
    if not t:
        return jsonify(error="Lagu tidak ditemukan."), 404
    pid_ = t.public_id
    db.delete(t)
    db.commit()
    cld_destroy_pid(pid_, "video")
    return jsonify(ok=True)


@app.get("/")
def home():
    return send_from_directory(BASE, "index.html")


@app.get("/<path:f>")
def static_files(f):
    if f in PUBLIC_FILES:
        r = send_from_directory(BASE, f)
        if f == "sw.js":
            r.headers["Cache-Control"] = "no-cache"
            r.headers["Service-Worker-Allowed"] = "/"
        elif f == "manifest.json":
            r.mimetype = "application/manifest+json"
        return r
    return "Not found", 404


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
