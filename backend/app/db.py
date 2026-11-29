import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import Boolean, Column, DateTime, Integer, String, create_engine, inspect, or_, text
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

engine = create_engine(f"sqlite:///{config.DB_PATH}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

ADMIN_OWNER_ID = 0  # the built-in admin (DASHBOARD_USER from .env) owns id 0; also sees old events with no owner
PAIRING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L: easy to type on a phone


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String, unique=True, nullable=False)
    pw_salt = Column(String, nullable=False)
    pw_hash = Column(String, nullable=False)
    created = Column(DateTime, default=_now)
    telegram_chat_id = Column(String, nullable=True)  # set when the user links Telegram; alerts go here


class Camera(Base):
    __tablename__ = "cameras"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_id = Column(Integer, nullable=False)
    name = Column(String, nullable=False)
    device_id = Column(String, unique=True, nullable=True)  # set when the camera claims its pairing code
    key_hash = Column(String, nullable=True)  # sha256 of the device key (the key itself is shown once)
    pairing_code = Column(String, nullable=True)
    pairing_expires = Column(DateTime, nullable=True)
    paired = Column(Boolean, default=False)
    last_seen = Column(DateTime, nullable=True)
    created = Column(DateTime, default=_now)


class Event(Base):
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=_now)
    node_id = Column(String, default="esp32-node-1")
    caption = Column(String, default="")
    photo_filename = Column(String, nullable=True)
    camera_id = Column(Integer, nullable=True)
    owner_id = Column(Integer, nullable=True)  # NULL = legacy local camera / Telegram events (admin only)


Base.metadata.create_all(engine)


def _migrate() -> None:
    """create_all never adds columns to an existing table, so add the new event columns by hand."""
    insp = inspect(engine)
    event_cols = {c["name"] for c in insp.get_columns("events")}
    user_cols = {c["name"] for c in insp.get_columns("users")}
    with engine.begin() as conn:
        for name in ("camera_id", "owner_id"):
            if name not in event_cols:
                conn.execute(text(f"ALTER TABLE events ADD COLUMN {name} INTEGER"))
        if "telegram_chat_id" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN telegram_chat_id VARCHAR"))


_migrate()


# ---- events -------------------------------------------------------------------------------------

def save_event(
    caption: str,
    photo_filename: str | None,
    node_id: str = "esp32-node-1",
    camera_id: int | None = None,
    owner_id: int | None = None,
) -> Event:
    session = SessionLocal()
    try:
        event = Event(caption=caption, photo_filename=photo_filename, node_id=node_id, camera_id=camera_id, owner_id=owner_id)
        session.add(event)
        session.commit()
        session.refresh(event)
        return event
    finally:
        session.close()


def can_see(owner_id: int, event_owner_id: int | None) -> bool:
    if owner_id == ADMIN_OWNER_ID:
        return event_owner_id in (None, ADMIN_OWNER_ID)
    return event_owner_id == owner_id


def list_events(owner_id: int, limit: int = 50) -> list[Event]:
    session = SessionLocal()
    try:
        q = session.query(Event)
        if owner_id == ADMIN_OWNER_ID:
            q = q.filter(or_(Event.owner_id.is_(None), Event.owner_id == ADMIN_OWNER_ID))
        else:
            q = q.filter(Event.owner_id == owner_id)
        return q.order_by(Event.timestamp.desc()).limit(limit).all()
    finally:
        session.close()


def event_for_photo(filename: str) -> Event | None:
    session = SessionLocal()
    try:
        return session.query(Event).filter(Event.photo_filename == filename).first()
    finally:
        session.close()


# ---- users --------------------------------------------------------------------------------------

def _hash_pw(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def create_user(username: str, password: str) -> User | None:
    """Returns None if the name is taken."""
    session = SessionLocal()
    try:
        if session.query(User).filter(User.username == username).first():
            return None
        salt = secrets.token_bytes(16)
        user = User(username=username, pw_salt=salt.hex(), pw_hash=_hash_pw(password, salt))
        session.add(user)
        session.commit()
        session.refresh(user)
        return user
    except Exception:
        session.rollback()
        return None  # e.g. two sign-ups with the same name at the same instant
    finally:
        session.close()


def get_user_by_name(username: str) -> User | None:
    session = SessionLocal()
    try:
        return session.query(User).filter(User.username == username).first()
    finally:
        session.close()


def count_users() -> int:
    session = SessionLocal()
    try:
        return session.query(User).count()
    finally:
        session.close()


def set_telegram_chat(user_id: int, chat_id: str | None) -> None:
    """Links (or, with None, unlinks) a Telegram chat. A chat can belong to only one user."""
    session = SessionLocal()
    try:
        if chat_id:
            session.query(User).filter(User.telegram_chat_id == chat_id, User.id != user_id).update(
                {"telegram_chat_id": None}
            )
        session.query(User).filter(User.id == user_id).update({"telegram_chat_id": chat_id})
        session.commit()
    finally:
        session.close()


def get_telegram_chat(user_id: int) -> str | None:
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == user_id).first()
        return user.telegram_chat_id if user else None
    finally:
        session.close()


