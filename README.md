# Karakoke

A local AI karaoke application that accepts audio or MP4 files, removes vocals with Demucs, checks LRCLIB for synchronized lyrics, falls back to faster-whisper, and plays the instrumental with line-based glowing lyrics.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python .\server.py
```

Open <http://127.0.0.1:8000>.

## Processing flow

1. Upload a supported file and enter its title and artist.
2. The local background worker separates vocals and instruments on the NVIDIA GPU.
3. LRCLIB is checked using title, artist, album, duration, and optional record ID.
4. If synchronized source lyrics are unavailable, faster-whisper transcribes the isolated vocals.
5. The completed song appears in the SQLite-backed library.
6. MP4 uploads play muted as a synchronized visual behind the instrumental.

Generated songs are stored under `library/`. The database and generated media are ignored by Git.

## Checks

```powershell
python .\server.py --self-test
python .\processor\fetch_lyrics.py --self-test
python -m py_compile .\server.py .\processor\*.py
node --check .\web\app.js
```
