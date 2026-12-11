import argparse
import json
import sys

from pathlib import Path

from faster_whisper import WhisperModel
from separate import validate_input

# MODEL_SIZE = "small"
MODEL_SIZE = "large-v3-turbo"

def transcribe_vocals(vocals_path: Path) -> dict:
    model = WhisperModel(
        MODEL_SIZE,
        device="cpu",
        compute_type="int8",
    )

    segments, information = model.transcribe(
        str(vocals_path),
        word_timestamps=True,
        vad_filter=False,
    )

    transcript_parts = []
    timed_words = []

    for segment in segments:
        transcript_parts.append(segment.text)

        if segment.words is None:
            continue

        for word in segment.words:
            timed_words.append(
                {
                    "word": word.word.strip(),
                    "start": round(word.start, 3),
                    "end": round(word.end, 3),
                    "probability": round(word.probability, 3),
                }
            )

    return {
        "language": information.language,
        "language_probability": round(
            information.language_probability,
            3,
        ),
        "text": "".join(transcript_parts).strip(),
        "words": timed_words,
    }
    
    
    
    
def save_transcript(result: dict, output_path: Path) -> Path:
    output_path.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return output_path

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate timed lyrics from isolated vocals."
    )
    parser.add_argument(
        "vocals",
        help="Path to the vocals.wav file.",
    )
    args = parser.parse_args()

    try:
        vocals_path = validate_input(args.vocals)
        result = transcribe_vocals(vocals_path)
        lyrics_path = save_transcript(
            result,
            vocals_path.with_name("lyrics.json"),
        )
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Language: {result['language']}")
    print(f"Words: {len(result['words'])}")
    print(f"Lyrics: {lyrics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