def user_id_by_chat(chat_id: str) -> int | None:
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.telegram_chat_id == chat_id).first()
        return user.id if user else None
    finally:
        session.close()


_DUMMY_SALT = secrets.token_bytes(16)


def check_user_password(username: str, password: str) -> User | None:
    user = get_user_by_name(username)
    if not user:
        _hash_pw(password, _DUMMY_SALT)  # same work either way, so timing doesn't reveal which names exist
        return None
    ok = hmac.compare_digest(_hash_pw(password, bytes.fromhex(user.pw_salt)), user.pw_hash)
    return user if ok else None


# ---- cameras ------------------------------------------------------------------------------------

def _new_code() -> str:
    return "".join(secrets.choice(PAIRING_ALPHABET) for _ in range(6))


def list_cameras(owner_id: int) -> list[Camera]:
    session = SessionLocal()
    try:
        return session.query(Camera).filter(Camera.owner_id == owner_id).order_by(Camera.id).all()
    finally:
        session.close()


def get_camera(camera_id: int, owner_id: int) -> Camera | None:
    session = SessionLocal()
    try:
        return session.query(Camera).filter(Camera.id == camera_id, Camera.owner_id == owner_id).first()
    finally:
        session.close()


def create_camera(owner_id: int, name: str) -> Camera:
    session = SessionLocal()
    try:
        cam = Camera(
            owner_id=owner_id,
            name=name,
            pairing_code=_new_code(),
            pairing_expires=_now() + timedelta(minutes=config.PAIRING_MINUTES),
        )
        session.add(cam)
        session.commit()
        session.refresh(cam)
        return cam
    finally:
        session.close()


def reset_pairing(camera_id: int, owner_id: int) -> Camera | None:
    """New pairing code; the old device key stops working immediately."""
    session = SessionLocal()
    try:
        cam = session.query(Camera).filter(Camera.id == camera_id, Camera.owner_id == owner_id).first()
        if not cam:
            return None
        cam.device_id = None
        cam.key_hash = None
        cam.paired = False
        cam.pairing_code = _new_code()
        cam.pairing_expires = _now() + timedelta(minutes=config.PAIRING_MINUTES)
        session.commit()
        session.refresh(cam)
        return cam
    finally:
        session.close()


def delete_camera(camera_id: int, owner_id: int) -> bool:
    session = SessionLocal()
    try:
        cam = session.query(Camera).filter(Camera.id == camera_id, Camera.owner_id == owner_id).first()
        if not cam:
            return False
        session.delete(cam)
        session.commit()
        return True
    finally:
        session.close()


def count_cameras(owner_id: int) -> int:
    return len(list_cameras(owner_id))


def claim_pairing_code(code: str) -> tuple[str, str] | None:
    """A camera presents its pairing code; returns (device_id, device_key) once, or None if invalid/expired."""
    code = code.strip().upper()
    if len(code) != 6:
        return None
    session = SessionLocal()
    try:
        cam = session.query(Camera).filter(Camera.pairing_code == code).first()
        if not cam or not cam.pairing_expires:
            return None
        expires = cam.pairing_expires if cam.pairing_expires.tzinfo else cam.pairing_expires.replace(tzinfo=timezone.utc)
        if expires < _now():
            return None
        device_id = "cam_" + secrets.token_hex(6)
        device_key = secrets.token_urlsafe(32)
        cam.device_id = device_id
        cam.key_hash = hashlib.sha256(device_key.encode()).hexdigest()
        cam.paired = True
        cam.pairing_code = None  # single use
        cam.pairing_expires = None
        session.commit()
        return device_id, device_key
    finally:
        session.close()


def authenticate_device(device_id: str | None, device_key: str | None) -> Camera | None:
    if not device_id or not device_key:
        return None
    session = SessionLocal()
    try:
        cam = session.query(Camera).filter(Camera.device_id == device_id).first()
        if not cam or not cam.key_hash:
            return None
        ok = hmac.compare_digest(hashlib.sha256(device_key.encode()).hexdigest(), cam.key_hash)
        return cam if ok else None
    finally:
        session.close()


def touch_camera(camera_id: int) -> None:
    session = SessionLocal()
    try:
        session.query(Camera).filter(Camera.id == camera_id).update({"last_seen": _now()})
        session.commit()
    finally:
        session.close()
