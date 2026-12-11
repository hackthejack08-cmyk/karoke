import argparse
import sys

from separate import separate_vocals, validate_input
from transcribe import save_transcript, transcribe_vocals


def process_song(song: str) -> dict:
    source_path = validate_input(song)

    # ponytail: reprocesses existing songs; add cached-result reuse with the library.
    vocals_path, instrumental_path = separate_vocals(source_path)

    transcription = transcribe_vocals(vocals_path)
    lyrics_path = save_transcript(
        transcription,
        vocals_path.with_name("lyrics.json"),
    )

    return {
        "source": str(source_path),
        "vocals": str(vocals_path),
        "instrumental": str(instrumental_path),
        "lyrics": str(lyrics_path),
        "language": transcription["language"],
        "word_count": len(transcription["words"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create karaoke files from a song."
    )
    parser.add_argument(
        "song",
        help="Path to the original song.",
    )
    args = parser.parse_args()

    try:
        result = process_song(args.song)
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Instrumental: {result['instrumental']}")
    print(f"Lyrics: {result['lyrics']}")
    print(f"Language: {result['language']}")
    print(f"Words: {result['word_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())