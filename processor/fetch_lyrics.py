import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from unidecode import unidecode
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate


API_URL = "https://lrclib.net/api/get"
SEARCH_URL = "https://lrclib.net/api/search"
CLIENT_NAME = "AI Karaoke Student Project v1.0"
LRC_LINE = re.compile(r"^\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)$")


def romanize(value: str) -> str:
    if any("\u0a80" <= character <= "\u0aff" for character in value):
        value = transliterate(value, sanscript.GUJARATI, sanscript.IAST)
    elif any("\u0900" <= character <= "\u097f" for character in value):
        value = transliterate(value, sanscript.DEVANAGARI, sanscript.IAST)
    else:
        return unidecode(value).strip() or value

    value = (
        value.replace("~", "n")
        .replace("ṃg", "ng")
        .replace("ṁg", "ng")
        .replace("ṃ", "n")
        .replace("ṁ", "n")
    )
    plain = "".join(
        character
        for character in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(character)
    )
    return plain.strip() or value


def normalize(value: str) -> str:
    return "".join(character.casefold() for character in value if character.isalnum())


def verify_match(record: dict, title: str, artist: str, duration: float) -> None:
    returned_title = normalize(record.get("trackName", ""))
    returned_artist = normalize(record.get("artistName", ""))
    requested_title = normalize(title)
    requested_artist = normalize(artist)

    if returned_title != requested_title:
        raise ValueError(f"Title mismatch: {record.get('trackName')!r}")

    if requested_artist not in returned_artist and returned_artist not in requested_artist:
        raise ValueError(f"Artist mismatch: {record.get('artistName')!r}")

    if abs(float(record.get("duration", 0)) - duration) > 2:
        raise ValueError(f"Duration mismatch: {record.get('duration')} seconds")


def add_estimated_word_timings(text: str, start: float, end: float) -> list[dict]:
    words = text.split()
    if not words:
        return []

    weights = [max(len(word), 1) for word in words]
    total_weight = sum(weights)
    duration = max(end - start, 0.1)
    cursor = start
    result = []

    for index, (word, weight) in enumerate(zip(words, weights)):
        word_end = end if index == len(words) - 1 else cursor + duration * weight / total_weight
        result.append(
            {
                "text": word,
                "romanized": romanize(word),
                "start": round(cursor, 3),
                "end": round(word_end, 3),
            }
        )
        cursor = word_end

    return result


def parse_synced_lyrics(synced_lyrics: str, duration: float) -> list[dict]:
    parsed = []

    for raw_line in synced_lyrics.splitlines():
        match = LRC_LINE.match(raw_line.strip())
        if not match or not match.group(3).strip():
            continue

        start = int(match.group(1)) * 60 + float(match.group(2))
        parsed.append({"start": start, "text": match.group(3).strip()})

    lines = []
    for index, line in enumerate(parsed):
        next_start = parsed[index + 1]["start"] if index + 1 < len(parsed) else duration
        end = max(line["start"] + 0.1, min(next_start, duration))
        lines.append(
            {
                "start": round(line["start"], 3),
                "end": round(end, 3),
                "words": add_estimated_word_timings(line["text"], line["start"], end),
            }
        )

    return lines


def fetch_lyrics(
    title: str,
    artist: str,
    duration: float,
    album: str | None,
    track_id: int | None,
) -> dict:
    parameters = {
        "track_name": title,
        "artist_name": artist,
        "duration": round(duration),
    }
    if album:
        parameters["album_name"] = album

    request_url = (
        f"https://lrclib.net/api/get/{track_id}"
        if track_id is not None
        else f"{API_URL}?{urlencode(parameters)}"
    )
    request = Request(
        request_url,
        headers={
            "User-Agent": CLIENT_NAME,
            "Lrclib-Client": CLIENT_NAME,
        },
    )

    try:
        with urlopen(request, timeout=20) as response:
            record = json.load(response)
    except HTTPError as error:
        if error.code != 404 or track_id is not None:
            raise RuntimeError(f"LRCLIB returned HTTP {error.code}.") from error

        search_request = Request(
            f"{SEARCH_URL}?{urlencode({'track_name': title})}",
            headers={"User-Agent": CLIENT_NAME, "Lrclib-Client": CLIENT_NAME},
        )
        try:
            with urlopen(search_request, timeout=20) as response:
                candidates = json.load(response)
        except (HTTPError, URLError) as search_error:
            raise RuntimeError(f"LRCLIB search failed: {search_error}") from search_error

        record = None
        for candidate in candidates:
            try:
                verify_match(candidate, title, artist, duration)
            except ValueError:
                continue
            if candidate.get("syncedLyrics"):
                record = candidate
                break

        if record is None:
            raise RuntimeError("No matching synchronized lyrics were found.") from error
    except URLError as error:
        raise RuntimeError(f"Could not reach LRCLIB: {error.reason}") from error

    if track_id is None:
        verify_match(record, title, artist, duration)

    synced_lyrics = record.get("syncedLyrics")
    if not synced_lyrics:
        raise RuntimeError("The matching LRCLIB record has no synchronized lyrics.")

    lines = parse_synced_lyrics(synced_lyrics, duration)
    if not lines:
        raise RuntimeError("LRCLIB returned synchronized lyrics that could not be parsed.")

    return {
        "source": {
            "provider": "LRCLIB",
            "track_id": record["id"],
            "verified": True,
            "word_timing": "estimated-from-line-timestamps",
        },
        "track": {
            "title": record["trackName"],
            "artist": record["artistName"],
            "album": record.get("albumName"),
            "duration": record["duration"],
        },
        "lines": lines,
    }


def self_test() -> None:
    sample = "[00:01.00] Hello world\n[00:03.00] Sing again"
    lines = parse_synced_lyrics(sample, 5)
    assert len(lines) == 2
    assert lines[0]["start"] == 1
    assert lines[0]["end"] == 3
    assert [word["text"] for word in lines[0]["words"]] == ["Hello", "world"]
    assert lines[1]["words"][-1]["end"] == 5
    assert romanize("थमी-थमी सी साँसें") == "thami-thami si sansen"


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and cache verified synchronized lyrics.")
    parser.add_argument("title", nargs="?")
    parser.add_argument("artist", nargs="?")
    parser.add_argument("duration", nargs="?", type=float)
    parser.add_argument("--album")
    parser.add_argument("--track-id", type=int)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "web" / "demo" / "verified_lyrics.json",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        print("Self-test passed.")
        return 0

    if args.title is None or args.artist is None or args.duration is None:
        parser.error("title, artist and duration are required")

    try:
        result = fetch_lyrics(
            args.title,
            args.artist,
            args.duration,
            args.album,
            args.track_id,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Verified lyrics: {args.output.resolve()}")
    print(f"Lines: {len(result['lines'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
