import os
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text, func, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool
from security import dec  # isi pesan dienkripsi di database kalau DATA_KEY diisi

url = os.getenv("DATABASE_URL", "sqlite:///nova.db")
if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql://", 1)
if url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)  # paksa driver psycopg2

if url.startswith("postgresql"):
    engine = create_engine(url, poolclass=NullPool, pool_pre_ping=True)  # aman untuk serverless
else:
    engine = create_engine(url, connect_args={"check_same_thread": False})

Session = sessionmaker(bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    player_id = Column(String(12), unique=True, nullable=False, index=True)
    full_name = Column(String(100), nullable=False)
    birth_year = Column(Integer, nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    def public(self):
        return {"player_id": self.player_id, "full_name": self.full_name,
                "birth_year": self.birth_year}


class Contact(Base):  # "Save ID": teman yang disimpan pemilik
    __tablename__ = "contacts"
    id = Column(Integer, primary_key=True)
    owner = Column(String(12), nullable=False, index=True)
    contact_pid = Column(String(12), nullable=False)


class Message(Base):  # kind: 'text' = pesan, 'sig' = signaling panggilan WebRTC
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    sender = Column(String(12), nullable=False, index=True)
    to_id = Column(String(12), nullable=False, index=True)
    kind = Column(String(8), nullable=False, default="text")
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    def public(self):
        return {"id": self.id, "sender": self.sender, "to": self.to_id, "kind": self.kind,
                "body": dec(self.body), "t": self.created_at.isoformat() + "Z"}


def init_db():
    Base.metadata.create_all(engine)
    _patch_audit_log()
    _patch_column("user_meta", "banned_until", "TIMESTAMP")
    _patch_column("rooms", "badge", "VARCHAR(8)")
    _patch_column("priv_pref", "msg_vis", "VARCHAR(8)")
    _patch_column("room_members", "room_admin", "BOOLEAN DEFAULT FALSE")


def _patch_audit_log():
    """Tabel audit_log di database production dibuat sebelum kolom "ts" ada di model ini, dan
    create_all() cuma bikin tabel BARU, tidak pernah menambah kolom ke tabel yang sudah ada -
    jadi kolomnya hilang di sana dan setiap audit() gagal (ProgrammingError: column "ts" does
    not exist). Ini satu-satunya ALTER yang disengaja di proyek ini, dan aman: cuma menambah
    kolom yang hilang, tidak menyentuh data yang sudah ada, dan dicek dulu supaya tidak diulang."""
    _patch_column("audit_log", "ts", "TIMESTAMP")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_audit_log_ts ON audit_log (ts)"))
    except Exception as e:
        print("patch audit_log index gagal:", e)


def _patch_column(table, col, sqltype):
    """Tambah satu kolom yang hilang ke tabel yang sudah ada di production (model berubah setelah
    tabelnya dibuat). Dicek dulu lewat inspect() supaya aman diulang-ulang dan tidak pernah
    menyentuh data yang sudah ada - satu-satunya bentuk ALTER yang disengaja di proyek ini."""
    try:
        insp = inspect(engine)
        if table not in insp.get_table_names():
            return
        cols = {c["name"] for c in insp.get_columns(table)}
        if col in cols:
            return
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, sqltype)))
        print("%s: kolom %s ditambahkan." % (table, col))
    except Exception as e:
        print("patch %s.%s gagal:" % (table, col), e)


from sqlalchemy import Boolean


class Profile(Base):
    __tablename__ = "profiles"
    player_id = Column(String(12), primary_key=True)
    avatar = Column(Text, default="")
    status = Column(String(80), default="")


class Story(Base):
    __tablename__ = "stories"
    id = Column(Integer, primary_key=True)
    owner = Column(String(12), nullable=False, index=True)
    kind = Column(String(8), nullable=False)  # text | img
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class Room(Base):  # grup atau saluran; pesannya disimpan di messages dengan to_id = 'R-<id>'
    __tablename__ = "rooms"
    id = Column(Integer, primary_key=True)
    kind = Column(String(8), nullable=False)  # group | channel
    name = Column(String(60), nullable=False)
    about = Column(String(200), default="")
    owner = Column(String(12), nullable=False)
    badge = Column(String(8), default="")  # centang grup/saluran: "blue" (resmi) atau "yellow" (pilihan), "" = tidak ada


class RoomMember(Base):
    __tablename__ = "room_members"
    id = Column(Integer, primary_key=True)
    room_id = Column(Integer, nullable=False, index=True)
    player_id = Column(String(12), nullable=False, index=True)
    room_admin = Column(Boolean, default=False)


class Call(Base):
    __tablename__ = "calls"
    id = Column(Integer, primary_key=True)
    caller = Column(String(12), nullable=False, index=True)
    callee = Column(String(12), nullable=False, index=True)
    video = Column(Boolean, default=False)
    status = Column(String(10), default="missed")  # missed | answered | rejected
    created_at = Column(DateTime, server_default=func.now())


