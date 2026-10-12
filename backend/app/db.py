from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

engine = create_engine(f"sqlite:///{config.DB_PATH}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class Event(Base):
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    node_id = Column(String, default="esp32-node-1")
    caption = Column(String, default="")
    photo_filename = Column(String, nullable=True)


Base.metadata.create_all(engine)


def save_event(caption: str, photo_filename: str | None, node_id: str = "esp32-node-1") -> Event:
    session = SessionLocal()
    try:
        event = Event(caption=caption, photo_filename=photo_filename, node_id=node_id)
        session.add(event)
        session.commit()
        session.refresh(event)
        return event
    finally:
        session.close()


def list_events(limit: int = 50) -> list[Event]:
    session = SessionLocal()
    try:
        return (
            session.query(Event)
            .order_by(Event.timestamp.desc())
            .limit(limit)
            .all()
        )
    finally:
        session.close()
