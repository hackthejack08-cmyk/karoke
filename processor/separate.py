import argparse
import sys
from pathlib import Path
import subprocess

SUPPORTED_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".mp4",
}

def validate_input(song_path: str) -> Path:
    path = Path(song_path).expanduser().resolve()

    if not path.exists():
        raise FileNotFoundError(f"Song file not found: {path}")


    if not path.is_file():
        raise ValueError(f"Expected a file, but received: {path}")

    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported format '{path.suffix}'. "
            f"Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
        
    if path.stat().st_size == 0:
        raise ValueError(f"Song file is empty: {path}")
    return path


def separate_vocals(song_path: Path, output_root: Path | None = None) -> tuple[Path, Path]:
    output_root = output_root or Path(__file__).resolve().parent / "output"

    command = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "--device",
        "cuda",
        "--out",
        str(output_root),
        str(song_path),
    ]

    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            f"Demucs failed with exit code {error.returncode}."
        ) from error

    song_output = output_root / "htdemucs" / song_path.stem
    vocals_path = song_output / "vocals.wav"
    instrumental_path = song_output / "no_vocals.wav"

    if not vocals_path.is_file() or not instrumental_path.is_file():
        raise RuntimeError("Demucs finished, but its output files were not found.")

    return vocals_path, instrumental_path




# def validate_input(song_path: str) -> Path: 

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate and process a song for karaoke."
    )
    parser.add_argument(
        "song",
        help="Path to the audio or video file.",
    )
    args = parser.parse_args()

    try:
        song_path = validate_input(args.song)
        vocals_path, instrumental_path = separate_vocals(song_path)
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Vocals: {vocals_path}")
    print(f"Instrumental: {instrumental_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