class ProfileExt(Base):  # tabel baru (bukan ALTER) supaya database Neon yang sudah ada tidak perlu migrasi
    __tablename__ = "profile_ext"
    player_id = Column(String(12), primary_key=True)
    cover = Column(Text, default="")
    public = Column(Boolean, default=True)      # Profil Publik
    show_seen = Column(Boolean, default=True)   # Terakhir Dilihat
    last_seen = Column(DateTime, nullable=True)


class Sticker(Base):  # stiker disimpan sekali (id = hash isi), pesan hanya membawa "[stk:id]"
    __tablename__ = "stickers"
    id = Column(String(24), primary_key=True)
    data = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class AppSetting(Base):  # pengaturan yang diubah owner dari aplikasi (mis. teks banner)
    __tablename__ = "app_settings"
    key = Column(String(40), primary_key=True)
    value = Column(Text, default="")


class UserFlag(Base):  # centang biru manual dan status blokir, diatur owner
    __tablename__ = "user_flags"
    player_id = Column(String(12), primary_key=True)
    verified = Column(Boolean, nullable=True)  # None = aturan bawaan, True = beri centang, False = cabut
    banned = Column(Boolean, default=False)


class Media(Base):  # foto/video di chat & status. File di Cloudinary (provider "cld") atau, khusus foto kecil, di database ("db")
    __tablename__ = "media"
    id = Column(String(24), primary_key=True)
    owner = Column(String(12), nullable=False, index=True)
    kind = Column(String(5), nullable=False)       # image | video
    provider = Column(String(3), nullable=False)   # cld | db
    ref = Column(String(120), default="")          # public_id di Cloudinary
    ext = Column(String(5), default="")
    data = Column(Text, default="")                # isi foto (data URL) untuk provider db
    w = Column(Integer, default=0)
    h = Column(Integer, default=0)
    dur = Column(Integer, default=0)
    caption = Column(String(200), default="")
    once = Column(Boolean, default=False)          # sekali lihat
    to_id = Column(String(12), default="")         # penerima (untuk sekali lihat)
    ready = Column(Boolean, default=False)
    sent = Column(Boolean, default=False)
    gone = Column(Boolean, default=False)
    viewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class Block(Base):  # pengguna memblokir pengguna lain
    __tablename__ = "blocks"
    owner = Column(String(12), primary_key=True)
    target = Column(String(12), primary_key=True)


class RateHit(Base):  # catatan percobaan (login gagal, daftar) untuk membatasi serangan tebak-tebakan
    __tablename__ = "rate_hits"
    id = Column(Integer, primary_key=True)
    key = Column(String(120), nullable=False, index=True)
    ts = Column(DateTime, nullable=False, index=True)


class PwChange(Base):  # akun yang pernah ganti password: sesi lama (token lama) tidak berlaku lagi
    __tablename__ = "pw_changes"
    player_id = Column(String(12), primary_key=True)
    at = Column(DateTime)


class EmailOk(Base):  # email yang sudah diverifikasi lewat tautan
    __tablename__ = "email_ok"
    player_id = Column(String(12), primary_key=True)
    at = Column(DateTime)


class PrivPref(Base):  # siapa yang boleh melihat story dan terakhir dilihat: all | mutual | none
    __tablename__ = "priv_pref"
    player_id = Column(String(12), primary_key=True)
    story_vis = Column(String(8), default="all")
    seen_vis = Column(String(8), default="all")
    msg_vis = Column(String(8), default="all")  # siapa yang boleh mengirim pesan: all | contacts


class Report(Base):  # laporan pengguna
    __tablename__ = "reports"
    id = Column(Integer, primary_key=True)
    reporter = Column(String(12), nullable=False, index=True)
    target = Column(String(12), nullable=False, index=True)
    reason = Column(String(20), nullable=False)
    detail = Column(String(300), default="")
    status = Column(String(10), default="baru")
    created_at = Column(DateTime, server_default=func.now())


