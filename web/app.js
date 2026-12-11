const uploadForm = document.querySelector("#upload-form");
const uploadButton = document.querySelector("#upload-button");
const uploadMessage = document.querySelector("#upload-message");
const fileInput = document.querySelector("#song-file");
const fileLabel = document.querySelector("#file-label");
const addSongButton = document.querySelector("#add-song-button");
const uploadModal = document.querySelector("#upload-modal");
const uploadBackdrop = document.querySelector("#upload-backdrop");
const closeUploadButton = document.querySelector("#close-upload");
const songLibrary = document.querySelector("#song-library");
const refreshButton = document.querySelector("#refresh-library");
const brandButton = document.querySelector("#brand");
const libraryView = document.querySelector("#library-view");
const playerView = document.querySelector("#player-view");
const backButton = document.querySelector("#back-button");
const player = document.querySelector("#player");
const backgroundVideo = document.querySelector("#background-video");
const playerTitle = document.querySelector("#player-title");
const playerArtist = document.querySelector("#player-artist");
const lyricsSource = document.querySelector("#lyrics-source");
const lyricsContainer = document.querySelector("#lyrics");
const scriptToggle = document.querySelector("#script-toggle");
const editLyricsButton = document.querySelector("#edit-lyrics-button");
const lyricsEditorModal = document.querySelector("#lyrics-editor-modal");
const lyricsEditorBackdrop = document.querySelector("#lyrics-editor-backdrop");
const closeLyricsEditorButton = document.querySelector("#close-lyrics-editor");
const lyricsEditor = document.querySelector("#lyrics-editor");
const lyricsEditorMessage = document.querySelector("#lyrics-editor-message");
const saveLyricsButton = document.querySelector("#save-lyrics");

let songs = [];
let lines = [];
let activeLineIndex = -1;
let activeWordIndex = -1;
let wordElements = [];
let showRomanized = false;
let currentSong = null;
let currentLyrics = null;

function openUploadModal() {
    uploadModal.hidden = false;
    document.body.style.overflow = "hidden";
    uploadForm.elements.title.focus();
}

function closeUploadModal() {
    uploadModal.hidden = true;
    document.body.style.overflow = "";
}

function describeSource(source) {
    if (source.corrected) {
        return "Manually corrected lyrics";
    }
    if (source.verified) {
        const identifier = source.track_id ? ` #${source.track_id}` : "";
        return `Verified lyrics: ${source.provider}${identifier}`;
    }
    return `Unverified lyrics: ${source.provider}`;
}

function openLyricsEditor() {
    if (!currentLyrics) {
        return;
    }
    lyricsEditor.value = currentLyrics.lines
        .map(line => line.words.map(word => word.text).join(" "))
        .join("\n");
    lyricsEditorMessage.textContent = `${currentLyrics.lines.length} timed lines required.`;
    lyricsEditorModal.hidden = false;
    document.body.style.overflow = "hidden";
    lyricsEditor.focus();
}

function closeLyricsEditor() {
    lyricsEditorModal.hidden = true;
    document.body.style.overflow = "";
}

async function api(path, options) {
    const response = await fetch(path, {cache: "no-store", ...options});
    const data = await response.json();
    if (!response.ok) {
        throw new Error(data.error || `Request failed (${response.status})`);
    }
    return data;
}

function statusText(song) {
    const labels = {
        queued: "Waiting",
        separating: "Removing vocals",
        "finding-lyrics": "Checking lyric source",
        transcribing: "Transcribing vocals",
        ready: "Ready to sing",
        failed: "Processing failed"
    };
    return labels[song.status] || song.status;
}

