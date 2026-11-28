# LiveClip: Live & VOD Automated Stream Clipper

An automated AI-powered video clipping pipeline for Twitch and YouTube streams and recorded videos. LiveClip monitors chat velocity or audio loudness spikes, extracts moments into vertical 9:16 format with facecam splitting or blurred background, transcribes audio into bold animated subtitles using faster-whisper, and ranks the best clips automatically.

---

## Key Features

1. **Live Mode (Zero Disk Overhead)**:
   - Maintains a **90-second rolling buffer purely in RAM**.
   - Streams Twitch via Streamlink and YouTube via `yt-dlp`.
   - Never saves full multi-hour live streams to disk; only cuts the exact spike moment when detected.

2. **Multi-Modal Reaction Intelligence (Audio + Chat AI)**:
   - **Audio Scream & Laugh Peak Detector**: Analyzes sub-second sliding windows for sudden RMS energy bursts and Zero-Crossing-Rate (ZCR) harmonics to detect screams, shrieks, wheezes, and desk slams.
   - Boosts scores and catches funny/rage moments even when chat is quiet or slow.

3. **Viral Visual Production Polish**:
   - **Dynamic Reaction Punch-In Zoom (`--punch-in`)**: Automatically punches in a 1.25x zoom on the streamer's facecam at the exact reaction climax second for 2.5 seconds (viral TikTok/Shorts edit style).
   - **Floating Live Chat Reaction Overlay (`--chat-overlay`)**: Renders real-time chat messages (`KEKW`, `💀💀💀`, `LMAOOO`) floating upwards on the screen during the spike with Twitch/YouTube-style username colors.

4. **Hormozi / MrBeast Style Dynamic Captions**:
   - Active word pop scale (`\fscx114\fscy114`) in high-voltage neon yellow with heavy dark contrast stroke and shadow.
   - **Contextual Reaction Emojis (`--auto-emojis`)**: Injects emotion emojis (💀, 😂, 🤬, 😱, 🔥, 👑) directly into spoken captions.

5. **Viral Publishing Workflow**:
   - **3 Viral Titles & Platform Hashtags**: Auto-generates 3 high-CTR titles and ready-to-paste hashtags for TikTok, YouTube Shorts, and Instagram Reels in `.txt` metadata.
   - **Auto-Thumbnail Extractor (`_thumb.jpg`)**: Captures the exact reaction frame as a vertical thumbnail ready for video covers.

6. **9:16 Vertical Video Layouts**:
   - `--layout split`: Facecam on top with AMD CAS sharpening + Lanczos scaling, and gameplay below.
   - `--layout blur`: Centered original video with blurred, zoomed background.
   - `--layout crop`: Direct center crop to 9:16 (1080x1920).

7. **Smart Ranking & Automatic Pruning**:
   - Scores clips based on messages, spike multiplier, hype keywords, and audio burst intensity.
   - `--max-clips N --max-mode best`: Retains only the top $N$ scored clips (`01_score85.mp4`, etc.) and automatically purges all lower-scoring clips from disk.

---

## Requirements & Dependencies

- Python 3.10+
- FFmpeg (with libx264, aac, and ass support)
- Python packages:
  ```bash
  pip install faster-whisper chat-downloader yt-dlp streamlink opencv-python numpy
  ```

---

## Usage Commands

### 1. YouTube Live Stream
```bash
# Direct connection with automatic logged-in browser fallback
python3 liveclip.py "https://www.youtube.com/live/<STREAM_ID>" --cookies-from-browser safari

# Direct connection with cookies.txt file
python3 liveclip.py "https://www.youtube.com/live/<STREAM_ID>" --cookies cookies.txt
```

### 2. Finished YouTube Stream (VOD Mode)
```bash
python3 liveclip.py --vod "https://www.youtube.com/watch?v=<VIDEO_ID>" --layout split --audio keep
```

### 3. Twitch Live Stream
```bash
python3 liveclip.py twitch_channel_name --layout split --before 40 --after 20
```

### 4. Normal Uploaded Video / Local Video
```bash
python3 liveclip.py --video "https://www.youtube.com/watch?v=<ID>" --layout blur --max-clips 5
```

### 5. Multi-Stream Live
```bash
python3 liveclip.py stream1 stream2 stream3 --no-ask
```

### 6. Offline Test Mode
```bash
python3 liveclip.py --test test_sample.mp4 test_chat.txt --no-ask
```

---

## Output Structure

All finalized clips are placed under the `clips/<channel_name>/` directory:
- `01_score82.mp4`, `02_score76.mp4` - Ranked 9:16 vertical MP4 video clips.
- `01_score82.txt` - Metadata report (spike timestamp, message count, hype multiplier, audio RMS).
- `scores.json` - Complete structured database of ranked clips.