class PushSub(Base):  # perangkat yang mengaktifkan notifikasi
    __tablename__ = "push_subs"
    id = Column(Integer, primary_key=True)
    player_id = Column(String(12), nullable=False, index=True)
    endpoint = Column(Text, nullable=False, unique=True)
    p256dh = Column(String(120), nullable=False)
    auth = Column(String(40), nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class MsgMeta(Base):  # keterangan tambahan pesan: balasan, dihapus, kedaluwarsa
    __tablename__ = "msg_meta"
    msg_id = Column(Integer, primary_key=True)
    reply_to = Column(Integer, nullable=True)
    deleted = Column(Boolean, default=False)
    expires_at = Column(DateTime, nullable=True, index=True)


class Reaction(Base):
    __tablename__ = "reactions"
    msg_id = Column(Integer, primary_key=True)
    player_id = Column(String(12), primary_key=True)
    emoji = Column(String(8), nullable=False)


class Typing(Base):  # siapa sedang mengetik ke siapa (berlaku beberapa detik)
    __tablename__ = "typing"
    player_id = Column(String(12), primary_key=True)
    to_id = Column(String(16), nullable=False, index=True)
    ts = Column(DateTime)


class RoomExt(Base):  # foto grup/saluran
    __tablename__ = "room_ext"
    room_id = Column(Integer, primary_key=True)
    avatar = Column(Text, default="")


class ChatPref(Base):  # chat yang disematkan
    __tablename__ = "chat_pref"
    owner = Column(String(12), primary_key=True)
    key = Column(String(16), primary_key=True)


class Disappear(Base):  # pengaturan pesan hilang otomatis per percakapan
    __tablename__ = "disappear"
    key = Column(String(40), primary_key=True)
    secs = Column(Integer, default=0)


class MsgEdit(Base):  # keberadaan baris = pesan ini pernah diedit (tabel baru, bukan ALTER ke msg_meta)
    __tablename__ = "msg_edit"
    msg_id = Column(Integer, primary_key=True)


class ChatPin(Base):  # satu pesan yang disematkan per percakapan (key sama seperti tabel Disappear)
    __tablename__ = "chat_pin"
    key = Column(String(40), primary_key=True)
    msg_id = Column(Integer, nullable=False)
    by = Column(String(12), nullable=False)
    at = Column(DateTime)


class Role(Base):  # peran moderator ATAU gelar Co-Chief ("mod" / "cc"), satu baris per akun
    __tablename__ = "roles"
    player_id = Column(String(12), primary_key=True)
    role = Column(String(10), default="mod")


class UserMeta(Base):  # badge warna, peringatan, dan bisu sementara dari panel owner (tabel baru, bukan ALTER)
    __tablename__ = "user_meta"
    player_id = Column(String(12), primary_key=True)
    badge = Column(String(8), default="")       # "", "red", "gray", "yellow"
    warns = Column(Integer, default=0)
    muted_until = Column(DateTime, nullable=True)
    banned_until = Column(DateTime, nullable=True)  # ban sementara (jam/hari/minggu) - NULL + UserFlag.banned=True berarti permanen


class AuditLog(Base):  # catatan tindakan admin
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True)
    actor = Column(String(12), nullable=False)
    action = Column(String(30), nullable=False)
    target = Column(String(40), default="")
    detail = Column(String(200), default="")
    ts = Column(DateTime, index=True)


class Geo(Base):  # negara perkiraan dari alamat IP (bukan lokasi tepat) + petunjuk VPN
    __tablename__ = "geo"
    player_id = Column(String(12), primary_key=True)
    country = Column(String(2), default="")
    tz = Column(String(40), default="")
    vpn = Column(Boolean, default=False)
    show_flag = Column(Boolean, default=True)
    updated_at = Column(DateTime)


class Track(Base):  # lagu pengguna: file di Cloudinary (tipe video), diputar di dashboard
    __tablename__ = "music_track"
    id = Column(Integer, primary_key=True, autoincrement=True)
    owner = Column(String(12), index=True)
    title = Column(String(80), default="")
    public_id = Column(String(120))
    url = Column(String(400))
    dur = Column(Integer, default=0)
    size = Column(Integer, default=0)
    created_at = Column(DateTime)


class LibTrack(Base):  # perpustakaan lagu bebas hak cipta: ditambah pemilik, bisa diputar semua pengguna
    __tablename__ = "lib_track"
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(120), default="")
    artist = Column(String(120), default="")
    license = Column(String(40), default="")
    source = Column(String(300), default="")
    public_id = Column(String(120))
    url = Column(String(400))
    dur = Column(Integer, default=0)
    size = Column(Integer, default=0)
    added_by = Column(String(12))
    created_at = Column(DateTime)


class OtpCode(Base):  # kode 6 digit yang dikirim ke email untuk masuk atau daftar (anti-bot)
    __tablename__ = "otp_codes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(120), index=True)
    purpose = Column(String(12))         # "login" atau "daftar"
    code_hash = Column(String(64))       # HMAC dari kode, bukan kodenya
    payload = Column(Text, default="")   # data sementara (untuk daftar: nama, tahun, hash password)
    attempts = Column(Integer, default=0)
    expires_at = Column(DateTime)
    created_at = Column(DateTime)


class ChildGuard(Base):  # akun anak di bawah 13 tahun: aktif setelah orang tua menyetujui lewat email
    __tablename__ = "child_guard"
    player_id = Column(String(12), primary_key=True)
    parent_email = Column(String(120), nullable=False)
    approved = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())