function createSongCard(song) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `song-card ${song.status}`;
    card.disabled = song.status !== "ready";

    const top = document.createElement("div");
    const label = document.createElement("p");
    label.className = "eyebrow";
    label.textContent = song.has_video ? "VIDEO KARAOKE" : "AUDIO KARAOKE";
    const title = document.createElement("h3");
    title.textContent = song.title;
    const artist = document.createElement("p");
    artist.textContent = song.artist;
    top.append(label, title, artist);

    const bottom = document.createElement("div");
    const status = document.createElement("div");
    status.className = "status-row";
    const statusLabel = document.createElement("span");
    statusLabel.textContent = statusText(song);
    const percentage = document.createElement("span");
    percentage.textContent = `${song.progress}%`;
    status.append(statusLabel, percentage);

    const progress = document.createElement("div");
    progress.className = "progress";
    const progressFill = document.createElement("span");
    progressFill.style.width = `${song.progress}%`;
    progress.append(progressFill);
    bottom.append(status, progress);

    if (song.error) {
        const error = document.createElement("p");
        error.textContent = song.error;
        bottom.append(error);
    }

    card.append(top, bottom);
    if (song.status === "ready") {
        card.addEventListener("click", () => openSong(song.id));
    }
    return card;
}

async function loadLibrary() {
    try {
        songs = await api("/api/songs");
        songLibrary.textContent = "";
        songs.forEach(song => songLibrary.append(createSongCard(song)));
        if (!songs.length) {
            songLibrary.textContent = "Upload your first song to begin.";
        }
    } catch (error) {
        songLibrary.textContent = error.message;
    }
}

async function openSong(songId) {
    const song = await api(`/api/songs/${songId}`);
    const lyricData = await api(song.lyrics_url);

    currentSong = song;
    currentLyrics = lyricData;
    lines = lyricData.lines || [];
    activeLineIndex = -1;
    activeWordIndex = -1;
    showRomanized = lines.some(line =>
        line.words.some(word => word.romanized && word.romanized !== word.text)
    );
    scriptToggle.textContent = showRomanized ? "Show Original" : "Show Romanized";
    playerTitle.textContent = song.title;
    playerArtist.textContent = song.artist;
    lyricsSource.textContent = describeSource(lyricData.source);
    player.src = song.instrumental_url;

    if (song.has_video) {
        backgroundVideo.src = song.source_url;
        backgroundVideo.hidden = false;
    } else {
        backgroundVideo.removeAttribute("src");
        backgroundVideo.hidden = true;
    }

    lyricsContainer.textContent = "Press play";
    libraryView.hidden = true;
    playerView.hidden = false;
}

function closePlayer() {
    player.pause();
    backgroundVideo.pause();
    player.removeAttribute("src");
    backgroundVideo.removeAttribute("src");
    playerView.hidden = true;
    libraryView.hidden = false;
}

function renderLine(lineIndex) {
    lyricsContainer.textContent = "";
    wordElements = [];

    if (lineIndex < 0) {
        return;
    }

    lines.slice(lineIndex, lineIndex + 4).forEach((line, offset) => {
        const lyricLine = document.createElement("div");
        lyricLine.className = `lyric-line ${offset === 0 ? "current" : "upcoming"}`;
        lyricLine.style.setProperty("--line-index", offset);

        line.words.forEach(item => {
            const word = document.createElement("span");
            word.className = "word";
            word.textContent = showRomanized ? (item.romanized || item.text) : item.text;
            lyricLine.append(word);
            if (offset === 0) {
                wordElements.push(word);
            }
        });

        lyricsContainer.append(lyricLine);
    });
}

