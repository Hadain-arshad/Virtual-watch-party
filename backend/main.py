import hashlib
import hmac
import math
import os
import secrets
import time
import uuid
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pyodbc
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
MAX_UPLOAD_SIZE = 2 * 1024 * 1024 * 1024

DB_SERVER = os.getenv("DB_SERVER", r"DESKTOP-DUJ43DM\SQLEXPRESS")
DB_NAME = os.getenv("DB_NAME", "VirtualWatchPartyDB")
DB_DRIVER = os.getenv("DB_DRIVER", "ODBC Driver 17 for SQL Server")
JWT_SECRET = os.getenv("JWT_SECRET", "change-this-development-secret")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

app = FastAPI(title="Virtual Watch Party API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        FRONTEND_URL,
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://[::1]:5173",
        "http://[::1]:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
security = HTTPBearer(auto_error=False)


class WatchPartyConnections:
    def __init__(self):
        self.rooms = {}
        self.playback_states = {}

    async def connect(self, event_id: str, websocket: WebSocket):
        await websocket.accept()
        self.rooms.setdefault(event_id, set()).add(websocket)
        playback_state = self.playback_states.get(event_id)
        if playback_state:
            state = playback_state.copy()
            if state["is_playing"]:
                state["current_time"] += time.time() - state["updated_at"]
            state["updated_at"] = time.time()
            await websocket.send_json(state)

    def disconnect(self, event_id: str, websocket: WebSocket):
        room = self.rooms.get(event_id)
        if room:
            room.discard(websocket)
            if not room:
                self.rooms.pop(event_id, None)

    async def broadcast(self, event_id: str, message: dict):
        message["updated_at"] = time.time()
        self.playback_states[event_id] = message
        for websocket in tuple(self.rooms.get(event_id, ())):
            try:
                await websocket.send_json(message)
            except Exception:
                self.disconnect(event_id, websocket)


watch_party_connections = WatchPartyConnections()


def master_connection():
    connection_string = (
        f"DRIVER={{{DB_DRIVER}}};SERVER={DB_SERVER};"
        "DATABASE=master;Trusted_Connection=yes;TrustServerCertificate=yes;"
    )
    return pyodbc.connect(connection_string, autocommit=True, timeout=5)


def database_connection():
    connection_string = (
        f"DRIVER={{{DB_DRIVER}}};SERVER={DB_SERVER};DATABASE={DB_NAME};"
        "Trusted_Connection=yes;TrustServerCertificate=yes;"
    )
    return pyodbc.connect(connection_string, timeout=5)


def initialise_database():
    with master_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            f"IF DB_ID(?) IS NULL EXEC('CREATE DATABASE [{DB_NAME}]')", DB_NAME
        )

    with database_connection() as connection:
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.users', 'U') IS NULL
            CREATE TABLE dbo.users (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                full_name NVARCHAR(120) NOT NULL,
                email NVARCHAR(255) NOT NULL UNIQUE,
                gender NVARCHAR(30) NULL,
                password_hash NVARCHAR(255) NOT NULL,
                profile_picture NVARCHAR(500) NULL,
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
            )
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.events', 'U') IS NULL
            CREATE TABLE dbo.events (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                host_user_id UNIQUEIDENTIFIER NOT NULL,
                title NVARCHAR(120) NOT NULL,
                description NVARCHAR(1000) NULL,
                scheduled_at DATETIME2 NOT NULL,
                capacity INT NOT NULL DEFAULT 6,
                poster_path NVARCHAR(500) NULL,
                movie_path NVARCHAR(500) NOT NULL,
                duration_seconds FLOAT NULL,
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                CONSTRAINT FK_events_users FOREIGN KEY (host_user_id) REFERENCES dbo.users(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF COL_LENGTH('dbo.events', 'duration_seconds') IS NULL
            ALTER TABLE dbo.events ADD duration_seconds FLOAT NULL
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.event_participants', 'U') IS NULL
            CREATE TABLE dbo.event_participants (
                event_id UNIQUEIDENTIFIER NOT NULL,
                user_id UNIQUEIDENTIFIER NOT NULL,
                joined_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                CONSTRAINT PK_event_participants PRIMARY KEY (event_id, user_id),
                CONSTRAINT FK_event_participants_events FOREIGN KEY (event_id) REFERENCES dbo.events(id),
                CONSTRAINT FK_event_participants_users FOREIGN KEY (user_id) REFERENCES dbo.users(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.watch_party_reactions', 'U') IS NULL
            CREATE TABLE dbo.watch_party_reactions (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                event_id UNIQUEIDENTIFIER NOT NULL,
                user_id UNIQUEIDENTIFIER NOT NULL,
                reaction NVARCHAR(30) NOT NULL,
                playback_time_seconds FLOAT NOT NULL DEFAULT 0,
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                CONSTRAINT FK_watch_party_reactions_events FOREIGN KEY (event_id) REFERENCES dbo.events(id),
                CONSTRAINT FK_watch_party_reactions_users FOREIGN KEY (user_id) REFERENCES dbo.users(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF COL_LENGTH('dbo.watch_party_reactions', 'playback_time_seconds') IS NULL
            ALTER TABLE dbo.watch_party_reactions
            ADD playback_time_seconds FLOAT NOT NULL
                CONSTRAINT DF_watch_party_reactions_playback_time DEFAULT 0
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.friend_requests', 'U') IS NULL
            CREATE TABLE dbo.friend_requests (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                sender_id UNIQUEIDENTIFIER NOT NULL,
                recipient_id UNIQUEIDENTIFIER NOT NULL,
                status NVARCHAR(20) NOT NULL DEFAULT 'pending',
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                responded_at DATETIME2 NULL,
                CONSTRAINT CK_friend_requests_not_self CHECK (sender_id <> recipient_id),
                CONSTRAINT CK_friend_requests_status CHECK (status IN ('pending', 'accepted', 'declined')),
                CONSTRAINT FK_friend_requests_sender FOREIGN KEY (sender_id) REFERENCES dbo.users(id),
                CONSTRAINT FK_friend_requests_recipient FOREIGN KEY (recipient_id) REFERENCES dbo.users(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.event_invitations', 'U') IS NULL
            CREATE TABLE dbo.event_invitations (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                event_id UNIQUEIDENTIFIER NOT NULL,
                inviter_id UNIQUEIDENTIFIER NOT NULL,
                invitee_id UNIQUEIDENTIFIER NOT NULL,
                status NVARCHAR(20) NOT NULL DEFAULT 'pending',
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                responded_at DATETIME2 NULL,
                CONSTRAINT CK_event_invitations_status CHECK (status IN ('pending', 'accepted', 'declined')),
                CONSTRAINT UQ_event_invitations_event_invitee UNIQUE (event_id, invitee_id),
                CONSTRAINT FK_event_invitations_events FOREIGN KEY (event_id) REFERENCES dbo.events(id),
                CONSTRAINT FK_event_invitations_inviter FOREIGN KEY (inviter_id) REFERENCES dbo.users(id),
                CONSTRAINT FK_event_invitations_invitee FOREIGN KEY (invitee_id) REFERENCES dbo.users(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF OBJECT_ID('dbo.notifications', 'U') IS NULL
            CREATE TABLE dbo.notifications (
                id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
                recipient_id UNIQUEIDENTIFIER NOT NULL,
                actor_id UNIQUEIDENTIFIER NOT NULL,
                type NVARCHAR(40) NOT NULL,
                friend_request_id UNIQUEIDENTIFIER NULL,
                event_invitation_id UNIQUEIDENTIFIER NULL,
                created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                CONSTRAINT FK_notifications_recipient FOREIGN KEY (recipient_id) REFERENCES dbo.users(id),
                CONSTRAINT FK_notifications_actor FOREIGN KEY (actor_id) REFERENCES dbo.users(id),
                CONSTRAINT FK_notifications_friend_request FOREIGN KEY (friend_request_id) REFERENCES dbo.friend_requests(id)
            )
            """
        )
        connection.cursor().execute(
            """
            IF COL_LENGTH('dbo.notifications', 'friend_request_id') IS NOT NULL
                ALTER TABLE dbo.notifications ALTER COLUMN friend_request_id UNIQUEIDENTIFIER NULL
            """
        )
        connection.cursor().execute(
            """
            IF COL_LENGTH('dbo.notifications', 'event_invitation_id') IS NULL
                ALTER TABLE dbo.notifications ADD event_invitation_id UNIQUEIDENTIFIER NULL
            """
        )
        connection.commit()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 210_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    salt_hex, digest_hex = stored_hash.split("$", 1)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 210_000
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_token(user_id: str) -> str:
    return jwt.encode({"sub": user_id}, JWT_SECRET, algorithm="HS256")


def user_response(row):
    return {
        "id": str(row[0]),
        "full_name": row[1],
        "email": row[2],
        "gender": row[3],
        "profile_picture": row[4],
        "created_at": row[5].replace(tzinfo=timezone.utc).isoformat() if row[5] else None,
    }


async def save_upload(upload: UploadFile, allowed_types: dict[str, str]) -> str:
    extension = allowed_types.get(upload.content_type or "")
    if not extension:
        raise HTTPException(status_code=400, detail="Unsupported file type")

    filename = f"{uuid.uuid4()}{extension}"
    file_path = UPLOAD_DIR / filename
    size = 0
    try:
        with file_path.open("wb") as destination:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE:
                    raise HTTPException(status_code=413, detail="File exceeds the 2 GB limit")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
    except Exception:
        file_path.unlink(missing_ok=True)
        raise
    return filename


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(status_code=401, detail="You are not signed in")
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
        user_id = payload["sub"]
    except (jwt.InvalidTokenError, KeyError):
        raise HTTPException(status_code=401, detail="Your session is invalid")

    with database_connection() as connection:
        row = connection.cursor().execute(
            "SELECT id, full_name, email, gender, profile_picture, created_at FROM dbo.users WHERE id = ?",
            user_id,
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="User was not found")
    return user_response(row)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class FriendRequestPayload(BaseModel):
    recipient_id: uuid.UUID


class InviteFriendsPayload(BaseModel):
    friend_ids: list[uuid.UUID]


class RespondInvitationPayload(BaseModel):
    action: str


class ReactionRequestPayload(BaseModel):
    reaction: str
    playback_time_seconds: float


class EventDurationPayload(BaseModel):
    duration_seconds: float


@app.on_event("startup")
def startup():
    try:
        initialise_database()
        print(f"SQL Server ready: {DB_SERVER}/{DB_NAME}")
    except Exception as error:
        print(f"SQL Server is unavailable. Start SQL Server and retry: {error}")


@app.get("/")
def root():
    return {"service": "Virtual Watch Party API", "status": "running"}


@app.get("/health")
def health():
    try:
        with database_connection() as connection:
            connection.cursor().execute("SELECT 1")
        return {"status": "ok", "database": "connected"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database is unavailable")


@app.post("/auth/signup", status_code=status.HTTP_201_CREATED)
async def signup(
    full_name: str = Form(...),
    email: EmailStr = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    gender: str | None = Form(None),
    profile_picture: UploadFile | None = File(None),
):
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    picture_path = None
    if profile_picture and profile_picture.filename:
        allowed_types = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
        extension = allowed_types.get(profile_picture.content_type)
        if not extension:
            raise HTTPException(status_code=400, detail="Profile picture must be JPG, PNG, or WebP")
        picture_path = f"{uuid.uuid4()}{extension}"
        (UPLOAD_DIR / picture_path).write_bytes(await profile_picture.read())

    user_id = uuid.uuid4()
    try:
        with database_connection() as connection:
            connection.cursor().execute(
                "INSERT INTO dbo.users (id, full_name, email, gender, password_hash, profile_picture) VALUES (?, ?, ?, ?, ?, ?)",
                str(user_id), full_name.strip(), str(email).lower(), gender, hash_password(password), picture_path,
            )
            connection.commit()
            row = connection.cursor().execute(
                "SELECT id, full_name, email, gender, profile_picture, created_at FROM dbo.users WHERE id = ?",
                str(user_id),
            ).fetchone()
    except pyodbc.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    return {"token": create_token(str(user_id)), "user": user_response(row)}


@app.post("/auth/login")
def login(credentials: LoginRequest):
    with database_connection() as connection:
        row = connection.cursor().execute(
            "SELECT id, full_name, email, gender, password_hash, profile_picture, created_at FROM dbo.users WHERE email = ?",
            str(credentials.email).lower(),
        ).fetchone()
    if not row or not verify_password(credentials.password, row[4]):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    return {
        "token": create_token(str(row[0])),
        "user": user_response((row[0], row[1], row[2], row[3], row[5], row[6])),
    }


@app.get("/auth/me")
def me(user=Depends(get_current_user)):
    return {"user": user}


@app.get("/dashboard")
def dashboard(request: Request, user=Depends(get_current_user)):
    event_query = """
        SELECT e.id, e.title, e.description, e.scheduled_at, e.capacity,
               e.poster_path, e.movie_path, u.full_name,
               1 + (SELECT COUNT(*) FROM dbo.event_participants p
                    WHERE p.event_id = e.id AND p.user_id <> e.host_user_id)
        FROM dbo.events e
        JOIN dbo.users u ON u.id = e.host_user_id
    """
    with database_connection() as connection:
        cursor = connection.cursor()
        my_rows = cursor.execute(
            event_query + """
            WHERE e.host_user_id = ?
              AND NOT EXISTS (
                  SELECT 1 FROM dbo.event_participants p
                  WHERE p.event_id = e.id AND p.user_id = ?
              )
            ORDER BY e.scheduled_at
            """,
            user["id"], user["id"],
        ).fetchall()
        joined_rows = cursor.execute(
            event_query + """
            WHERE EXISTS (
                SELECT 1 FROM dbo.event_participants p
                WHERE p.event_id = e.id AND p.user_id = ?
            )
            ORDER BY e.scheduled_at
            """,
            user["id"],
        ).fetchall()

    def serialize_event(row):
        scheduled_at = row[3]
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        return {
            "id": str(row[0]),
            "title": row[1],
            "description": row[2] or "",
            "date": scheduled_at.astimezone().strftime("%a, %b %d, %I:%M %p"),
            "participants": f"{row[8]}/{row[4]} Participants",
            "capacity": row[4],
            "status": "Upcoming" if scheduled_at > datetime.now(timezone.utc) else "Completed",
            "host": f"Hosted by {row[7]}",
            "posterUrl": str(request.url_for("uploads", path=row[5])) if row[5] else "",
            "videoUrl": str(request.url_for("uploads", path=row[6])),
        }

    return {
        "user": user,
        "my_events": [serialize_event(row) for row in my_rows],
        "joined_events": [serialize_event(row) for row in joined_rows],
    }


@app.get("/logs")
def activity_logs(request: Request, user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        movies = cursor.execute(
            """
            SELECT e.id, e.title, e.scheduled_at, e.poster_path, e.movie_path,
                   e.description, e.duration_seconds, e.host_user_id, u.full_name
            FROM dbo.events e
            JOIN dbo.users u ON u.id = e.host_user_id
            WHERE e.host_user_id = ? OR EXISTS (
                SELECT 1 FROM dbo.event_participants p
                WHERE p.event_id = e.id AND p.user_id = ?
            )
            ORDER BY e.created_at DESC
            """,
            user["id"], user["id"],
        ).fetchall()

        result = []
        for movie in movies:
            reactions = cursor.execute(
                """
                SELECT u.full_name, r.reaction, r.created_at, r.playback_time_seconds
                FROM dbo.watch_party_reactions r
                JOIN dbo.users u ON u.id = r.user_id
                WHERE r.event_id = ?
                ORDER BY r.created_at DESC
                """,
                str(movie[0]),
            ).fetchall()
            result.append({
                "id": str(movie[0]),
                "title": movie[1],
                "watched_at": movie[2].replace(tzinfo=timezone.utc).isoformat() if movie[2] else None,
                "poster_path": movie[3],
                "video_url": str(request.url_for("uploads", path=movie[4])),
                "description": movie[5] or "",
                "duration_minutes": round(movie[6] / 60) if movie[6] else 0,
                "host": movie[8],
                "membership": "Hosted" if str(movie[7]) == user["id"] else "Joined",
                "status": "Ended" if movie[2] and movie[2].replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc) else "Upcoming",
                "clips": 0,
                "reactions": [
                    {
                        "user_name": reaction[0],
                        "type": reaction[1],
                        "created_at": reaction[2].replace(tzinfo=timezone.utc).isoformat(),
                        "playback_time_seconds": reaction[3],
                    }
                    for reaction in reactions
                ],
            })

    if result:
        return {"movies": result, "sample_data": False}

    sample_time = datetime.now(timezone.utc)
    return {
        "sample_data": True,
        "movies": [
            {
                "id": "sample-dark-knight",
                "title": "The Dark Knight",
                "watched_at": (sample_time - timedelta(days=1)).isoformat(),
                "poster_path": None,
                "description": "A tense night in Gotham City.",
                "duration_minutes": 152,
                "host": "Fazil",
                "membership": "Hosted",
                "status": "Ended",
                "clips": 0,
                "reactions": [
                    {"user_name": "Sarah Khan", "type": "Cheering", "created_at": None, "playback_time_seconds": 86},
                    {"user_name": "Ahmed Raza", "type": "Surprise", "created_at": None, "playback_time_seconds": 142},
                    {"user_name": "Mina Malik", "type": "Laughing", "created_at": None, "playback_time_seconds": 218},
                    {"user_name": "Usman Ali", "type": "Cheering", "created_at": None, "playback_time_seconds": 304},
                ],
            },
            {
                "id": "sample-inception",
                "title": "Inception",
                "watched_at": (sample_time - timedelta(days=2)).isoformat(),
                "poster_path": None,
                "description": "A mind-bending movie night.",
                "duration_minutes": 148,
                "host": "Fazil",
                "membership": "Hosted",
                "status": "Ended",
                "clips": 0,
                "reactions": [
                    {"user_name": "Sarah Khan", "type": "Laughing", "created_at": None, "playback_time_seconds": 132},
                    {"user_name": "Ahmed Raza", "type": "Cheering", "created_at": None, "playback_time_seconds": 247},
                    {"user_name": "Mina Malik", "type": "Surprise", "created_at": None, "playback_time_seconds": 391},
                    {"user_name": "Usman Ali", "type": "Cheering", "created_at": None, "playback_time_seconds": 508},
                    {"user_name": "Hira Noor", "type": "Laughing", "created_at": None, "playback_time_seconds": 624},
                ],
            },
            {
                "id": "sample-interstellar",
                "title": "Interstellar",
                "watched_at": (sample_time - timedelta(days=3)).isoformat(),
                "poster_path": None,
                "description": "A journey beyond the stars.",
                "duration_minutes": 169,
                "host": "Awais",
                "membership": "Joined",
                "status": "Ended",
                "clips": 0,
                "reactions": [
                    {"user_name": "Ahmed Raza", "type": "Surprise", "created_at": None, "playback_time_seconds": 276},
                    {"user_name": "Mina Malik", "type": "Crying", "created_at": None, "playback_time_seconds": 822},
                ],
            },
        ],
    }


@app.post("/events/{event_id}/duration")
def save_event_duration(
    event_id: uuid.UUID,
    payload: EventDurationPayload,
    user=Depends(get_current_user),
):
    if payload.duration_seconds <= 0 or payload.duration_seconds > 86400:
        raise HTTPException(status_code=400, detail="Invalid movie duration")

    with database_connection() as connection:
        cursor = connection.cursor()
        event = cursor.execute(
            """
            SELECT 1 FROM dbo.events e
            WHERE e.id = ? AND (e.host_user_id = ? OR EXISTS (
                SELECT 1 FROM dbo.event_participants p
                WHERE p.event_id = e.id AND p.user_id = ?
            ))
            """,
            str(event_id), user["id"], user["id"],
        ).fetchone()
        if not event:
            raise HTTPException(status_code=404, detail="Watch event was not found")

        cursor.execute(
            "UPDATE dbo.events SET duration_seconds = ? WHERE id = ?",
            payload.duration_seconds, str(event_id),
        )
        connection.commit()

    return {"saved": True, "duration_seconds": payload.duration_seconds}


@app.get("/profile")
def profile_summary(user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        event_count = cursor.execute(
            """
            SELECT COUNT(*) FROM dbo.events e
            WHERE e.host_user_id = ? OR EXISTS (
                SELECT 1 FROM dbo.event_participants p
                WHERE p.event_id = e.id AND p.user_id = ?
            )
            """,
            user["id"], user["id"],
        ).fetchone()[0]
        friend_count = cursor.execute(
            """
            SELECT COUNT(*) FROM dbo.friend_requests
            WHERE status = 'accepted' AND (sender_id = ? OR recipient_id = ?)
            """,
            user["id"], user["id"],
        ).fetchone()[0]
        reaction_count = cursor.execute(
            "SELECT COUNT(*) FROM dbo.watch_party_reactions WHERE user_id = ?",
            user["id"],
        ).fetchone()[0]

    return {"events": event_count, "friends": friend_count, "reactions": reaction_count}


@app.post("/events/{event_id}/join")
def join_event(event_id: uuid.UUID, user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        event = cursor.execute(
            "SELECT host_user_id, capacity FROM dbo.events WITH (UPDLOCK, HOLDLOCK) WHERE id = ?",
            str(event_id),
        ).fetchone()
        if not event:
            raise HTTPException(status_code=404, detail="Event was not found")

        already_joined = cursor.execute(
            "SELECT 1 FROM dbo.event_participants WHERE event_id = ? AND user_id = ?",
            str(event_id), user["id"],
        ).fetchone()
        if already_joined:
            return {"joined": True, "event_id": str(event_id)}

        host_id, capacity = str(event[0]), event[1]
        if user["id"] != host_id:
            other_participants = cursor.execute(
                "SELECT COUNT(*) FROM dbo.event_participants WHERE event_id = ? AND user_id <> ?",
                str(event_id), host_id,
            ).fetchone()[0]
            if other_participants + 1 >= capacity:
                raise HTTPException(status_code=409, detail="This event is full")

        cursor.execute(
            "INSERT INTO dbo.event_participants (event_id, user_id) VALUES (?, ?)",
            str(event_id), user["id"],
        )
        connection.commit()

    return {"joined": True, "event_id": str(event_id)}


@app.websocket("/ws/events/{event_id}")
async def watch_party_socket(websocket: WebSocket, event_id: str):
    try:
        event_uuid = str(uuid.UUID(event_id))
        payload = jwt.decode(
            websocket.query_params.get("token", ""),
            JWT_SECRET,
            algorithms=["HS256"],
        )
        user_id = str(uuid.UUID(payload["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError):
        await websocket.close(code=4401)
        return

    try:
        with database_connection() as connection:
            is_member = connection.cursor().execute(
                """
                SELECT 1 FROM dbo.events e
                WHERE e.id = ? AND (
                    e.host_user_id = ? OR EXISTS (
                        SELECT 1 FROM dbo.event_participants p
                        WHERE p.event_id = e.id AND p.user_id = ?
                    )
                )
                """,
                event_uuid, user_id, user_id,
            ).fetchone()
    except Exception:
        await websocket.close(code=1011)
        return

    if not is_member:
        await websocket.close(code=4403)
        return

    await watch_party_connections.connect(event_uuid, websocket)
    try:
        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict) or message.get("type") != "playback":
                continue

            current_time = message.get("current_time")
            playback_rate = message.get("playback_rate")
            is_playing = message.get("is_playing")
            if (
                isinstance(current_time, bool)
                or not isinstance(current_time, (int, float))
                or not math.isfinite(current_time)
                or current_time < 0
                or isinstance(playback_rate, bool)
                or not isinstance(playback_rate, (int, float))
                or not math.isfinite(playback_rate)
                or not 0.5 <= playback_rate <= 2
                or not isinstance(is_playing, bool)
            ):
                continue

            await watch_party_connections.broadcast(
                event_uuid,
                {
                    "type": "playback",
                    "current_time": current_time,
                    "is_playing": is_playing,
                    "playback_rate": playback_rate,
                },
            )
    finally:
        watch_party_connections.disconnect(event_uuid, websocket)


@app.post("/events", status_code=status.HTTP_201_CREATED)
async def create_event(
    request: Request,
    title: str = Form(...),
    scheduled_at: datetime = Form(...),
    movie: UploadFile = File(...),
    description: str = Form(""),
    invitee_ids: str = Form(""),
    capacity: int = Form(6, ge=2, le=50),
    poster: UploadFile | None = File(None),
    user=Depends(get_current_user),
):
    title = title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Event name is required")
    if len(title) > 120 or len(description) > 1000:
        raise HTTPException(status_code=400, detail="Event details are too long")

    saved_files = []
    try:
        movie_path = await save_upload(
            movie,
            {
                "video/mp4": ".mp4",
                "video/webm": ".webm",
                "video/quicktime": ".mov",
                "video/x-matroska": ".mkv",
            },
        )
        saved_files.append(movie_path)
        poster_path = None
        if poster and poster.filename:
            poster_path = await save_upload(
                poster,
                {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"},
            )
            saved_files.append(poster_path)

        event_id = uuid.uuid4()
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        scheduled_at = scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
        with database_connection() as connection:
            connection.cursor().execute(
                """
                INSERT INTO dbo.events
                    (id, host_user_id, title, description, scheduled_at, capacity, poster_path, movie_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                str(event_id), user["id"], title, description.strip(), scheduled_at,
                capacity, poster_path, movie_path,
            )
            if invitee_ids:
                try:
                    invitee_id_list = json.loads(invitee_ids)
                except (json.JSONDecodeError, TypeError):
                    invitee_id_list = []

                cursor = connection.cursor()
                for invitee_id in invitee_id_list:
                    invitee_id = str(invitee_id)
                    is_friend = cursor.execute(
                        "SELECT 1 FROM dbo.friend_requests WHERE status = 'accepted' AND ((sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?))",
                        user["id"], invitee_id, invitee_id, user["id"],
                    ).fetchone()
                    if not is_friend:
                        continue

                    invitation_id = uuid.uuid4()
                    cursor.execute(
                        "INSERT INTO dbo.event_invitations (id, event_id, inviter_id, invitee_id) VALUES (?, ?, ?, ?)",
                        str(invitation_id), str(event_id), user["id"], invitee_id,
                    )
                    cursor.execute(
                        "INSERT INTO dbo.notifications (id, recipient_id, actor_id, type, friend_request_id, event_invitation_id) VALUES (?, ?, ?, 'event_invite', NULL, ?)",
                        str(uuid.uuid4()), invitee_id, user["id"], str(invitation_id),
                    )
            connection.commit()
    except Exception:
        for filename in saved_files:
            (UPLOAD_DIR / filename).unlink(missing_ok=True)
        raise

    return {
        "id": str(event_id),
        "title": title,
        "description": description.strip(),
        "date": scheduled_at.replace(tzinfo=timezone.utc).astimezone().strftime("%a, %b %d, %I:%M %p"),
        "participants": f"1/{capacity} Participants",
        "capacity": capacity,
        "status": "Upcoming",
        "host": f"Hosted by {user['full_name']}",
        "posterUrl": str(request.url_for("uploads", path=poster_path)) if poster_path else "",
        "videoUrl": str(request.url_for("uploads", path=movie_path)),
    }


@app.get("/users/search")
def search_users(
    q: str = Query(min_length=2, max_length=80),
    user=Depends(get_current_user),
):
    search_term = f"%{q.strip()}%"
    with database_connection() as connection:
        rows = connection.cursor().execute(
            """
            SELECT TOP 20 u.id, u.full_name, u.email, u.gender,
                CASE
                    WHEN EXISTS (
                        SELECT 1 FROM dbo.friend_requests fr
                        WHERE fr.status = 'accepted' AND
                            ((fr.sender_id = ? AND fr.recipient_id = u.id) OR
                             (fr.sender_id = u.id AND fr.recipient_id = ?))
                    ) THEN 'friend'
                    WHEN EXISTS (
                        SELECT 1 FROM dbo.friend_requests fr
                        WHERE fr.status = 'pending' AND fr.sender_id = ? AND fr.recipient_id = u.id
                    ) THEN 'sent'
                    WHEN EXISTS (
                        SELECT 1 FROM dbo.friend_requests fr
                        WHERE fr.status = 'pending' AND fr.sender_id = u.id AND fr.recipient_id = ?
                    ) THEN 'received'
                    ELSE 'none'
                END AS relationship
            FROM dbo.users u
            WHERE u.id <> ? AND (u.full_name LIKE ? OR u.email LIKE ?)
            ORDER BY u.full_name
            """,
            user["id"], user["id"], user["id"], user["id"], user["id"], search_term, search_term,
        ).fetchall()

    return {
        "users": [
            {
                "id": str(row[0]),
                "name": row[1],
                "email": row[2],
                "gender": row[3] or "Not specified",
                "initials": "".join(part[0] for part in row[1].split()[:2]).upper(),
                "relationship": row[4],
            }
            for row in rows
        ]
    }


@app.get("/friends")
def list_friends(user=Depends(get_current_user)):
    with database_connection() as connection:
        rows = connection.cursor().execute(
            """
            SELECT DISTINCT u.id, u.full_name, u.email, u.gender, u.profile_picture, u.created_at
            FROM dbo.friend_requests fr
            JOIN dbo.users u ON u.id = CASE WHEN fr.sender_id = ? THEN fr.recipient_id ELSE fr.sender_id END
            WHERE (fr.sender_id = ? OR fr.recipient_id = ?) AND fr.status = 'accepted'
            ORDER BY u.full_name
            """,
            user["id"], user["id"], user["id"],
        ).fetchall()

    return {
        "friends": [
            {
                "id": str(row[0]),
                "name": row[1],
                "email": row[2],
                "gender": row[3] or "Not specified",
                "initials": "".join(part[0] for part in row[1].split()[:2]).upper(),
                "joined": row[5].replace(tzinfo=timezone.utc).strftime("%b %Y") if row[5] else "",
                "status": "Friend",
            }
            for row in rows
        ]
    }


@app.post("/friends/requests", status_code=status.HTTP_201_CREATED)
def send_friend_request(payload: FriendRequestPayload, user=Depends(get_current_user)):
    recipient_id = str(payload.recipient_id)
    if recipient_id == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot add yourself as a friend")

    request_id = uuid.uuid4()
    notification_id = uuid.uuid4()
    with database_connection() as connection:
        cursor = connection.cursor()
        recipient = cursor.execute(
            "SELECT id FROM dbo.users WHERE id = ?", recipient_id
        ).fetchone()
        if not recipient:
            raise HTTPException(status_code=404, detail="User was not found")

        existing = cursor.execute(
            """
            SELECT TOP 1 status, sender_id
            FROM dbo.friend_requests WITH (UPDLOCK, HOLDLOCK)
            WHERE (sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?)
            ORDER BY CASE status WHEN 'accepted' THEN 0 ELSE 1 END, created_at DESC
            """,
            user["id"], recipient_id, recipient_id, user["id"],
        ).fetchone()
        if existing and existing[0] == "accepted":
            raise HTTPException(status_code=409, detail="You are already friends")
        if existing and existing[0] == "pending":
            detail = "This user has already sent you a request" if str(existing[1]) != user["id"] else "Friend request already sent"
            raise HTTPException(status_code=409, detail=detail)

        cursor.execute(
            "INSERT INTO dbo.friend_requests (id, sender_id, recipient_id) VALUES (?, ?, ?)",
            str(request_id), user["id"], recipient_id,
        )
        cursor.execute(
            "INSERT INTO dbo.notifications (id, recipient_id, actor_id, type, friend_request_id) VALUES (?, ?, ?, ?, ?)",
            str(notification_id), recipient_id, user["id"], "friend_request", str(request_id),
        )
        connection.commit()

    return {"request_id": str(request_id), "status": "pending"}


@app.post("/friends/requests/{request_id}/accept")
def accept_friend_request(request_id: uuid.UUID, user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        friend_request = cursor.execute(
            """
            SELECT sender_id, status FROM dbo.friend_requests WITH (UPDLOCK, HOLDLOCK)
            WHERE id = ? AND recipient_id = ?
            """,
            str(request_id), user["id"],
        ).fetchone()
        if not friend_request:
            raise HTTPException(status_code=404, detail="Friend request was not found")
        if friend_request[1] != "pending":
            raise HTTPException(status_code=409, detail="This friend request has already been handled")

        sender_id = str(friend_request[0])
        cursor.execute(
            "UPDATE dbo.friend_requests SET status = 'accepted', responded_at = SYSUTCDATETIME() WHERE id = ?",
            str(request_id),
        )
        cursor.execute(
            "INSERT INTO dbo.notifications (id, recipient_id, actor_id, type, friend_request_id) VALUES (?, ?, ?, ?, ?)",
            str(uuid.uuid4()), sender_id, user["id"], "friend_request_accepted", str(request_id),
        )
        connection.commit()

    return {"request_id": str(request_id), "status": "accepted"}


@app.post("/friends/requests/{request_id}/decline")
def decline_friend_request(request_id: uuid.UUID, user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        friend_request = cursor.execute(
            """
            SELECT status FROM dbo.friend_requests WITH (UPDLOCK, HOLDLOCK)
            WHERE id = ? AND recipient_id = ?
            """,
            str(request_id), user["id"],
        ).fetchone()
        if not friend_request:
            raise HTTPException(status_code=404, detail="Friend request was not found")
        if friend_request[0] != "pending":
            raise HTTPException(status_code=409, detail="This friend request has already been handled")

        cursor.execute(
            "UPDATE dbo.friend_requests SET status = 'declined', responded_at = SYSUTCDATETIME() WHERE id = ?",
            str(request_id),
        )
        connection.commit()

    return {"request_id": str(request_id), "status": "declined"}


@app.get("/notifications")
def list_notifications(user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        friend_rows = cursor.execute(
            """
            SELECT n.id, n.type, n.created_at, actor.id, actor.full_name,
                   fr.id, fr.status
            FROM dbo.notifications n
            JOIN dbo.users actor ON actor.id = n.actor_id
            LEFT JOIN dbo.friend_requests fr ON fr.id = n.friend_request_id
            WHERE n.recipient_id = ? AND n.type IN ('friend_request', 'friend_request_accepted')
            ORDER BY n.created_at DESC
            """,
            user["id"],
        ).fetchall()

        event_rows = cursor.execute(
            """
            SELECT n.id, n.created_at, actor.id, actor.full_name,
                   ei.id, ei.status, e.id, e.title, e.scheduled_at, e.capacity,
                   1 + (SELECT COUNT(*) FROM dbo.event_participants ep
                        WHERE ep.event_id = e.id AND ep.user_id <> e.host_user_id),
                   e.poster_path
            FROM dbo.notifications n
            JOIN dbo.users actor ON actor.id = n.actor_id
            JOIN dbo.event_invitations ei ON ei.id = n.event_invitation_id
            JOIN dbo.events e ON e.id = ei.event_id
            WHERE n.recipient_id = ? AND n.type = 'event_invite'
            ORDER BY n.created_at DESC
            """,
            user["id"],
        ).fetchall()

    notifications = []
    for row in friend_rows:
        notifications.append({
            "id": str(row[0]),
            "type": "Social",
            "kind": row[1],
            "created_at": row[2].replace(tzinfo=timezone.utc).isoformat(),
            "actor_id": str(row[3]),
            "name": row[4],
            "initials": "".join(part[0] for part in row[4].split()[:2]).upper(),
            "request_id": str(row[5]) if row[5] else None,
            "request_status": row[6],
            "message": "sent you a friend request" if row[1] == "friend_request" else "accepted your friend request",
        })

    for row in event_rows:
        scheduled_at = row[8]
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        notifications.append({
            "id": str(row[0]),
            "type": "Event",
            "kind": "event_invite",
            "created_at": row[1].replace(tzinfo=timezone.utc).isoformat(),
            "actor_id": str(row[2]),
            "name": row[3],
            "initials": "".join(part[0] for part in row[3].split()[:2]).upper(),
            "invitation_id": str(row[4]),
            "invitation_status": row[5],
            "event_id": str(row[6]),
            "movie": row[7],
            "date": scheduled_at.astimezone().strftime("%a, %b %d, %I:%M %p"),
            "participants": f"{row[10]}/{row[9]} Participants",
            "poster": "",
            "message": f"invited you to {row[7]} Watch Party",
        })

    notifications.sort(key=lambda item: item["created_at"], reverse=True)
    return {"notifications": notifications}


@app.post("/events/{event_id}/reactions", status_code=status.HTTP_201_CREATED)
def save_event_reaction(
    event_id: uuid.UUID,
    payload: ReactionRequestPayload,
    user=Depends(get_current_user),
):
    allowed_reactions = {"Laughing", "Cheering", "Surprise", "Crying"}
    if payload.reaction not in allowed_reactions:
        raise HTTPException(status_code=400, detail="Unsupported reaction")
    if payload.playback_time_seconds < 0:
        raise HTTPException(status_code=400, detail="Playback time cannot be negative")

    reaction_id = uuid.uuid4()
    with database_connection() as connection:
        cursor = connection.cursor()
        event = cursor.execute(
            """
            SELECT 1 FROM dbo.events e
            WHERE e.id = ? AND (e.host_user_id = ? OR EXISTS (
                SELECT 1 FROM dbo.event_participants p
                WHERE p.event_id = e.id AND p.user_id = ?
            ))
            """,
            str(event_id), user["id"], user["id"],
        ).fetchone()
        if not event:
            raise HTTPException(status_code=404, detail="Watch event was not found")

        cursor.execute(
            """
            INSERT INTO dbo.watch_party_reactions
                (id, event_id, user_id, reaction, playback_time_seconds)
            VALUES (?, ?, ?, ?, ?)
            """,
            str(reaction_id), str(event_id), user["id"], payload.reaction,
            payload.playback_time_seconds,
        )
        connection.commit()

    return {
        "id": str(reaction_id),
        "reaction": payload.reaction,
        "playback_time_seconds": payload.playback_time_seconds,
    }


@app.post("/events/{event_id}/invite")
def invite_friends(event_id: uuid.UUID, payload: InviteFriendsPayload, user=Depends(get_current_user)):
    with database_connection() as connection:
        cursor = connection.cursor()
        event = cursor.execute(
            "SELECT capacity FROM dbo.events WHERE id = ? AND host_user_id = ?",
            str(event_id), user["id"],
        ).fetchone()
        if not event:
            raise HTTPException(status_code=404, detail="Watch event was not found")

        invited = []
        for friend_id in payload.friend_ids:
            friend_id = str(friend_id)
            is_friend = cursor.execute(
                "SELECT 1 FROM dbo.friend_requests WHERE status = 'accepted' AND ((sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?))",
                user["id"], friend_id, friend_id, user["id"],
            ).fetchone()
            if not is_friend:
                continue

            existing = cursor.execute(
                "SELECT id, status FROM dbo.event_invitations WHERE event_id = ? AND invitee_id = ?",
                str(event_id), friend_id,
            ).fetchone()
            if existing:
                continue

            invitation_id = uuid.uuid4()
            cursor.execute(
                "INSERT INTO dbo.event_invitations (id, event_id, inviter_id, invitee_id) VALUES (?, ?, ?, ?)",
                str(invitation_id), str(event_id), user["id"], friend_id,
            )
            cursor.execute(
                "INSERT INTO dbo.notifications (id, recipient_id, actor_id, type, friend_request_id, event_invitation_id) VALUES (?, ?, ?, 'event_invite', NULL, ?)",
                str(uuid.uuid4()), friend_id, user["id"], str(invitation_id),
            )
            invited.append(friend_id)
        connection.commit()

    return {"invited": invited}


@app.post("/events/invitations/{invitation_id}/respond")
def respond_event_invitation(invitation_id: uuid.UUID, payload: RespondInvitationPayload, user=Depends(get_current_user)):
    action = payload.action.strip().lower()
    if action not in ("accept", "decline"):
        raise HTTPException(status_code=400, detail="Invalid invitation action")

    with database_connection() as connection:
        cursor = connection.cursor()
        invitation = cursor.execute(
            "SELECT event_id, status FROM dbo.event_invitations WITH (UPDLOCK, HOLDLOCK) WHERE id = ? AND invitee_id = ?",
            str(invitation_id), user["id"],
        ).fetchone()
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation was not found")
        if invitation[1] != "pending":
            raise HTTPException(status_code=409, detail="This invitation has already been handled")

        event_id = str(invitation[0])
        if action == "accept":
            event = cursor.execute(
                "SELECT capacity FROM dbo.events WHERE id = ?",
                event_id,
            ).fetchone()
            participant_count = cursor.execute(
                "SELECT COUNT(*) FROM dbo.event_participants WHERE event_id = ?",
                event_id,
            ).fetchone()[0]
            if event and participant_count + 1 >= event[0]:
                raise HTTPException(status_code=409, detail="This event is full")

            cursor.execute(
                "IF NOT EXISTS (SELECT 1 FROM dbo.event_participants WHERE event_id = ? AND user_id = ?) INSERT INTO dbo.event_participants (event_id, user_id) VALUES (?, ?)",
                event_id, user["id"], event_id, user["id"],
            )

        cursor.execute(
            "UPDATE dbo.event_invitations SET status = ?, responded_at = SYSUTCDATETIME() WHERE id = ?",
            action + "ed" if action == "accept" else "declined", str(invitation_id),
        )
        connection.commit()

    return {"status": "accepted" if action == "accept" else "declined"}