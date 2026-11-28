# 🎬 LiveClip — Local AI Video Clipping Studio

A full-featured, local **OpusClip-style AI Video Clipping & Editing Studio** for **YouTube, Twitch, Kick** livestreams, VODs, podcasts, and local videos. 100% watermark-free, hardware-accelerated on macOS (`h264_videotoolbox`), and runs completely on your machine.

---

## 📸 Studio Screenshots

### 🏠 Home Dashboard (`Clip long video` + Recipe Pills + `yt-dlp` 1,800+ Sites)
![LiveClip Home Dashboard](docs/screenshots/dashboard.png)

### 📁 My Projects & Virality Inspector
![LiveClip Projects & Clips Inspector](docs/screenshots/projects.png)

### ✂️ OpusClip Studio Pro Editor (Full-Height Preview + Visual Caption Tiles + Waveform Timeline)
![LiveClip Studio Pro Editor](docs/screenshots/editor.png)

### 📅 Content Calendar & Publishing Queue
![LiveClip Content Calendar](docs/screenshots/calendar.png)

---

## ✨ Key Features

- **⚡ Multi-Signal Viral Moment Detection**: Fuses Live Chat velocity + hype emotes, Audio scream/laugh RMS & ZCR bursts, YouTube *"Most Replayed"* heatmaps, visual motion, and **ClipsAI-style TextTiling semantic topic boundaries** (clean narrative start/end cuts for podcasts & `storytime` videos).
- **✂️ OpusClip Studio Pro Editor**:
  - **18+ Viral Caption Styles** with visual preview tiles (`Hormozi`, `MrBeast`, `Samay Red Ribbon`, `Roast Red Glow Bar`, `Gold + Cursive Script`, `Dark Smoke 2-Tone`, `TikTok Active Pill`, `Neon Glow`, `Podcast Pill Box`, etc.).
  - **Broadcast-Sharp 4:4:4 RGB Caption Burning** + micro-sharpening + kerning.
  - **🗣️ Multi-Speaker Color Coding (S1 vs S2)**: Zero-download acoustic timbre + turn-taking diarizer with custom Speaker 1 / Speaker 2 colors, floating name pills (`HOST` / `GUEST`), and per-word brush tagging.
  - **🔥 Full-Color Apple Color Emojis**: Native macOS full-color Apple Emoji PNG overlays (inline pasted emojis + animated Emoji Pop Track above captions — zero missing-glyph boxes!).
  - **🎬 Interactive Audio Waveform Timeline**: Real Web Audio waveform decoding, draggable In/Out trim handles, time ruler, live timecode, `Space` / `I` / `O` / `⌘Z` / `⌘S` shortcuts, and **Click-to-Seek / Double-Click-to-Edit Synced Transcript**.
  - **📐 9:16 Vertical & 16:9 Landscape Modes**: Split-screen interactive mouse crop mapper (with smart intro-skipping Gameplay + Corner Facecam detection), 9:16 center/blur, and native **1920×1080 Landscape 16:9** clipping & reframing.
  - **⚡ DLSS 4K Ultra Crisp & Pro Color Grades**: `DLSS 4K Ultra Crisp` (AMD CAS + denoise + micro-detail), `4K OLED HDR Pop`, `Esports Pro Clarity`, `Hollywood Teal & Orange`, `GTA 6 Vice Sunset`, `Golden Hour`, `Cyber Cold`, and more.
  - **🏷️ 1-Click YouTube, Kick & Twitch Watermark Badges**: Drag-and-drop platform badges with optional `@Channel` handles plus custom logo uploads.
  - **📱 TikTok / Reels / Shorts Safe-Zone Overlay** + **👁️ Raw vs. Edited Compare** + **⌘K Command Palette**.
- **⬇ Built-In `yt-dlp` Downloader & Link Inspector**: Inspect metadata, chapters, and YouTube Most Replayed viral peaks across 1,800+ sites, and download full videos or exact sections straight into the editor.
- **❄️ Cool-CPU Hardware Acceleration**: Uses Apple VideoToolbox (`h264_videotoolbox`) with capped FFmpeg & Whisper threads so exports stay fast without overheating your Mac.

---

## 🚀 Quick Start

### 1. Install Dependencies
- **Python 3.10+**
- **FFmpeg** (`brew install ffmpeg`)
- Python packages:
  ```bash
  pip3 install -r requirements.txt
  ```

### 2. Launch LiveClip Web Studio
```bash
./web
```
Opens automatically at **http://127.0.0.1:8765**.

*(Or run headless: `./web --no-browser`)*

### 3. CLI Usage (Optional)
```bash
# YouTube VOD / Past Live Stream (Split-Screen 9:16)
python3 liveclip.py --vod "https://www.youtube.com/watch?v=<VIDEO_ID>" --layout split

# Landscape 16:9 Widescreen Highlight Clip
python3 liveclip.py --vod "https://www.youtube.com/watch?v=<VIDEO_ID>" --layout landscape

# Twitch Live Stream Monitor (Zero-Disk Rolling RAM Buffer)
python3 liveclip.py twitch_channel_name --layout split --before 40 --after 20

# Local Video File
python3 liveclip.py --video "/path/to/video.mp4" --layout split --max-clips 5
```

---

## 📂 Output Structure

Exported clips and metadata are saved locally under `clips/<project_name>/`:
- `01_score95.mp4` — Ranked 9:16 vertical or 16:9 landscape MP4 clips
- `01_score95.txt` — Viral titles, descriptions, hashtags & moment metadata
- `scores.json` — Structured virality scores and clip index