function synchronizeLyrics() {
    if (!playerView.hidden) {
        const currentTime = player.currentTime;
        let newLineIndex = lines.findIndex(
            line => currentTime >= line.start && currentTime < line.end
        );
        if (newLineIndex < 0 && lines.length && currentTime < lines[0].start) {
            newLineIndex = 0;
        }

        if (newLineIndex !== activeLineIndex) {
            activeLineIndex = newLineIndex;
            activeWordIndex = -1;
            renderLine(activeLineIndex);
        }

        if (activeLineIndex >= 0) {
            const newWordIndex = lines[activeLineIndex].words.findIndex(
                word => currentTime >= word.start && currentTime < word.end
            );

            if (newWordIndex !== activeWordIndex) {
                if (activeWordIndex >= 0 && wordElements[activeWordIndex]) {
                    wordElements[activeWordIndex].classList.remove("active");
                }
                activeWordIndex = newWordIndex;
                if (activeWordIndex >= 0 && wordElements[activeWordIndex]) {
                    wordElements[activeWordIndex].classList.add("active");
                }
            }
        }

        if (!backgroundVideo.hidden && Math.abs(backgroundVideo.currentTime - currentTime) > 0.25) {
            backgroundVideo.currentTime = currentTime;
        }
    }
    requestAnimationFrame(synchronizeLyrics);
}

uploadForm.addEventListener("submit", async event => {
    event.preventDefault();
    uploadButton.disabled = true;
    uploadMessage.textContent = "Uploading…";

    try {
        const song = await api("/api/songs", {
            method: "POST",
            body: new FormData(uploadForm)
        });
        uploadMessage.textContent = `${song.title} is processing in the background.`;
        uploadForm.reset();
        fileLabel.textContent = "Choose an audio file or MP4";
        await loadLibrary();
        closeUploadModal();
    } catch (error) {
        uploadMessage.textContent = error.message;
    } finally {
        uploadButton.disabled = false;
    }
});

fileInput.addEventListener("change", () => {
    fileLabel.textContent = fileInput.files[0]?.name || "Choose an audio file or MP4";
});

player.addEventListener("play", () => {
    if (!backgroundVideo.hidden) {
        backgroundVideo.currentTime = player.currentTime;
        backgroundVideo.play().catch(() => {});
    }
});

player.addEventListener("pause", () => backgroundVideo.pause());
player.addEventListener("seeking", () => {
    if (!backgroundVideo.hidden) {
        backgroundVideo.currentTime = player.currentTime;
    }
});

scriptToggle.addEventListener("click", () => {
    showRomanized = !showRomanized;
    scriptToggle.textContent = showRomanized ? "Show Original" : "Show Romanized";
    renderLine(activeLineIndex);
});

editLyricsButton.addEventListener("click", openLyricsEditor);
lyricsEditorBackdrop.addEventListener("click", closeLyricsEditor);
closeLyricsEditorButton.addEventListener("click", closeLyricsEditor);
saveLyricsButton.addEventListener("click", async () => {
    if (!currentSong) {
        return;
    }

    saveLyricsButton.disabled = true;
    lyricsEditorMessage.textContent = "Saving…";
    try {
        const corrected = await api(currentSong.lyrics_url, {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({lines: lyricsEditor.value.split(/\r?\n/)})
        });
        currentLyrics = corrected;
        lines = corrected.lines;
        lyricsSource.textContent = describeSource(corrected.source);
        renderLine(activeLineIndex);
        closeLyricsEditor();
    } catch (error) {
        lyricsEditorMessage.textContent = error.message;
    } finally {
        saveLyricsButton.disabled = false;
    }
});

backButton.addEventListener("click", closePlayer);
brandButton.addEventListener("click", closePlayer);
refreshButton.addEventListener("click", loadLibrary);
addSongButton.addEventListener("click", openUploadModal);
uploadBackdrop.addEventListener("click", closeUploadModal);
closeUploadButton.addEventListener("click", closeUploadModal);
document.addEventListener("keydown", event => {
    if (event.key !== "Escape") {
        return;
    }
    if (!lyricsEditorModal.hidden) {
        closeLyricsEditor();
    } else if (!uploadModal.hidden) {
        closeUploadModal();
    }
});

setInterval(() => {
    if (songs.some(song => song.status !== "ready" && song.status !== "failed")) {
        loadLibrary();
    }
}, 3000);

loadLibrary();
requestAnimationFrame(synchronizeLyrics);
