import argparse
import cgi
import json
import mimetypes
import shutil
import sqlite3
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
LIBRARY_DIR = ROOT / "library"
DATABASE = ROOT / "karaoke.db"
PROCESSOR_DIR = ROOT / "processor"
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
ALLOWED_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".mp4"}
VIDEO_EXTENSIONS = {".mp4"}
ACTIVE_STATUSES = {"queued", "separating", "finding-lyrics", "transcribing"}
WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="karaoke-worker")

sys.path.insert(0, str(PROCESSOR_DIR))
from fetch_lyrics import add_estimated_word_timings, fetch_lyrics, romanize  # noqa: E402
from separate import separate_vocals, validate_input  # noqa: E402
from transcribe import transcribe_vocals  # noqa: E402


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database() -> None:
    LIBRARY_DIR.mkdir(exist_ok=True)
    with connect() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS songs (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                artist TEXT NOT NULL,
                album TEXT,
                lrclib_track_id INTEGER,
                original_name TEXT NOT NULL,
                source_path TEXT NOT NULL,
                source_extension TEXT NOT NULL,
                instrumental_path TEXT,
                vocals_path TEXT,
                lyrics_path TEXT,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                created_at TEXT NOT NULL
            )
            """
        )


def seed_demo() -> None:
    song_id = "demo-kamariya"
    with connect() as connection:
        if connection.execute("SELECT 1 FROM songs WHERE id = ?", (song_id,)).fetchone():
            return

        source = next((PROCESSOR_DIR / "input").glob("Kamariya*.mp3"), None)
        instrumental = WEB_DIR / "demo" / "instrumental.wav"
        lyrics = WEB_DIR / "demo" / "verified_lyrics.json"
        if source is None or not instrumental.is_file() or not lyrics.is_file():
            return

        connection.execute(
            """
            INSERT INTO songs (
                id, title, artist, album, lrclib_track_id, original_name,
                source_path, source_extension, instrumental_path, lyrics_path,
                status, progress, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', 100, ?)
            """,
            (
                song_id,
                "Kamariya",
                "Lijo George, DJ Chetas & Darshan Raval",
                "Mitron",
                25788200,
                source.name,
                str(source.resolve()),
                source.suffix.lower(),
                str(instrumental.resolve()),
                str(lyrics.resolve()),
                now(),
            ),
        )


def update_song(song_id: str, **changes) -> None:
    allowed = {
        "status",
        "progress",
        "error",
        "instrumental_path",
        "vocals_path",
        "lyrics_path",
    }
    invalid = set(changes) - allowed
    if invalid:
        raise ValueError(f"Unsupported database fields: {sorted(invalid)}")

    assignments = ", ".join(f"{name} = ?" for name in changes)
    values = list(changes.values()) + [song_id]
    with connect() as connection:
        connection.execute(f"UPDATE songs SET {assignments} WHERE id = ?", values)


def get_song_row(song_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute("SELECT * FROM songs WHERE id = ?", (song_id,)).fetchone()


def public_song(row: sqlite3.Row) -> dict:
    extension = row["source_extension"]
    return {
        "id": row["id"],
        "title": row["title"],
        "artist": row["artist"],
        "album": row["album"],
        "status": row["status"],
        "progress": row["progress"],
        "error": row["error"],
        "created_at": row["created_at"],
        "has_video": extension in VIDEO_EXTENSIONS,
        "instrumental_url": f"/media/{row['id']}/instrumental" if row["instrumental_path"] else None,
        "source_url": f"/media/{row['id']}/source",
        "lyrics_url": f"/api/songs/{row['id']}/lyrics" if row["lyrics_path"] else None,
    }


def list_songs() -> list[dict]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM songs ORDER BY created_at DESC"
        ).fetchall()
    return [public_song(row) for row in rows]


def probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def transcript_to_lines(transcription: dict) -> dict:
    grouped = []
    current = []

    for word in transcription["words"]:
        if current and (word["start"] - current[-1]["end"] > 1.2 or len(current) >= 8):
            grouped.append(current)
            current = []
        current.append(word)

    if current:
        grouped.append(current)

    lines = []
    for group in grouped:
        words = []
        for word in group:
            text = word["word"]
            words.append(
                {
                    "text": text,
                    "romanized": romanize(text),
                    "start": word["start"],
                    "end": word["end"],
                    "probability": word["probability"],
                }
            )
        lines.append(
            {
                "start": words[0]["start"],
                "end": words[-1]["end"],
                "words": words,
            }
        )

    return {
        "source": {
            "provider": "faster-whisper",
            "verified": False,
            "word_timing": "recognized-from-audio",
        },
        "language": transcription["language"],
        "lines": lines,
    }


def process_song(song_id: str) -> None:
    row = get_song_row(song_id)
    if row is None:
        return

    song_dir = LIBRARY_DIR / song_id
    source_path = Path(row["source_path"])
    lyrics_path = song_dir / "lyrics.json"

    try:
        update_song(song_id, status="separating", progress=15, error=None)
        validate_input(str(source_path))
        vocals_path, instrumental_path = separate_vocals(source_path, song_dir / "stems")
        update_song(
            song_id,
            status="finding-lyrics",
            progress=60,
            vocals_path=str(vocals_path.resolve()),
            instrumental_path=str(instrumental_path.resolve()),
        )

        duration = probe_duration(source_path)
        try:
            lyrics = fetch_lyrics(
                row["title"],
                row["artist"],
                duration,
                row["album"],
                row["lrclib_track_id"],
            )
        except (OSError, RuntimeError, ValueError):
            update_song(song_id, status="transcribing", progress=70)
            lyrics = transcript_to_lines(transcribe_vocals(vocals_path))

        lyrics_path.write_text(
            json.dumps(lyrics, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        update_song(
            song_id,
            status="ready",
            progress=100,
            lyrics_path=str(lyrics_path.resolve()),
            error=None,
        )
    except Exception as error:
        update_song(song_id, status="failed", progress=100, error=str(error))


def submit_pending_jobs() -> None:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id FROM songs WHERE status IN ('queued', 'separating', 'finding-lyrics', 'transcribing')"
        ).fetchall()
        connection.execute(
            "UPDATE songs SET status = 'queued', progress = 0 WHERE status IN ('separating', 'finding-lyrics', 'transcribing')"
        )
    for row in rows:
        WORKER.submit(process_song, row["id"])


class KaraokeHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def send_json(self, value, status=HTTPStatus.OK) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)

        if path == "/api/songs":
            self.send_json(list_songs())
            return

        if path.startswith("/api/songs/"):
            parts = path.strip("/").split("/")
            if len(parts) not in {3, 4}:
                self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            row = get_song_row(parts[2])
            if row is None:
                self.send_json({"error": "Song not found"}, HTTPStatus.NOT_FOUND)
                return
            if len(parts) == 4 and parts[3] == "lyrics":
                lyrics_path = row["lyrics_path"]
                if not lyrics_path or not Path(lyrics_path).is_file():
                    self.send_json({"error": "Lyrics are not ready"}, HTTPStatus.NOT_FOUND)
                    return
                self.serve_file(Path(lyrics_path), "application/json; charset=utf-8")
                return
            if len(parts) == 3:
                self.send_json(public_song(row))
                return

        if path.startswith("/media/"):
            parts = path.strip("/").split("/")
            if len(parts) != 3 or parts[2] not in {"source", "instrumental"}:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            row = get_song_row(parts[1])
            if row is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            value = row["source_path"] if parts[2] == "source" else row["instrumental_path"]
            if not value or not Path(value).is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.serve_file(Path(value))
            return

        super().do_GET()

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/songs":
            self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length <= 0 or content_length > MAX_UPLOAD_BYTES:
            self.send_json({"error": "Upload must be between 1 byte and 500 MB"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return

        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("multipart/form-data"):
            self.send_json({"error": "Expected multipart form data"}, HTTPStatus.BAD_REQUEST)
            return

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(content_length),
            },
            keep_blank_values=True,
        )

        if "file" not in form or not getattr(form["file"], "filename", None):
            self.send_json({"error": "Choose an audio or MP4 file"}, HTTPStatus.BAD_REQUEST)
            return

        title = form.getfirst("title", "").strip()
        artist = form.getfirst("artist", "").strip()
        album = form.getfirst("album", "").strip() or None
        track_id_text = form.getfirst("lrclib_track_id", "").strip()
        file_item = form["file"]
        extension = Path(file_item.filename).suffix.lower()

        if not title or not artist:
            self.send_json({"error": "Title and artist are required"}, HTTPStatus.BAD_REQUEST)
            return
        if extension not in ALLOWED_EXTENSIONS:
            self.send_json({"error": f"Unsupported format: {extension}"}, HTTPStatus.BAD_REQUEST)
            return
        try:
            track_id = int(track_id_text) if track_id_text else None
        except ValueError:
            self.send_json({"error": "LRCLIB ID must be a number"}, HTTPStatus.BAD_REQUEST)
            return

        song_id = uuid.uuid4().hex
        song_dir = LIBRARY_DIR / song_id
        song_dir.mkdir(parents=True)
        source_path = song_dir / f"source{extension}"
        with source_path.open("wb") as destination:
            shutil.copyfileobj(file_item.file, destination, length=1024 * 1024)

        with connect() as connection:
            connection.execute(
                """
                INSERT INTO songs (
                    id, title, artist, album, lrclib_track_id, original_name,
                    source_path, source_extension, status, progress, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?)
                """,
                (
                    song_id,
                    title,
                    artist,
                    album,
                    track_id,
                    Path(file_item.filename).name,
                    str(source_path.resolve()),
                    extension,
                    now(),
                ),
            )

        WORKER.submit(process_song, song_id)
        self.send_json(public_song(get_song_row(song_id)), HTTPStatus.ACCEPTED)

    def do_PUT(self) -> None:
        path = unquote(urlparse(self.path).path)
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[:2] != ["api", "songs"] or parts[3] != "lyrics":
            self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        row = get_song_row(parts[2])
        if row is None or not row["lyrics_path"]:
            self.send_json({"error": "Song lyrics were not found"}, HTTPStatus.NOT_FOUND)
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length <= 0 or content_length > 1024 * 1024:
            self.send_json({"error": "Invalid lyric update size"}, HTTPStatus.BAD_REQUEST)
            return

        try:
            payload = json.loads(self.rfile.read(content_length))
            corrected_lines = payload["lines"]
        except (json.JSONDecodeError, KeyError, TypeError):
            self.send_json({"error": "Expected a JSON lines array"}, HTTPStatus.BAD_REQUEST)
            return

        lyrics_path = Path(row["lyrics_path"])
        lyrics = json.loads(lyrics_path.read_text(encoding="utf-8"))
        original_lines = lyrics.get("lines", [])
        if (
            not isinstance(corrected_lines, list)
            or len(corrected_lines) != len(original_lines)
            or any(not isinstance(line, str) or not line.strip() for line in corrected_lines)
        ):
            self.send_json(
                {"error": f"Keep exactly {len(original_lines)} non-empty timed lines"},
                HTTPStatus.BAD_REQUEST,
            )
            return

        for original, text in zip(original_lines, corrected_lines):
            original["words"] = add_estimated_word_timings(
                text.strip(),
                float(original["start"]),
                float(original["end"]),
            )

        previous_source = lyrics.get("source", {})
        lyrics["source"] = {
            "provider": "Manual correction",
            "verified": True,
            "corrected": True,
            "original_provider": previous_source.get("provider"),
            "word_timing": "estimated-from-line-timestamps",
        }
        temporary_path = lyrics_path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(lyrics, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(lyrics_path)
        self.send_json(lyrics)

    def serve_file(self, path: Path, content_type: str | None = None) -> None:
        size = path.stat().st_size
        start = 0
        end = size - 1
        status = HTTPStatus.OK
        range_header = self.headers.get("Range")

        if range_header and range_header.startswith("bytes="):
            raw_start, _, raw_end = range_header.removeprefix("bytes=").partition("-")
            try:
                start = int(raw_start) if raw_start else 0
                end = min(int(raw_end), end) if raw_end else end
            except ValueError:
                self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                return
            if start < 0 or start > end:
                self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                return
            status = HTTPStatus.PARTIAL_CONTENT

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()

        with path.open("rb") as source:
            source.seek(start)
            remaining = length
            while remaining:
                chunk = source.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(chunk)


def self_test() -> None:
    sample = {
        "language": "en",
        "words": [
            {"word": "hello", "start": 1.0, "end": 1.4, "probability": 0.9},
            {"word": "world", "start": 1.5, "end": 2.0, "probability": 0.8},
            {"word": "again", "start": 4.0, "end": 4.5, "probability": 0.7},
        ],
    }
    result = transcript_to_lines(sample)
    assert len(result["lines"]) == 2
    assert result["lines"][0]["words"][1]["text"] == "world"
    assert result["source"]["verified"] is False


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local AI karaoke application.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        print("Self-test passed.")
        return 0

    initialize_database()
    seed_demo()
    submit_pending_jobs()
    server = ThreadingHTTPServer((args.host, args.port), KaraokeHandler)
    print(f"Karakoke: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        WORKER.shutdown(wait=False, cancel_futures=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
