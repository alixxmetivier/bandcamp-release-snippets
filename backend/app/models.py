"""Modèle de données (cf. spec §4)."""
from typing import Optional
from datetime import datetime
from sqlmodel import SQLModel, Field

class Profile(SQLModel, table=True):
    id: Optional[int] = Field(default=1, primary_key=True)
    snippet_count: int = 4
    snippet_length_sec: int = 15          # borné 15-45
    emails_per_session: int = 10
    gmail_lookback_days: int = 30
    keep_full_track: bool = True

class Release(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email_message_id: str = Field(index=True)
    artist: Optional[str] = None
    title: Optional[str] = None
    url: str
    cover_url: Optional[str] = None
    received_at: Optional[datetime] = None
    state: str = "queued"                 # queued|ready|listened|deleted|error
    listened_at: Optional[datetime] = None
    email_deleted_at: Optional[datetime] = None

class Track(SQLModel, table=True):
    id: int = Field(primary_key=True)     # = track_id Bandcamp
    release_id: int = Field(index=True)
    title: Optional[str] = None
    stream_url: Optional[str] = None
    duration_sec: Optional[float] = None
    item_id: Optional[int] = None
    item_type: Optional[str] = None       # 'a' | 't'
    purchase_only: bool = False
    full_file_path: Optional[str] = None

class Snippet(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    track_id: int = Field(index=True)
    index: int
    start_sec: float
    length_sec: int
    file_path: str

class WishlistAction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    track_id: int
    status: str = "pending"               # pending|done|error
    error_msg: Optional[str] = None
    acted_at: Optional[datetime] = None

class Prelike(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    track_id: int = Field(index=True, unique=True)
    added_at: datetime = Field(default_factory=datetime.utcnow)

class SessionRun(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    started_at: datetime = Field(default_factory=datetime.utcnow)
    target_count: int = 10
    processed_count: int = 0
    current_release_id: Optional[int] = None
    status: str = "running"               # running|paused|done
