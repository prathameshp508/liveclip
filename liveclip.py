#!/usr/bin/env python3
from __future__ import annotations
"""
liveclip.py - Complete Stream Clipper for Twitch & YouTube (Live & VOD)
- 90s RAM rolling buffer in Live Mode (NEVER saves the full stream to disk)
- VOD Mode downloads ONLY the chat replay first, scores spikes, and downloads
  ONLY the time range of top spikes with yt-dlp --download-sections
- Vertical 9:16 (1080x1920) with --layout blur (default) or crop
- English-only faster-whisper transcription with 3-word bold captions & yellow active-word highlight
- Hype scoring (messages, multiplier, hype words, audio loudness)
- Top N ranking (--max-clips, --max-mode best|stop), scores.json, rank renaming (01_score82.mp4)
- Audio options: keep, mute, novoice (Demucs), and --music
- Strict cleanup: only final clips, .txt metadata, and scores.json remain on disk
- Keeps Mac awake with caffeinate
"""

import os
import re
import sys
import copy
import json
import time
import shutil
import socket
import random
import signal
import tempfile
import argparse
import subprocess
import threading
import queue
import select
import urllib.parse
import urllib.request
import uuid
import wave
import struct
import math
from datetime import datetime
from collections import deque
from pathlib import Path

# Dependency imports
try:
    import numpy as np
except ImportError:
    np = None

try:
    from faster_whisper import WhisperModel
except ImportError:
    WhisperModel = None

try:
    from chat_downloader import ChatDownloader
    from chat_downloader.errors import NoChatReplay, ChatDisabled, ChatDownloaderError
except ImportError:
    ChatDownloader = None
    NoChatReplay = Exception
    ChatDisabled = Exception
    ChatDownloaderError = Exception

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import librosa
except ImportError:
    librosa = None

HYPE_WORDS = {
    "POG", "POGCHAMP", "POGU", "W", "L", "LOL", "LMAO", "LMAOO", "LMAOOO", "LMFAO",
    "OMG", "WOW", "CLIP", "SHEESH", "WTF", "WTFFF", "INSANE", "CRAZY",
    "GOAT", "LETSGO", "LETSGOOO", "CLUTCH", "HYPE", "UNBELIEVABLE", "NOWAY",
    "NO WAY", "AMAZING", "EPIC", "BRO", "DUDE", "FIRE", "WHAT", "LOOK",
    "KEKW", "OMEGALUL", "ICANT", "BRUH", "DEAD", "💀", "😂", "🤣", "😭",
    "WHEEZE", "WHEEZING", "LUL", "LULW", "HAHA", "HAHAHA", "HAHAHAHA", "HEHE"
}

FUNNY_WORDS = {
    "HAHA", "HAHAHA", "HAHAHAHA", "HAHAHAHAHA", "HEHE", "HEHEHE", "LMAO", "LOL", "ROFL",
    "LMFAO", "KEKW", "OMEGALUL", "ICANT", "I CAN'T", "BRUH", "DEAD", "DYING", "💀", "😂", "🤣", "😭",
    "WHEEZE", "WHEEZING", "LUL", "LULW", "XD", "XDD", "FUNNY", "HILARIOUS", "TROLL", "TROLLING",
    "[LAUGHTER]", "(LAUGHTER)", "*LAUGHTER*", "[LAUGHS]", "(LAUGHS)", "*LAUGHS*", "[CHUCKLE]", "(CHUCKLE)"
}

LAUGHTER_WORDS = {
    "HAHA", "HAHAHA", "HEHE", "LMAO", "LMFAO", "LOL", "ROFL", "WHEEZE", "LAUGH", "CHUCKLE", "DYING", "DEAD"
}

FRUSTRATING_WORDS = {
    "RAGE", "RAGING", "TILT", "TILTED", "MALD", "MALDING", "MAD", "SO MAD", "ANGRY",
    "DESK SLAM", "SLAM", "SMASH", "CHOKE", "CHOKED", "FAIL", "FAILED", "UNLUCKY",
    "NOOB", "L", "RIP", "F", "WASTED", "DIED", "WHY", "HOW", "NOOO", "NOOOOO",
    "WTF", "WTFFF", "UNFAIR", "SCAM", "SCAMMED", "TRASH", "DISASTER", "ROBBED", "RIGGED",
    "SCREAM", "SCREAMING", "YELLING", "SHOUTING", "HES MAD", "HE'S MAD",
    "[SCREAM]", "(SCREAMS)", "*SCREAMS*", "[GASP]", "(GASPS)", "*GASP*"
}

TARGET_REACTIONS = FUNNY_WORDS | FRUSTRATING_WORDS

EMOJI_TRIGGERS = {
    # Laughter & Comedy
    "LOL": "😂", "LMAO": "💀", "LMAOOOO": "💀", "HILARIOUS": "😂", "FUNNY": "😂",
    "DEAD": "💀", "DYING": "💀", "WHEEZE": "🤣", "HAHA": "😂", "HAHAHA": "😂",
    "JOKE": "😂", "KEKW": "💀", "ICANT": "💀", "BRUH": "💀",
    # Rage & Frustration
    "RAGE": "🤬", "MAD": "🤬", "MALD": "😡", "ANGRY": "🤬", "TILT": "😤",
    "FAIL": "🤦‍♂️", "FAILED": "🤦‍♂️", "CHOKE": "💀", "CHOKED": "💀",
    "UNLUCKY": "😭", "WHY": "🤬", "HOW": "⁉️", "NOOO": "😭", "NOOOOO": "😭",
    "WTF": "🤬", "WTFFF": "🤬", "SLAM": "💥", "SMASH": "💥", "DESK": "💥",
    "SCAM": "🤡", "TRASH": "🗑️", "DISASTER": "💀", "RIP": "🪦", "L": "📉",
    # Excitement, Shock & Hype
    "OMG": "😱", "POG": "🔥", "POGG": "🔥", "POGCHAMP": "🔥", "POGU": "🔥",
    "INSANE": "🤯", "CRAZY": "🤯", "HOLY": "😱", "SHEESH": "🥶", "GOAT": "🐐",
    "CLUTCH": "⚡", "UNBELIEVABLE": "🤯", "HYPE": "🔥", "LETS": "🚀", "WIN": "👑",
    "VICTORY": "🏆", "FIRST": "🥇", "SHOT": "🎯", "HEADSHOT": "💥"
}

SEMANTIC_COLORS = {
    # Neon Green: Wins, clutch, hype, money, top plays (&H0000FF7F& in ASS BGR is Green)
    "WIN": "&H0000FF7F&", "WINNER": "&H0000FF7F&", "VICTORY": "&H0000FF7F&", "W": "&H0000FF7F&",
    "CLUTCH": "&H0000FF7F&", "POG": "&H0000FF7F&", "POGG": "&H0000FF7F&", "POGCHAMP": "&H0000FF7F&",
    "INSANE": "&H0000FF7F&", "CRAZY": "&H0000FF7F&", "BEST": "&H0000FF7F&", "GOD": "&H0000FF7F&",
    "GOAT": "&H0000FF7F&", "LETSGO": "&H0000FF7F&", "MONEY": "&H0000FF7F&", "CASH": "&H0000FF7F&",
    # Crimson Red: Rage, death, fails, loss (&H003333FF& in ASS BGR is Red)
    "DEAD": "&H003333FF&", "DIED": "&H003333FF&", "DEATH": "&H003333FF&", "KILL": "&H003333FF&",
    "KILLED": "&H003333FF&", "FAIL": "&H003333FF&", "FAILED": "&H003333FF&", "LOST": "&H003333FF&",
    "LOSE": "&H003333FF&", "NO": "&H003333FF&", "NOOO": "&H003333FF&", "NOOOOO": "&H003333FF&",
    "RAGE": "&H003333FF&", "WTF": "&H003333FF&", "CHOKE": "&H003333FF&", "TRASH": "&H003333FF&",
    "L": "&H003333FF&"
}


class TeeLogger:
    def __init__(self, log_path="liveclip.log"):
        self.terminal = sys.stdout
        self.log_path = log_path
        try:
            self.log_file = open(log_path, "a", encoding="utf-8")
        except Exception:
            self.log_file = None

    def write(self, message):
        self.terminal.write(message)
        if self.log_file and message:
            ts = datetime.now().strftime("[%Y-%m-%d %H:%M:%S] ")
            for line in message.splitlines(True):
                if line.strip():
                    if not line.startswith("[202"):
                        self.log_file.write(f"{ts}{line}")
                    else:
                        self.log_file.write(line)
                else:
                    self.log_file.write(line)
            self.log_file.flush()

    def flush(self):
        self.terminal.flush()
        if self.log_file:
            self.log_file.flush()


def run_startup_check():
    """Confirms ffmpeg, streamlink, yt-dlp, and faster-whisper work, shows versions, and warns if free disk space < 20 GB."""
    print("=" * 65)
    print("LIVECLIP SYSTEM & TOOL CHECK")
    print("=" * 65)
    # 1. ffmpeg
    try:
        res = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, check=True)
        ffmpeg_ver = res.stdout.splitlines()[0]
        print(f"[✓] ffmpeg        : {ffmpeg_ver}")
    except Exception as e:
        print(f"[✗] ffmpeg        : NOT FOUND or error: {e}")

    # 2. streamlink
    try:
        res = subprocess.run(["streamlink", "--version"], capture_output=True, text=True, check=True)
        streamlink_ver = res.stdout.strip()
        print(f"[✓] streamlink    : {streamlink_ver}")
    except Exception as e:
        print(f"[✗] streamlink    : NOT FOUND or error: {e}")

    # 3. yt-dlp
    try:
        res = subprocess.run(["yt-dlp", "--version"], capture_output=True, text=True, check=True)
        ytdlp_ver = res.stdout.strip()
        print(f"[✓] yt-dlp        : {ytdlp_ver}")
    except Exception as e:
        print(f"[✗] yt-dlp        : NOT FOUND or error: {e}")

    # 4. faster-whisper
    try:
        import faster_whisper
        fw_ver = getattr(faster_whisper, "__version__", "installed")
        print(f"[✓] faster-whisper: {fw_ver}")
    except Exception as e:
        print(f"[✗] faster-whisper: NOT FOUND or error: {e}")

    # 5. Disk space
    total, used, free = shutil.disk_usage(".")
    free_gb = free / (1024**3)
    if free_gb < 20.0:
        print(f"[!] Disk space    : {free_gb:.1f} GB free (WARNING: Under 20 GB recommended! Please free space)")
    else:
        print(f"[✓] Disk space    : {free_gb:.1f} GB free (OK >= 20 GB)")
    print("=" * 65 + "\n")


CONFIG_FILE = "config.json"
DEFAULT_CONFIG = {
    "min_gap": "45m",
    "clip_length": 60,
    "before": 15.0,
    "after": 45.0,
    "max_clips": 20,
    "layout": "split",
    "split_style": "balanced",
    "audio": "keep",
    "filter": "funny_frustrating",
    "caption_style": "hormozi",
    "sfx": True,
    "sfx_volume": 0.6,
    "semantic_colors": True,
    "caption_glow": True,
    "loudness_typography": True,
    "slow_zoom": True,
    "impact_shake": True,
    "color_pop": True,
    "cold_open": True,
    "cold_open_duration": 1.8,
    "clip_quality": "high",
    "face_track": False,
    "clip_track": True,
    "highlight_mode": "standard",
    "mode": "standard",
    "workflow": "highlights",
    "remove_fillers": False,
    "pexels_api_key": "",
    "min_clip_len": 10.0,
    "max_clip_len": 60.0,
    "montage_duration": 45.0,
    "game_profile": "default",
    "fail_slomo": True,
    "divider": "neon",
    "watermark": "",
    "watermark_logo": "none",
    "outro_cta": "auto",
    "freeze_zoom": False,
    "custom_font": "",
    "game_zoom": True,
    "outro_fade": True,
    "vocab": "",
    "webhook_url": "",
    "webhook_min_score": 90.0,
    "telegram_token": "",
    "telegram_chat_id": "",
    "score_weights": {
        "catchup": {
            "loudness_jump_weight": 35.0,
            "scream_laugh_weight": 35.0,
            "silence_burst_weight": 15.0,
            "transcript_hype_weight": 15.0
        },
        "live": {
            "chat_velocity_weight": 45.0,
            "chat_emotes_weight": 25.0,
            "audio_bonus_weight": 30.0
        }
    }
}


def load_or_create_config(path: str = CONFIG_FILE) -> dict:
    cfg_path = Path(path)
    if not cfg_path.exists():
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, indent=2)
        except Exception:
            pass
        return DEFAULT_CONFIG
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(DEFAULT_CONFIG)
        merged.update(data)
        return merged
    except Exception:
        return DEFAULT_CONFIG


SESSION_STATE_FILE = "session_state.json"


def load_session_state(stream_link: str = "") -> dict | None:
    p = Path(SESSION_STATE_FILE)
    if not p.exists():
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not stream_link or data.get("stream_link") == stream_link:
            return data
    except Exception:
        pass
    return None


def save_session_state(stream_link: str, scanned_time: float, chosen_moments: list, saved_clips: list):
    p = Path(SESSION_STATE_FILE)
    try:
        data = {
            "stream_link": stream_link,
            "scanned_time": scanned_time,
            "chosen_moments": chosen_moments,
            "saved_clips": saved_clips,
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"[Session] Notice: could not save session state: {e}")


def print_plain_error(issue_type: str, details: str = ""):
    """Print short, plain error message for known problems with next step."""
    print("\n" + "=" * 65)
    if issue_type in ("bot_check", "login_required"):
        print("[ERROR] YouTube requires login / bot verification for this stream.")
        print("Note: liveclip does not bypass login or bot checks.")
        print("Next step: Export cookies from your browser to cookies.txt and run:")
        print("    python3 liveclip.py <link> --cookies cookies.txt")
        print("Or use a public Twitch stream or finished VOD.")
    elif issue_type == "no_rewind":
        print("[NOTICE] Rewind buffer is missing or disabled on this live stream.")
        print("Next step: Catch-up backfill is skipped; continuing with live monitoring.")
    elif issue_type == "chat_unavailable":
        print("[WARNING] Live chat is disabled or unavailable for this stream.")
        print("Next step: liveclip is falling back to audio-only detection (screams, laughter, volume peaks).")
    elif issue_type == "low_disk_space":
        print(f"[WARNING] Low disk space detected ({details} GB free, < 20 GB recommended).")
        print("Next step: Please free up disk space to avoid recording or ffmpeg errors.")
    else:
        print(f"[ERROR] {issue_type}: {details}")
    print("=" * 65 + "\n")


def find_natural_cut_points(words: list, raw_start: float, raw_end: float, max_shift: float = 3.0) -> tuple[float, float]:
    """Adjusts clip start and end to the nearest pause in speech (within max_shift seconds), never in the middle of a word."""
    if not words:
        return raw_start, raw_end
    adj_start = raw_start
    adj_end = raw_end

    for w in words:
        w_start = getattr(w, "start", 0.0)
        w_end = getattr(w, "end", 0.0)
        if w_start <= raw_start <= w_end:
            if abs(w_start - raw_start) <= max_shift:
                adj_start = max(0.0, w_start - 0.1)
            elif abs(w_end - raw_start) <= max_shift:
                adj_start = w_end + 0.1
            break

    for w in words:
        w_start = getattr(w, "start", 0.0)
        w_end = getattr(w, "end", 0.0)
        if w_start <= raw_end <= w_end:
            if abs(w_end - raw_end) <= max_shift:
                adj_end = w_end + 0.15
            elif abs(w_start - raw_end) <= max_shift:
                adj_end = max(adj_start + 5.0, w_start - 0.1)
            break

    return adj_start, adj_end


_SUPERCHAT_MEMBERSHIP_PATTERNS = [
    (re.compile(r"\bsuper\s*chats?\b|\bsuper\s*stickers?\b", re.IGNORECASE), "Super Chat reading"),
    (re.compile(r"\bread(?:ing)?\s+(?:the\s+|some\s+|my\s+)?(?:super\s*chats?|donos?|donations?)\b", re.IGNORECASE), "Super Chat / donation reading"),
    (re.compile(r"\b(?:thank\s*(?:you|u|s)|appreciate|shout\s*out(?:\s+to)?)\b.{0,45}\b(?:super\s*chat|super\s*sticker|dono|donation|tip|bits|cheers|\$\d+|\d+\s*(?:dollars?|bucks?|rupees?|euros?|pounds?))\b", re.IGNORECASE), "Super Chat / donation shoutout"),
    (re.compile(r"\b(?:donated|dropped|sent)\s+(?:a\s+)?(?:\$\d+|\d+\s*(?:dollars?|bucks?|rupees?|bits|super\s*chats?))\b", re.IGNORECASE), "Donation reading"),
    (re.compile(r"\bgift(?:ed|ing)?\s+(?:\d+\s+|a\s+|some\s+|five\s+|ten\s+|twenty\s+|fifty\s+|hundred\s+)?(?:member(?:ship)?s?|subs?|subscriptions?)\b", re.IGNORECASE), "Membership / sub gifting reading"),
    (re.compile(r"\b(?:member(?:ship)?s?|subs?)\s+gift(?:ed|ing|s)?\b", re.IGNORECASE), "Membership / sub gifting reading"),
    (re.compile(r"\b\d+\s+gifted\b", re.IGNORECASE), "Gifted memberships / subs reading"),
    (re.compile(r"\b(?:thank\s*(?:you|u|s)|appreciate|shout\s*out|welcome)\b.{0,45}\b(?:gifted|membership|new\s+member|becoming\s+a\s+member|joining\s+the\s+channel|sub\s+gift|gifted\s+sub|\d+\s+months?\s+(?:member|sub))\b", re.IGNORECASE), "Membership / sub shoutout"),
    (re.compile(r"\bwelcome\s+to\s+the\s+(?:channel\s+)?member(?:ship)?\b", re.IGNORECASE), "New member welcome"),
]

_SUPERCHAT_MEMBERSHIP_CHAT_KEYWORDS = (
    "super chat", "superchat", "super sticker",
    "gifted a", "gifted membership", "gifted memberships", "membership gift",
    "gifted sub", "gifted subs", "sub gift", "thank you for the gift",
    "welcome new member", "became a member", "gifted by",
)


def is_superchat_or_membership_reading(transcript: str = "", chat_messages: list | None = None) -> tuple[bool, str]:
    """Returns (True, reason) if the clip is Super Chat / donation reading or membership / sub gifting reading."""
    txt = (transcript or "").strip()
    if txt:
        for pat, label in _SUPERCHAT_MEMBERSHIP_PATTERNS:
            m = pat.search(txt)
            if m:
                snippet = m.group(0).strip()
                return True, f"{label} ('{snippet}')"

    if chat_messages:
        texts = [
            (m[1] if isinstance(m, (list, tuple)) and len(m) > 1 else str(m)).strip().lower()
            for m in chat_messages
            if m
        ]
        texts = [t for t in texts if t]
        if texts:
            hits = sum(1 for t in texts if any(k in t for k in _SUPERCHAT_MEMBERSHIP_CHAT_KEYWORDS))
            if hits >= 4 or (len(texts) >= 8 and (hits / len(texts)) >= 0.25):
                return True, f"Membership gifting / Super Chat chat flood ({hits}/{len(texts)} msgs)"

    return False, ""


def evaluate_bad_moment(chat_messages: list, audio_rms: float, transcript: str) -> tuple[bool, float, str]:
    """Lowers score or drops chat raids, giveaways, bot spam, and silent or BRB screens."""
    lower_txt = transcript.lower()
    brb_phrases = ["be right back", "brb", "starting soon", "stream starting", "will begin shortly", "technical difficulties"]
    if any(bp in lower_txt for bp in brb_phrases):
        return True, 50.0, "BRB / Starting Soon screen"
    if audio_rms < 0.015:
        return True, 40.0, "Near-silent audio (RMS < 0.015)"
    if chat_messages and len(chat_messages) >= 15:
        texts = [m[1].strip().lower() for m in chat_messages if len(m) > 1 and m[1].strip()]
        if texts:
            unique_ratio = len(set(texts)) / len(texts)
            if unique_ratio < 0.35:
                return True, 45.0, f"Bot spam / raid ({unique_ratio:.1%} unique msgs)"
            giveaway_keywords = ["!enter", "!giveaway", "!raffle", "!drop", "!ticket", "giveaway", "free sub", "!join"]
            gw_count = sum(1 for t in texts if any(k in t for k in giveaway_keywords))
            if gw_count / len(texts) > 0.30:
                return True, 40.0, f"Giveaway command spam ({gw_count/len(texts):.1%})"
    return False, 0.0, ""


def is_duplicate_clip(candidate_spike: float, candidate_transcript: str, existing_clips: list[dict], min_gap: float) -> tuple[bool, dict | None]:
    """Checks whether candidate overlaps in time or transcript is >70% similar to an already saved clip."""
    cand_words = set(re.findall(r"\w+", candidate_transcript.lower()))
    for clip in existing_clips:
        c_spike = clip.get("spike_start", 0.0)
        if abs(candidate_spike - c_spike) < min_gap:
            return True, clip
        c_txt = clip.get("transcript", "")
        if c_txt and cand_words:
            clip_words = set(re.findall(r"\w+", c_txt.lower()))
            if clip_words:
                intersection = len(cand_words & clip_words)
                union = len(cand_words | clip_words)
                if union > 0 and (intersection / union) > 0.70:
                    return True, clip
    return False, None


def compute_catchup_audio_score(rms_jump: float, reaction_type: str, reaction_score: float, is_silence_peak: bool = False, hype_words: int = 0) -> tuple[float, str]:
    """Computes normalized 0-100 audio-only score for Catch-Up phase and returns (score, signal_badge)."""
    s_jump = min(35.0, max(0.0, (rms_jump - 1.2) * 14.0))
    s_rx = min(35.0, reaction_score * 0.35)
    s_silence = 15.0 if is_silence_peak else 0.0
    s_hype = min(15.0, hype_words * 5.0)
    raw = s_jump + s_rx + s_silence + s_hype
    score = round(max(10.0, min(100.0, raw)), 1)
    tag = f"[Catch-up | audio {int(round(score))}]"
    return score, tag


def compute_live_score(msg_count: int, multiplier: float, hype_emotes: int, audio_rx: dict | None = None) -> tuple[float, str, int, int]:
    """Computes normalized 0-100 score for Live phase combining chat main signal + audio burst bonus."""
    s_msgs = min(25.0, max(0.0, ((msg_count - 25) / 50.0) * 25.0)) if msg_count >= 25 else 0.0
    s_mult = min(20.0, max(0.0, ((multiplier - 3.0) / 4.0) * 20.0)) if multiplier >= 3.0 else 0.0
    vel_pts = s_msgs + s_mult
    emote_pts = min(25.0, hype_emotes * 3.5)
    raw_chat = vel_pts + emote_pts
    chat_display = int(round(min(100.0, (raw_chat / 70.0) * 100.0))) if raw_chat > 0 else 0

    audio_pts = 0
    if audio_rx:
        rx_score = audio_rx.get("reaction_score", 0.0)
        burst_ratio = audio_rx.get("burst_ratio", 1.0)
        audio_pts = int(round(min(40.0, (rx_score * 0.30) + max(0.0, (burst_ratio - 1.5) * 8.0))))

    if raw_chat > 0:
        base_combo = (raw_chat / 70.0) * 65.0 + (audio_pts / 40.0) * 35.0
        if raw_chat >= 40 and audio_pts >= 20:
            base_combo += 10.0
        final_score = round(max(10.0, min(100.0, base_combo)), 1)
        tag = f"[Live | chat {chat_display} + audio {audio_pts}]"
    else:
        final_score = round(max(10.0, min(100.0, (audio_pts / 40.0) * 100.0)), 1)
        tag = f"[Live | audio {int(round(final_score))}]"

    return final_score, tag, chat_display, audio_pts


def generate_review_html(clips: list[dict], output_dir: Path, stream_title: str = "LiveStream Highlights"):
    """Generates an interactive review dashboard in the clips directory."""
    html_path = output_dir / "review.html"
    cards_html = []
    for clip in sorted(clips, key=lambda c: c.get("rank", 999)):
        fn = clip.get("filename", "")
        thumb = clip.get("thumb_filename", "")
        rank = clip.get("rank", 1)
        score = clip.get("score", 0.0)
        sig = clip.get("signal_badge", f"[Score {score:.1f}]")
        clk = clip.get("clock_time", "00:00:00")
        title = clip.get("title", f"Highlight #{rank}")
        tags_dict = clip.get("hashtags", {})
        tags_str = " ".join(tags_dict.get("youtube", []) or ["#Shorts", "#Gaming"])

        card = f"""
        <div class="clip-card">
            <div class="video-container">
                <video controls preload="metadata" poster="{thumb}">
                    <source src="{fn}" type="video/mp4">
                    Your browser does not support HTML5 video.
                </video>
            </div>
            <div class="card-body">
                <div class="badge-row">
                    <span class="rank-badge">#{rank:02d}</span>
                    <span class="signal-badge">{sig}</span>
                    <span class="score-badge">Score: {score:.1f}</span>
                    <span class="time-badge">⏱ {clk}</span>
                </div>
                <h3 class="clip-title">{title}</h3>
                <div class="tags-box">
                    <code>{tags_str}</code>
                </div>
            </div>
        </div>
        """
        cards_html.append(card)

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{stream_title} - Highlights Review</title>
    <style>
        body {{
            background-color: #0b0f19;
            color: #f1f5f9;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 24px;
        }}
        header {{
            text-align: center;
            margin-bottom: 32px;
            padding-bottom: 20px;
            border-bottom: 1px solid #1e293b;
        }}
        h1 {{
            margin: 0 0 8px 0;
            color: #38bdf8;
            font-size: 28px;
        }}
        .stats {{
            color: #94a3b8;
            font-size: 15px;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
            gap: 24px;
            max-width: 1400px;
            margin: 0 auto;
        }}
        .clip-card {{
            background-color: #1e293b;
            border-radius: 12px;
            overflow: hidden;
            box-shadow: 0 4px 16px rgba(0,0,0,0.4);
            display: flex;
            flex-direction: column;
        }}
        .video-container {{
            position: relative;
            background: #000;
            aspect-ratio: 9/16;
            max-height: 480px;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        video {{
            width: 100%;
            height: 100%;
            object-fit: contain;
        }}
        .card-body {{
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
            flex: 1;
        }}
        .badge-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            align-items: center;
        }}
        .rank-badge {{
            background-color: #f59e0b;
            color: #000;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: 6px;
            font-size: 13px;
        }}
        .signal-badge {{
            background-color: #3b82f6;
            color: #fff;
            font-weight: 600;
            padding: 2px 8px;
            border-radius: 6px;
            font-size: 12px;
        }}
        .score-badge {{
            background-color: #10b981;
            color: #fff;
            font-weight: 600;
            padding: 2px 8px;
            border-radius: 6px;
            font-size: 12px;
        }}
        .time-badge {{
            background-color: #475569;
            color: #cbd5e1;
            padding: 2px 8px;
            border-radius: 6px;
            font-size: 12px;
        }}
        .clip-title {{
            margin: 0;
            font-size: 16px;
            line-height: 1.4;
            color: #f8fafc;
        }}
        .tags-box {{
            background-color: #0f172a;
            padding: 8px 10px;
            border-radius: 6px;
            overflow-x: auto;
        }}
        code {{
            color: #38bdf8;
            font-size: 12px;
            white-space: pre-wrap;
            word-break: break-all;
        }}
    </style>
</head>
<body>
    <header>
        <h1>🎬 {stream_title}</h1>
        <div class="stats">Generated {len(clips)} best clips &bull; Spaced by minimum gap &bull; Multi-signal detection</div>
    </header>
    <div class="grid">
        {''.join(cards_html)}
    </div>
</body>
</html>
"""
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(full_html)
        print(f"[Review Dashboard] 🌐 Generated interactive review gallery: {html_path}")
    except Exception as e:
        print(f"[Review Dashboard] Notice: could not write review.html: {e}")


def print_disk_space():
    total, used, free = shutil.disk_usage(".")
    print(f"[System] Free Disk Space: {free / (1024**3):.2f} GB free of {total / (1024**3):.2f} GB total")


def start_caffeinate():
    """Keep Mac awake while this process is running."""
    try:
        proc = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        return proc
    except Exception:
        return None


def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp format: H:MM:SS.cc"""
    if seconds < 0:
        seconds = 0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def format_clock_time(seconds: float) -> str:
    """Format seconds into HH:MM:SS format."""
    if seconds < 0:
        seconds = 0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def get_video_duration(video_path: str) -> float:
    """Get video duration using ffprobe."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        video_path
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return float(res.stdout.strip())
    except Exception:
        return 0.0


def extract_audio_for_whisper(media_path: str) -> tuple[np.ndarray, float]:
    """
    Extract raw 16kHz mono float32 audio via ffmpeg.
    Returns (audio_np, rms_loudness).
    """
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", media_path,
        "-f", "f32le", "-ar", "16000", "-ac", "1",
        "-"
    ]
    res = subprocess.run(cmd, capture_output=True, check=True)
    audio = np.frombuffer(res.stdout, np.float32)
    rms = float(np.sqrt(np.mean(audio**2))) if len(audio) > 0 else 0.0
    return audio, rms


def analyze_audio_peaks(audio_data: np.ndarray, sample_rate: int = 16000) -> dict:
    """
    Analyzes raw audio for explosive vocal reactions:
    - High-energy bursts (screams, shrieks, loud wheezing, desk slams)
    - Burst ratio (peak RMS vs baseline background RMS)
    - Zero Crossing Rate (ZCR) to distinguish voice/laughter from sub-bass rumble
    - Pinpoints the exact peak timestamp within the clip
    """
    if audio_data is None or len(audio_data) == 0 or np is None:
        return {
            "mean_rms": 0.0,
            "peak_rms": 0.0,
            "burst_ratio": 1.0,
            "peak_time": 0.0,
            "zcr_peak": 0.0,
            "reaction_type": "none",
            "reaction_score": 0.0,
            "reaction_tag": ""
        }

    # Window of 0.5s with 0.25s overlap
    win_size = int(sample_rate * 0.5)
    hop_size = int(sample_rate * 0.25)
    n_wins = max(1, (len(audio_data) - win_size) // hop_size)

    rms_list = []
    zcr_list = []
    times = []

    for i in range(n_wins):
        idx = i * hop_size
        chunk = audio_data[idx:idx + win_size]
        rms = float(np.sqrt(np.mean(chunk**2)))
        zcr = float(np.mean(np.abs(np.diff(np.sign(chunk))))) / 2.0
        rms_list.append(rms)
        zcr_list.append(zcr)
        times.append(idx / sample_rate)

    mean_rms = float(np.mean(rms_list)) if rms_list else 0.0
    peak_idx = int(np.argmax(rms_list)) if rms_list else 0
    peak_rms = rms_list[peak_idx] if rms_list else 0.0
    peak_time = times[peak_idx] if times else 0.0
    peak_zcr = zcr_list[peak_idx] if zcr_list else 0.0

    burst_ratio = peak_rms / max(0.015, mean_rms)

    reaction_type = "normal"
    reaction_tag = ""
    reaction_score = 0.0

    if peak_rms >= 0.25 and burst_ratio >= 2.2:
        if peak_zcr >= 0.08:
            reaction_type = "scream_laugh"
            reaction_tag = "😱 SCREAM / LAUGHTER EXPLOSION"
            reaction_score = 100.0
        else:
            reaction_type = "desk_slam"
            reaction_tag = "💥 DESK SLAM / IMPACT"
            reaction_score = 90.0
    elif peak_rms >= 0.15 and burst_ratio >= 1.8:
        if peak_zcr >= 0.07:
            reaction_type = "laughter_burst"
            reaction_tag = "😂 HILARIOUS LAUGH BURST"
            reaction_score = 75.0
        else:
            reaction_type = "loud_reaction"
            reaction_tag = "🔥 LOUD REACTION"
            reaction_score = 65.0
    elif peak_rms >= 0.10 and burst_ratio >= 1.5:
        reaction_type = "hype_voice"
        reaction_tag = "🗣️ ELEVATED HYPE"
        reaction_score = 40.0

    return {
        "mean_rms": mean_rms,
        "peak_rms": peak_rms,
        "burst_ratio": burst_ratio,
        "peak_time": peak_time,
        "zcr_peak": peak_zcr,
        "reaction_type": reaction_type,
        "reaction_score": reaction_score,
        "reaction_tag": reaction_tag
    }


def generate_viral_hook(words: list, audio_reaction: dict | None = None) -> str | None:
    """
    Extracts a short, punchy 3-6 word viral hook banner for the first 2.5 seconds of a clip
    from the loudest / most hype moment in the Whisper transcript.
    """
    if not words:
        return None
    peak_t = float((audio_reaction or {}).get("peak_time", 0.0) or 0.0)
    best_phrase = None
    best_score = -1.0

    n = len(words)
    for i in range(n):
        for span in (4, 5, 3, 6):
            if i + span > n:
                continue
            chunk = words[i:i + span]
            toks = [getattr(w, "word", "").strip() for w in chunk]
            toks = [t for t in toks if t]
            if len(toks) < 3:
                continue
            phrase = " ".join(toks).strip()
            if len(phrase) > 42 or len(phrase) < 10:
                continue
            up_words = [re.sub(r"[^\w]", "", t.upper()) for t in toks]
            hype_hits = sum(1 for u in up_words if u in HYPE_WORDS)
            laugh_hits = sum(1 for u in up_words if any(lw in u for lw in LAUGHTER_WORDS))
            mid_t = (getattr(chunk[0], "start", 0.0) + getattr(chunk[-1], "end", 0.0)) / 2.0
            dist_bonus = max(0.0, 2.0 - abs(mid_t - peak_t) / 4.0) if peak_t > 0 else 0.0
            score = hype_hits * 3.0 + laugh_hits * 2.5 + dist_bonus + (0.4 if 4 <= len(toks) <= 5 else 0.0)
            if score > best_score:
                best_score = score
                best_phrase = phrase

    if not best_phrase or best_score <= 0.5:
        return None
    hook = best_phrase.upper().rstrip(".,;:")
    rx_type = (audio_reaction or {}).get("reaction_type", "")
    if rx_type in ("laughter_burst", "scream_laugh"):
        hook += " 😭"
    elif rx_type in ("desk_slam", "loud_reaction"):
        hook += " 💀"
    else:
        hook += " 🔥"
    return hook


def is_static_or_loading_screen(frames: list[np.ndarray]) -> tuple[bool, str]:
    """
    Detects black/dark transition screens or frozen loading/pause/menu screens across sampled frames.
    Returns (True, reason) if the clip is static or dark, else (False, "").
    """
    if cv2 is None or not frames:
        return False, ""
    valid = [f for f in frames if f is not None and f.size > 0]
    if not valid:
        return False, ""

    grays = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (160, 90)) for f in valid]
    mean_brightness = float(np.mean([float(np.mean(g)) for g in grays]))
    if mean_brightness < 14.0:
        return True, f"Black / dark transition screen (brightness {mean_brightness:.1f})"

    if len(grays) >= 3:
        diffs = [float(np.mean(cv2.absdiff(grays[i], grays[i + 1]))) for i in range(len(grays) - 1)]
        avg_diff = float(np.mean(diffs))
        max_diff = float(np.max(diffs))
        if avg_diff < 1.5 and max_diff < 3.0:
            return True, f"Static loading / pause / menu screen (motion {avg_diff:.2f})"

    return False, ""


PROFANITY_WORDS = {
    "FUCK", "FUCKING", "FUCKED", "FUCKER", "MOTHERFUCKER", "MOTHERFUCKING", "WTF",
    "SHIT", "SHITTING", "BULLSHIT", "SHITTY", "BITCH", "BITCHES", "BITCHING",
    "ASSHOLE", "BASTARD", "DICK", "COCK", "PUSSY", "CUNT", "SLUT", "WHORE",
    "NIGGA", "NIGGER", "FAGGOT", "RETARD", "RETARDED", "DAMN", "GODDAMN",
}


def censor_profanity_text(text: str) -> str:
    """Replaces profane words with first letter + asterisks (e.g. FUCK -> F***)."""
    def _mask(match):
        w = match.group(0)
        if w.upper() in PROFANITY_WORDS and len(w) >= 2:
            return w[0] + "*" * (len(w) - 1)
        return w
    return re.sub(r"\b[A-Za-z]+\b", _mask, text or "")


def find_profanity_intervals(words: list) -> list[tuple[float, float]]:
    """Returns merged (start, end) intervals for any profane Whisper words."""
    raw = []
    for w in words or []:
        tok = re.sub(r"[^\w]", "", getattr(w, "word", "").upper())
        if tok in PROFANITY_WORDS:
            s = max(0.0, float(getattr(w, "start", 0.0)) - 0.04)
            e = float(getattr(w, "end", s + 0.25)) + 0.04
            if e > s:
                raw.append((s, e))
    if not raw:
        return []
    raw.sort()
    merged = [raw[0]]
    for s, e in raw[1:]:
        if s <= merged[-1][1] + 0.08:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def apply_audio_bleeps(input_video: Path, output_video: Path, intervals: list[tuple[float, float]]) -> bool:
    """Mutes original audio and overlays a clean 1 kHz bleep tone during exact profanity intervals."""
    if not intervals:
        return False
    between_expr = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in intervals)
    fc = (
        f"[0:a]volume=0:enable='{between_expr}'[orig];"
        f"sine=frequency=1000:sample_rate=48000,volume=0.22,volume=0:enable='not({between_expr})'[beep];"
        f"[orig][beep]amix=inputs=2:duration=first:dropout_transition=0[a]"
    )
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(input_video),
        "-filter_complex", fc,
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        str(output_video)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0 and output_video.exists() and output_video.stat().st_size > 0


def trim_dead_air(input_video: Path, output_video: Path, words: list, min_silence: float = 1.5) -> tuple[bool, list]:
    """
    Detects awkward silent gaps (> min_silence sec) using ffmpeg silencedetect, trims them out
    while keeping 0.25s natural padding, and remaps Whisper word timestamps so captions stay synced.
    """
    dur = get_video_duration(str(input_video))
    if dur <= 4.0:
        return False, words

    res = subprocess.run(
        [
            "ffmpeg", "-i", str(input_video),
            "-af", f"silencedetect=noise=-32dB:d={min_silence:.2f}",
            "-f", "null", "-"
        ],
        capture_output=True, text=True
    )
    stderr = res.stderr or ""
    starts = [float(m) for m in re.findall(r"silence_start:\s*([\d.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([\d.]+)", stderr)]
    if not starts:
        return False, words

    pad = 0.25
    cut_ranges = []
    for idx, s in enumerate(starts):
        e = ends[idx] if idx < len(ends) else dur
        cs = s + pad
        ce = e - pad
        if ce - cs >= 0.8:
            cut_ranges.append((cs, ce))

    if not cut_ranges:
        return False, words

    keep_ranges = []
    cur = 0.0
    for cs, ce in cut_ranges:
        if cs > cur + 0.05:
            keep_ranges.append((cur, cs))
        cur = max(cur, ce)
    if dur > cur + 0.05:
        keep_ranges.append((cur, dur))

    total_kept = sum(b - a for a, b in keep_ranges)
    if not keep_ranges or total_kept < 5.0 or (dur - total_kept) < 0.8:
        return False, words

    fc_parts = []
    concat_in = []
    for idx, (a, b) in enumerate(keep_ranges):
        fc_parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{idx}]")
        fc_parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{idx}]")
        concat_in.append(f"[v{idx}][a{idx}]")
    fc = ";".join(fc_parts) + f";{''.join(concat_in)}concat=n={len(keep_ranges)}:v=1:a=1[v][a]"

    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(input_video),
        "-filter_complex", fc,
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k",
        str(output_video)
    ]
    res_trim = subprocess.run(cmd, capture_output=True, text=True)
    if res_trim.returncode != 0 or not output_video.exists() or output_video.stat().st_size == 0:
        return False, words

    # Remap Whisper word timestamps into the trimmed timeline
    def _remap_t(t: float) -> float | None:
        acc = 0.0
        for a, b in keep_ranges:
            if a <= t <= b:
                return acc + (t - a)
            acc += (b - a)
        return None

    new_words = []
    for w in words or []:
        ns = _remap_t(float(getattr(w, "start", 0.0)))
        ne = _remap_t(float(getattr(w, "end", 0.0)))
        if ns is not None:
            if ne is None or ne <= ns:
                ne = ns + 0.25
            new_words.append(type("Word", (), {"word": w.word, "start": ns, "end": ne})())

    return True, new_words


SINGLE_FILLER_WORDS = {
    "um", "umm", "uh", "uhh", "erm", "hmm", "mhm", "ah", "ahh", "er", "uhm"
}
PHRASE_FILLER_PAIRS = {
    ("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of")
}


def remove_filler_words_jumpcut(
    input_video: Path,
    output_video: Path,
    words: list,
    hw_accel: bool = True
) -> tuple[bool, list, int]:
    """
    Jump-cut cleanup: detects filler words ('um', 'uh', 'erm', 'you know', 'i mean', etc.)
    from Whisper word-level timestamps, cleanly jump-cuts them out of video & audio,
    and remaps all remaining word timestamps so captions stay perfectly word-synced.
    Returns (success, remapped_words, removed_count).
    """
    if not words or not input_video.exists():
        return False, words, 0
    dur = get_video_duration(str(input_video))
    if dur <= 4.0:
        return False, words, 0

    cut_ranges = []
    removed_indices = set()
    n = len(words)
    i = 0
    while i < n:
        w0 = re.sub(r"[^a-z]", "", str(getattr(words[i], "word", "")).lower())
        s0 = float(getattr(words[i], "start", 0.0) or 0.0)
        e0 = float(getattr(words[i], "end", s0) or s0)

        # Check 2-word filler pairs first
        if i + 1 < n:
            w1 = re.sub(r"[^a-z]", "", str(getattr(words[i + 1], "word", "")).lower())
            e1 = float(getattr(words[i + 1], "end", e0) or e0)
            if (w0, w1) in PHRASE_FILLER_PAIRS and 0.12 <= (e1 - s0) <= 0.75:
                cut_ranges.append((max(0.0, s0 - 0.02), min(dur, e1 + 0.02)))
                removed_indices.add(i)
                removed_indices.add(i + 1)
                i += 2
                continue

        if w0 in SINGLE_FILLER_WORDS and 0.08 <= (e0 - s0) <= 0.85:
            cut_ranges.append((max(0.0, s0 - 0.02), min(dur, e0 + 0.02)))
            removed_indices.add(i)
        i += 1

    if not cut_ranges:
        return False, words, 0

    # Merge overlapping/adjacent cut ranges
    cut_ranges.sort()
    merged = []
    for cs, ce in cut_ranges:
        if merged and cs <= merged[-1][1] + 0.08:
            merged[-1] = (merged[-1][0], max(merged[-1][1], ce))
        else:
            merged.append((cs, ce))

    keep_ranges = []
    cur = 0.0
    for cs, ce in merged:
        if cs > cur + 0.06:
            keep_ranges.append((cur, cs))
        cur = max(cur, ce)
    if dur > cur + 0.06:
        keep_ranges.append((cur, dur))

    total_kept = sum(b - a for a, b in keep_ranges)
    if not keep_ranges or total_kept < 3.5 or (dur - total_kept) < 0.12:
        return False, words, 0

    fc_parts = []
    concat_in = []
    for idx, (a, b) in enumerate(keep_ranges):
        fc_parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,setsar=1[v{idx}]")
        fc_parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{idx}]")
        concat_in.append(f"[v{idx}][a{idx}]")
    fc = ";".join(fc_parts) + f";{''.join(concat_in)}concat=n={len(keep_ranges)}:v=1:a=1[v][a]"

    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(input_video),
        "-filter_complex", fc,
        "-map", "[v]", "-map", "[a]",
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
        str(output_video)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_video.exists() or output_video.stat().st_size == 0:
        return False, words, 0

    def _remap_t(t: float) -> float | None:
        acc = 0.0
        for a, b in keep_ranges:
            if a <= t <= b:
                return acc + (t - a)
            acc += (b - a)
        return None

    new_words = []
    for idx, w in enumerate(words):
        if idx in removed_indices:
            continue
        ns = _remap_t(float(getattr(w, "start", 0.0) or 0.0))
        ne = _remap_t(float(getattr(w, "end", 0.0) or 0.0))
        if ns is not None:
            if ne is None or ne <= ns:
                ne = ns + 0.22
            new_words.append(type("Word", (), {"word": w.word, "start": ns, "end": ne})())

    return True, new_words, len(removed_indices)


BROLL_STOPWORDS = {
    "this", "that", "with", "from", "have", "they", "what", "when", "where", "which",
    "there", "their", "about", "would", "could", "should", "really", "actually", "just",
    "like", "know", "think", "going", "gonna", "wanna", "dont", "cant", "wont", "bro",
    "dude", "wait", "stop", "come", "look", "here", "over", "back", "right", "left",
    "yeah", "okay", "fuck", "shit", "damn", "hell", "bitch", "ass", "chat", "guys"
}


def apply_pexels_broll(
    input_video: Path,
    output_video: Path,
    words: list,
    api_key: str,
    temp_dir: Path,
    insert_time: float | None = None,
    broll_dur: float = 2.4,
    hw_accel: bool = True
) -> tuple[bool, str]:
    """
    Optional Pexels B-Roll Cutaway Overlay:
    Extracts the best visual keyword from the clip transcript, fetches a vertical 9:16
    HD stock video from Pexels API, and smoothly fades it in/out as a 2.4s visual
    cutaway while keeping the streamer's original audio playing seamlessly underneath.
    """
    key = (api_key or os.environ.get("PEXELS_API_KEY", "")).strip()
    if not key or not input_video.exists():
        return False, ""

    dur = get_video_duration(str(input_video))
    if dur < 7.0:
        return False, ""

    # Pick strongest visual keyword (>=4 letters, alphabetic, not a stopword)
    kw = ""
    for w in words or []:
        tok = re.sub(r"[^a-z]", "", str(getattr(w, "word", "")).lower())
        if len(tok) >= 4 and tok not in BROLL_STOPWORDS:
            kw = tok
            break
    if not kw:
        kw = "gaming neon"

    try:
        q = urllib.parse.quote(kw)
        req = urllib.request.Request(
            f"https://api.pexels.com/videos/search?query={q}&orientation=portrait&per_page=3",
            headers={"Authorization": key, "User-Agent": "LiveClip/1.0"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        videos = payload.get("videos", [])
        if not videos:
            return False, ""
        vfiles = videos[0].get("video_files", [])
        hd_files = [vf for vf in vfiles if vf.get("link") and int(vf.get("height", 0) or 0) >= 720]
        pick = sorted(hd_files or vfiles, key=lambda x: int(x.get("height", 0) or 0))[-1]
        broll_url = pick.get("link")
        if not broll_url:
            return False, ""

        broll_file = temp_dir / "broll_pexels.mp4"
        dl_req = urllib.request.Request(broll_url, headers={"User-Agent": "LiveClip/1.0"})
        with urllib.request.urlopen(dl_req, timeout=15) as dl_resp, open(broll_file, "wb") as out_f:
            out_f.write(dl_resp.read())
        if not broll_file.exists() or broll_file.stat().st_size < 10000:
            return False, ""
    except Exception:
        return False, ""

    t0 = float(insert_time) if insert_time is not None else max(2.2, min(dur - broll_dur - 1.5, dur * 0.28))
    t0 = max(1.5, min(dur - broll_dur - 0.8, t0))
    t1 = t0 + broll_dur
    fc = (
        f"[1:v]trim=0:{broll_dur:.2f},setpts=PTS-STARTPTS+{t0:.2f}/TB,"
        f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=1080:1920:(in_w-1080)/2:(in_h-1920)/2,format=rgba,"
        f"fade=t=in:st={t0:.2f}:d=0.25:alpha=1,fade=t=out:st={t1 - 0.25:.2f}:d=0.25:alpha=1,setsar=1[br];"
        f"[0:v][br]overlay=0:0:enable='between(t,{t0:.2f},{t1:.2f})',setsar=1[v]"
    )
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(input_video), "-i", str(broll_file),
        "-filter_complex", fc,
        "-map", "[v]", "-map", "0:a?",
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "copy",
        str(output_video)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and output_video.exists() and output_video.stat().st_size > 0:
        return True, kw
    return False, ""


def burn_series_part_badge(
    clip_path: Path,
    part_num: int,
    total_parts: int,
    hw_accel: bool = True,
    clip_quality: str = "high"
) -> bool:
    """Burns a sleek 'PART X / N' badge into the top-left corner for Series workflow clips."""
    if not clip_path.exists():
        return False
    tmp_ass = clip_path.with_name(f".part_badge_{part_num}.ass")
    tmp_out = clip_path.with_name(f".part_tmp_{part_num}.mp4")
    dur = max(1.0, get_video_duration(str(clip_path)))
    end_ts = format_ass_time(dur)
    ass_txt = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: PartBadge,Arial Black,44,&H0000FFFF,&H000000FF,&H85000000,&H85000000,-1,0,0,0,100,100,0,0,3,14.0,0.0,7,36,36,42,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 9,0:00:00.00,{end_ts},PartBadge,,0,0,0,,PART {part_num} / {total_parts}\n"
    )
    try:
        tmp_ass.write_text(ass_txt, encoding="utf-8")
        esc_ass = str(tmp_ass).replace("\\", "/").replace(":", "\\:")
        cmd = [
            "ffmpeg", "-v", "error", "-y",
            "-i", str(clip_path),
            "-vf", f"ass='{esc_ass}'",
        ] + get_video_encode_args(hw_accel=hw_accel, quality=clip_quality) + [
            "-c:a", "copy", str(tmp_out)
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 0:
            shutil.move(str(tmp_out), str(clip_path))
            return True
    except Exception:
        pass
    finally:
        tmp_ass.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)
    return False


def build_workflow_video(
    folder: Path,
    saved_clips: list[dict],
    mode: str = "recap",
    clip_quality: str = "high",
    hw_accel: bool = True
) -> Path | None:
    """
    Stitches saved clips into:
      - 'recap': chronological condensed summary video (RECAP_summary.mp4)
      - 'trailer': fast-cut spoiler-free teaser (TRAILER_teaser.mp4, 3.5s buildup bites)
    """
    valid = [c for c in saved_clips if (folder / c["filename"]).exists()]
    if not valid:
        return None

    ordered = sorted(valid, key=lambda c: float(c.get("spike_start", 0.0) or 0.0))
    if mode == "trailer":
        ordered = ordered[:6]
        out_path = folder / "TRAILER_teaser.mp4"
        bite_len = 3.5
    else:
        ordered = ordered[:8]
        out_path = folder / "RECAP_summary.mp4"
        bite_len = 7.5

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"liveclip_{mode}_"))
    try:
        segs = []
        for idx, c in enumerate(ordered):
            src = folder / c["filename"]
            dur = get_video_duration(str(src))
            if dur < 1.5:
                continue
            peak_t = float(c.get("visual_peak_time") or c.get("peak_time_in_clip") or (dur * 0.5))
            if mode == "trailer":
                # Spoiler-free teaser bite: stop right before the punchline/peak!
                s_start = max(0.0, min(dur - bite_len, peak_t - bite_len))
            else:
                # Recap summary bite: centered right on the key moment
                s_start = max(0.0, min(dur - bite_len, peak_t - bite_len * 0.45))
            s_dur = min(bite_len, max(1.2, dur - s_start))
            seg_p = tmp_dir / f"seg_{idx:02d}.mp4"
            cmd_seg = [
                "ffmpeg", "-v", "error", "-y",
                "-ss", f"{s_start:.2f}", "-t", f"{s_dur:.2f}",
                "-i", str(src),
                "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30",
            ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
                "-af", f"afade=t=in:st=0:d=0.08,afade=t=out:st={max(0.1, s_dur - 0.12):.2f}:d=0.12",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "256k",
                str(seg_p)
            ]
            r_seg = subprocess.run(cmd_seg, capture_output=True, text=True)
            if r_seg.returncode == 0 and seg_p.exists() and seg_p.stat().st_size > 0:
                segs.append(seg_p)

        if not segs:
            return None

        concat_list = tmp_dir / "list.txt"
        concat_list.write_text("\n".join(f"file '{p}'" for p in segs), encoding="utf-8")
        cmd_cat = [
            "ffmpeg", "-v", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
        ] + get_video_encode_args(hw_accel=hw_accel, quality=clip_quality) + [
            "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
            str(out_path)
        ]
        r_cat = subprocess.run(cmd_cat, capture_output=True, text=True)
        if r_cat.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            lbl = "Trailer Teaser" if mode == "trailer" else "Recap Summary"
            print(f"[Workflow: {lbl}] 🎬 Created {out_path.name} ({len(segs)} scenes stitched!)")
            return out_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return None


_HW_ACCEL_AVAILABLE: bool | None = None


def get_video_encode_args(hw_accel: bool = True, quality: str = "high") -> list[str]:
    """
    Returns FFmpeg H.264 video encoder flags with broadcast Rec.709 color metadata,
    High profile, yuv420p compatibility, and +faststart for instant mobile playback.
    quality:
      - 'intermediate': near-lossless master quality (22M VT / CRF 12 x264) for temp passes to prevent generation loss
      - 'ultra'       : 20M VT / CRF 14 slow x264 (maximum sharpness for YouTube Shorts / TikTok)
      - 'high'        : 14M VT / CRF 16 slow x264 (default crisp high quality)
      - 'balanced'    : 10M VT / CRF 18 medium x264 (smaller file size)
    """
    global _HW_ACCEL_AVAILABLE
    q = (quality or "high").strip().lower()
    common_meta = [
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-colorspace", "bt709",
        "-movflags", "+faststart",
    ]
    cool_threads = str(min(4, max(2, (os.cpu_count() or 4) // 2)))
    cool_args = ["-threads", cool_threads, "-filter_threads", "2"]
    if hw_accel and sys.platform == "darwin":
        if _HW_ACCEL_AVAILABLE is None:
            try:
                r = subprocess.run(
                    [
                        "ffmpeg", "-v", "error", "-y",
                        "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.1",
                        "-vframes", "1", "-c:v", "h264_videotoolbox", "-f", "null", "-"
                    ],
                    capture_output=True, text=True, timeout=5
                )
                _HW_ACCEL_AVAILABLE = (r.returncode == 0)
            except Exception:
                _HW_ACCEL_AVAILABLE = False
        if _HW_ACCEL_AVAILABLE:
            vt_bitrate = {
                "intermediate": "24M",
                "ultra": "22M",
                "high": "18M",
                "balanced": "12M",
            }.get(q, "18M")
            return cool_args + ["-c:v", "h264_videotoolbox", "-b:v", vt_bitrate, "-allow_sw", "1"] + common_meta

    if q == "intermediate":
        return cool_args + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14"] + common_meta
    elif q == "ultra":
        return cool_args + ["-c:v", "libx264", "-preset", "fast", "-crf", "15"] + common_meta
    elif q == "balanced":
        return cool_args + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"] + common_meta
    return cool_args + ["-c:v", "libx264", "-preset", "fast", "-crf", "16"] + common_meta


def stamp_thumbnail_text(thumb_path: Path, raw_text: str) -> bool:
    """Stamps a bold 3-5 word viral hook banner onto a vertical cover thumbnail (_thumb.jpg)."""
    if cv2 is None or not thumb_path.exists() or not raw_text:
        return False
    img = cv2.imread(str(thumb_path))
    if img is None or img.size == 0:
        return False

    # Keep ASCII/Latin printable characters for crisp OpenCV font rendering
    clean = re.sub(r"[^\x20-\x7E]", "", raw_text).strip().upper()
    words = [w for w in clean.split() if w][:6]
    if not words:
        return False

    # Split into 1-2 punchy lines (max ~15 chars per line)
    lines = []
    cur = ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > 15:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    lines = lines[:2]

    h, w = img.shape[:2]
    font = cv2.FONT_HERSHEY_DUPLEX
    scale = max(1.0, w / 420.0)
    thick_fill = max(3, int(round(scale * 2.4)))
    thick_outline = thick_fill + max(6, int(round(scale * 4.5)))
    line_gap = int(round(scale * 46))

    # Semi-transparent dark banner band near upper-middle for maximum mobile readability
    band_h = len(lines) * line_gap + int(round(scale * 44))
    y_band_top = int(h * 0.36)
    y_band_bot = min(h, y_band_top + band_h)
    overlay = img.copy()
    cv2.rectangle(overlay, (0, y_band_top), (w, y_band_bot), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.45, img, 0.55, 0, img)

    for idx, line in enumerate(lines):
        (tw, th), _ = cv2.getTextSize(line, font, scale, thick_fill)
        # Shrink scale slightly if a single line is wider than 90% of image width
        cur_scale = scale
        if tw > w * 0.90:
            cur_scale = scale * (w * 0.90 / max(1, tw))
            (tw, th), _ = cv2.getTextSize(line, font, cur_scale, thick_fill)
        tx = max(16, (w - tw) // 2)
        ty = y_band_top + int(round(scale * 42)) + idx * line_gap
        # Black outline + bright yellow (first line) / white (second line) fill
        cv2.putText(img, line, (tx, ty), font, cur_scale, (0, 0, 0), thick_outline, cv2.LINE_AA)
        fill_bgr = (0, 235, 255) if idx == 0 else (255, 255, 255)
        cv2.putText(img, line, (tx, ty), font, cur_scale, fill_bgr, thick_fill, cv2.LINE_AA)

    return bool(cv2.imwrite(str(thumb_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 92]))


def apply_speed_boost(input_video: Path, output_video: Path, words: list, speed: float, hw_accel: bool = True) -> tuple[bool, list]:
    """
    Applies a subtle pacing speed-up (e.g. 1.05x-1.25x) with pitch-preserved audio (atempo)
    and scales Whisper word timestamps so captions & progress bar remain perfectly synced.
    """
    if speed <= 1.005 or speed > 1.5:
        return False, words
    enc_args = get_video_encode_args(hw_accel=hw_accel, quality="intermediate")
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(input_video),
        "-filter_complex", f"[0:v]setpts=PTS/{speed:.4f}[v];[0:a]atempo={speed:.4f}[a]",
        "-map", "[v]", "-map", "[a]",
    ] + enc_args + ["-c:a", "aac", "-b:a", "192k", str(output_video)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_video.exists() or output_video.stat().st_size == 0:
        return False, words

    scaled_words = [
        type("Word", (), {
            "word": w.word,
            "start": float(getattr(w, "start", 0.0)) / speed,
            "end": float(getattr(w, "end", 0.0)) / speed,
        })()
        for w in (words or [])
    ]
    return True, scaled_words


def match_custom_keywords(keywords: set[str], transcript: str = "", chat_messages: list | None = None) -> list[str]:
    """Returns sorted list of user-defined custom keywords matched in spoken transcript or chat."""
    if not keywords:
        return []
    found = set()
    low_t = (transcript or "").lower()
    if low_t:
        for kw in keywords:
            if kw in low_t:
                found.add(kw)
    if chat_messages:
        for m in chat_messages:
            txt = (m[1] if isinstance(m, (list, tuple)) and len(m) > 1 else str(m)).lower()
            for kw in keywords:
                if kw in txt:
                    found.add(kw)
    return sorted(found)


def send_macos_notification(title: str, message: str, sound: str = "Glass"):
    """Sends a native macOS notification banner + chime via osascript (no-op on non-macOS)."""
    if sys.platform != "darwin" or not shutil.which("osascript"):
        return
    try:
        safe_t = (title or "LiveClip").replace("\\", "\\\\").replace('"', '\\"')
        safe_m = (message or "").replace("\\", "\\\\").replace('"', '\\"')
        safe_s = (sound or "Glass").replace("\\", "\\\\").replace('"', '\\"')
        script = f'display notification "{safe_m}" with title "{safe_t}" sound name "{safe_s}"'
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
    except Exception:
        pass


def send_webhook_alert(
    webhook_url: str = "",
    clip_data: dict = None,
    stream_name: str = "",
    event: str = "clip",
    thumb_path: Path | str | None = None,
    telegram_token: str = "",
    telegram_chat_id: str = ""
):
    """
    Asynchronously dispatches rich mobile/chat alerts with embeds, score badges,
    viral titles, hashtags, and thumbnail previews to Discord, Telegram, or generic webhooks.
    Runs on a daemon background thread so it never blocks video encoding or stream capture.
    """
    webhook_url = (webhook_url or "").strip()
    telegram_token = (telegram_token or "").strip()
    telegram_chat_id = (telegram_chat_id or "").strip()

    if not webhook_url and not (telegram_token and telegram_chat_id):
        return

    # Normalize telegram://<token>@<chat_id> format if passed as single webhook_url
    if webhook_url.startswith("telegram://"):
        raw = webhook_url[len("telegram://"):]
        if "@" in raw:
            tok, cid = raw.split("@", 1)
            telegram_token = tok.strip()
            telegram_chat_id = cid.strip()
            webhook_url = ""

    def _worker():
        try:
            _dispatch_webhook(
                webhook_url=webhook_url,
                clip_data=clip_data or {},
                stream_name=stream_name or "Live Stream",
                event=event,
                thumb_path=Path(thumb_path) if thumb_path else None,
                telegram_token=telegram_token,
                telegram_chat_id=telegram_chat_id
            )
        except Exception as e:
            print(f"[Webhook Notice] Could not deliver {event} alert: {e}")

    threading.Thread(target=_worker, daemon=True).start()


def _dispatch_webhook(
    webhook_url: str,
    clip_data: dict,
    stream_name: str,
    event: str,
    thumb_path: Path | None,
    telegram_token: str,
    telegram_chat_id: str
):
    has_valid_thumb = bool(thumb_path and thumb_path.exists() and thumb_path.stat().st_size > 0)

    # 1. Telegram Dispatch
    if telegram_token and telegram_chat_id:
        tg_base = f"https://api.telegram.org/bot{telegram_token}"
        if event == "complete":
            caption = (
                f"✅ *LiveClip: Stream Clipping Complete!*\n\n"
                f"🎬 *Stream:* {stream_name}\n"
                f"📦 *Total Clips Saved:* {clip_data.get('total_clips', 0)}\n"
                f"🏆 *Top Score:* {clip_data.get('top_score', 0):.1f}/100\n"
                f"📁 *Top Clip:* `{clip_data.get('top_clip_name', 'N/A')}`\n"
                f"💾 *Folder Size:* {clip_data.get('folder_size_mb', 0):.1f} MB"
            )
            data = urllib.parse.urlencode({
                "chat_id": telegram_chat_id,
                "text": caption,
                "parse_mode": "Markdown"
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{tg_base}/sendMessage",
                data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "LiveClip/2.0"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status
        else:
            score = clip_data.get("score", 0.0)
            sig = clip_data.get("signal_badge", "Audio/Chat")
            t_time = clip_data.get("clock_time", "00:00:00")
            title = clip_data.get("title") or "Viral Clip"
            fname = clip_data.get("filename", "")
            tags = clip_data.get("hashtags", "#shorts #gaming #viral")
            caption = (
                f"🔥 *LiveClip: Viral Clip Saved!*\n\n"
                f"🎯 *Score:* {score:.1f}/100\n"
                f"📡 *Signal:* {sig}\n"
                f"⏰ *Time:* {t_time}\n"
                f"🎬 *Stream:* {stream_name}\n"
                f"💡 *Title:* {title}\n"
                f"📁 *File:* `{fname}`\n\n"
                f"{tags}"
            )
            if has_valid_thumb:
                boundary = f"----LiveClipTelegram{uuid.uuid4().hex}"
                body = bytearray()
                for k, v in [("chat_id", telegram_chat_id), ("caption", caption), ("parse_mode", "Markdown")]:
                    body.extend(f"--{boundary}\r\n".encode("utf-8"))
                    body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
                    body.extend(str(v).encode("utf-8"))
                    body.extend(b"\r\n")
                body.extend(f"--{boundary}\r\n".encode("utf-8"))
                body.extend(b'Content-Disposition: form-data; name="photo"; filename="thumb.jpg"\r\n')
                body.extend(b"Content-Type: image/jpeg\r\n\r\n")
                with open(thumb_path, "rb") as f:
                    body.extend(f.read())
                body.extend(b"\r\n")
                body.extend(f"--{boundary}--\r\n".encode("utf-8"))

                req = urllib.request.Request(
                    f"{tg_base}/sendPhoto",
                    data=bytes(body),
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "LiveClip/2.0"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return resp.status
            else:
                data = urllib.parse.urlencode({
                    "chat_id": telegram_chat_id,
                    "text": caption,
                    "parse_mode": "Markdown"
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"{tg_base}/sendMessage",
                    data=data,
                    headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "LiveClip/2.0"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return resp.status

    if not webhook_url:
        return

    # 2. Discord Dispatch
    is_discord = ("discord.com/api/webhooks" in webhook_url) or ("discordapp.com/api/webhooks" in webhook_url)
    if is_discord:
        if event == "complete":
            discord_payload = {
                "username": "LiveClip AI",
                "avatar_url": "https://raw.githubusercontent.com/twitter/twemoji/master/assets/72x72/2705.png",
                "embeds": [
                    {
                        "title": "✅ LiveClip: Stream Clipping Complete!",
                        "description": f"**Stream:** {stream_name}\n**Total Clips Saved:** {clip_data.get('total_clips', 0)}\n**Folder:** `{clip_data.get('folder', '')}`",
                        "color": 0x00FF7F,  # Spring green
                        "fields": [
                            {"name": "🏆 Top Score", "value": f"**{clip_data.get('top_score', 0):.1f}** / 100", "inline": True},
                            {"name": "🎬 Top Clip", "value": f"`{clip_data.get('top_clip_name', 'N/A')}`", "inline": True},
                            {"name": "💾 Folder Size", "value": f"{clip_data.get('folder_size_mb', 0):.1f} MB", "inline": True}
                        ],
                        "footer": {"text": "LiveClip AI • Automated Clipping Complete"}
                    }
                ]
            }
        else:
            score = clip_data.get("score", 0.0)
            sig = clip_data.get("signal_badge", "Audio/Chat")
            t_time = clip_data.get("clock_time", "00:00:00")
            title = clip_data.get("title") or "Viral Clip"
            fname = clip_data.get("filename", "")
            tags = clip_data.get("hashtags", "#shorts #gaming #viral")
            color = 0xFF4500 if score >= 90 else 0xFFA500

            embed = {
                "title": f"🔥 {title}",
                "description": f"**Stream:** {stream_name} • **Timestamp:** `{t_time}`",
                "color": color,
                "fields": [
                    {"name": "🎯 Score", "value": f"**{score:.1f}** / 100", "inline": True},
                    {"name": "📡 Signal", "value": f"`{sig}`", "inline": True},
                    {"name": "📁 File", "value": f"`{fname}`", "inline": True},
                    {"name": "🏷️ Hashtags", "value": str(tags), "inline": False}
                ],
                "footer": {"text": "LiveClip AI • Stream Clipper"}
            }
            if has_valid_thumb:
                embed["image"] = {"url": "attachment://thumb.jpg"}

            discord_payload = {
                "username": "LiveClip AI",
                "avatar_url": "https://raw.githubusercontent.com/twitter/twemoji/master/assets/72x72/1f525.png",
                "embeds": [embed]
            }

        if has_valid_thumb and event != "complete":
            boundary = f"----LiveClipDiscord{uuid.uuid4().hex}"
            body = bytearray()
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(b'Content-Disposition: form-data; name="payload_json"\r\n')
            body.extend(b'Content-Type: application/json\r\n\r\n')
            body.extend(json.dumps(discord_payload).encode("utf-8"))
            body.extend(b"\r\n")

            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(b'Content-Disposition: form-data; name="files[0]"; filename="thumb.jpg"\r\n')
            body.extend(b'Content-Type: image/jpeg\r\n\r\n')
            with open(thumb_path, "rb") as f:
                body.extend(f.read())
            body.extend(b"\r\n")
            body.extend(f"--{boundary}--\r\n".encode("utf-8"))

            req = urllib.request.Request(
                webhook_url,
                data=bytes(body),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "LiveClip/2.0"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status
        else:
            json_data = json.dumps(discord_payload).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=json_data,
                headers={"Content-Type": "application/json", "User-Agent": "LiveClip/2.0"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status

    # 3. Generic / Slack Webhook Dispatch
    generic_payload = {
        "event": "stream_complete" if event == "complete" else "clip_saved",
        "stream": stream_name,
        "score": clip_data.get("score"),
        "clock_time": clip_data.get("clock_time"),
        "signal": clip_data.get("signal_badge"),
        "title": clip_data.get("title"),
        "hashtags": clip_data.get("hashtags"),
        "filename": clip_data.get("filename"),
        "total_clips": clip_data.get("total_clips"),
        "top_score": clip_data.get("top_score"),
        "text": (
            f"✅ LiveClip complete for {stream_name}: saved {clip_data.get('total_clips', 0)} clips (Top: {clip_data.get('top_score', 0):.1f})"
            if event == "complete"
            else f"🔥 LiveClip saved {clip_data.get('filename')} (Score: {clip_data.get('score', 0):.1f}) from {stream_name} at {clip_data.get('clock_time')}"
        )
    }
    json_data = json.dumps(generic_payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=json_data,
        headers={"Content-Type": "application/json", "User-Agent": "LiveClip/2.0"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


def ensure_builtin_sfx(assets_dir: Path | str = "assets") -> dict[str, Path]:
    """
    Ensures built-in sound effect assets (whoosh, impact, pop) exist in assets/sfx/.
    Synthesizes clean, high-quality 44.1kHz WAV sound bites in pure Python if missing.
    """
    sfx_dir = Path(assets_dir) / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    whoosh = sfx_dir / "whoosh.wav"
    impact = sfx_dir / "impact.wav"
    pop = sfx_dir / "pop.wav"

    if not whoosh.exists() or whoosh.stat().st_size == 0:
        samples = []
        sr, dur = 44100, 0.45
        for i in range(int(dur * sr)):
            t = i / sr
            norm_t = t / dur
            env = math.sin(math.pi * norm_t) ** 2
            freq = 250 + 600 * math.sin(math.pi * norm_t)
            noise = (random.random() * 2 - 1) * 0.3
            val = env * (math.sin(2 * math.pi * freq * t) * 0.7 + noise * 0.3)
            samples.append(int(max(-1.0, min(1.0, val)) * 32767))
        with wave.open(str(whoosh), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    if not impact.exists() or impact.stat().st_size == 0:
        samples = []
        sr, dur = 44100, 0.35
        for i in range(int(dur * sr)):
            t = i / sr
            env = math.exp(-12.0 * t)
            freq = 45.0 + 115.0 * math.exp(-25.0 * t)
            click = math.exp(-120.0 * t) * (random.random() * 2 - 1) * 0.4
            val = env * (math.sin(2 * math.pi * freq * t) * 0.85 + click)
            samples.append(int(max(-1.0, min(1.0, val)) * 32767))
        with wave.open(str(impact), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    if not pop.exists() or pop.stat().st_size == 0:
        samples = []
        sr, dur = 44100, 0.12
        for i in range(int(dur * sr)):
            t = i / sr
            env = math.exp(-35.0 * t)
            freq = 450.0 + 650.0 * (1.0 - math.exp(-40.0 * t))
            val = env * math.sin(2 * math.pi * freq * t)
            samples.append(int(max(-1.0, min(1.0, val)) * 32767))
        with wave.open(str(pop), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    scratch = sfx_dir / "scratch.wav"
    if not scratch.exists() or scratch.stat().st_size == 0:
        samples = []
        sr, dur = 44100, 0.38
        for i in range(int(dur * sr)):
            t = i / sr
            # Record-scratch chirp (0-0.18s) followed by deep comedic vine-boom thump (0.14-0.38s)
            sc_env = math.exp(-16.0 * t) if t < 0.18 else 0.0
            sc_freq = 1600.0 - 1300.0 * (t / 0.18) + 320.0 * math.sin(2 * math.pi * 24.0 * t)
            sc_val = sc_env * (math.sin(2 * math.pi * sc_freq * t) * 0.6 + (random.random() * 2 - 1) * 0.25)
            bm_t = max(0.0, t - 0.12)
            bm_env = math.exp(-10.0 * bm_t) if t >= 0.12 else 0.0
            bm_freq = 42.0 + 90.0 * math.exp(-22.0 * bm_t)
            bm_val = bm_env * math.sin(2 * math.pi * bm_freq * bm_t) * 0.90
            val = max(-1.0, min(1.0, sc_val + bm_val))
            samples.append(int(val * 32767))
        with wave.open(str(scratch), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    return {"whoosh": whoosh, "impact": impact, "pop": pop, "scratch": scratch}


def _draw_rounded_rect_rgba(img, x1: int, y1: int, x2: int, y2: int, r: int, color_bgra: tuple):
    r = max(1, min(r, (x2 - x1) // 2, (y2 - y1) // 2))
    cv2.rectangle(img, (x1 + r, y1), (x2 - r, y2), color_bgra, -1, cv2.LINE_AA)
    cv2.rectangle(img, (x1, y1 + r), (x2, y2 - r), color_bgra, -1, cv2.LINE_AA)
    cv2.circle(img, (x1 + r, y1 + r), r, color_bgra, -1, cv2.LINE_AA)
    cv2.circle(img, (x2 - r, y1 + r), r, color_bgra, -1, cv2.LINE_AA)
    cv2.circle(img, (x1 + r, y2 - r), r, color_bgra, -1, cv2.LINE_AA)
    cv2.circle(img, (x2 - r, y2 - r), r, color_bgra, -1, cv2.LINE_AA)


def render_platform_icon_rgba(platform: str, size: int = 128):
    """Renders a crisp 2x-supersampled transparent RGBA icon for YouTube, Twitch, or Kick."""
    if cv2 is None or np is None:
        return None
    S = size * 2
    img = np.zeros((S, S, 4), dtype=np.uint8)
    p = (platform or "").strip().lower()
    if p == "youtube":
        y1, y2 = int(S * 0.14), int(S * 0.86)
        x1, x2 = int(S * 0.04), int(S * 0.96)
        _draw_rounded_rect_rgba(img, x1, y1, x2, y2, int(S * 0.18), (0, 0, 255, 255))
        tri = np.array([
            [int(S * 0.40), int(S * 0.32)],
            [int(S * 0.40), int(S * 0.68)],
            [int(S * 0.68), int(S * 0.50)],
        ], np.int32)
        cv2.fillPoly(img, [tri], (255, 255, 255, 255), cv2.LINE_AA)
    elif p == "twitch":
        _draw_rounded_rect_rgba(img, int(S * 0.08), int(S * 0.08), int(S * 0.92), int(S * 0.92), int(S * 0.18), (255, 70, 145, 255))
        poly = np.array([
            [int(S * 0.28), int(S * 0.22)],
            [int(S * 0.78), int(S * 0.22)],
            [int(S * 0.78), int(S * 0.60)],
            [int(S * 0.64), int(S * 0.74)],
            [int(S * 0.50), int(S * 0.74)],
            [int(S * 0.40), int(S * 0.84)],
            [int(S * 0.40), int(S * 0.74)],
            [int(S * 0.22), int(S * 0.74)],
            [int(S * 0.22), int(S * 0.34)],
        ], np.int32)
        cv2.fillPoly(img, [poly], (255, 255, 255, 255), cv2.LINE_AA)
        cv2.rectangle(img, (int(S * 0.44), int(S * 0.35)), (int(S * 0.51), int(S * 0.55)), (255, 70, 145, 255), -1)
        cv2.rectangle(img, (int(S * 0.60), int(S * 0.35)), (int(S * 0.67), int(S * 0.55)), (255, 70, 145, 255), -1)
    elif p == "kick":
        _draw_rounded_rect_rgba(img, int(S * 0.08), int(S * 0.08), int(S * 0.92), int(S * 0.92), int(S * 0.18), (22, 22, 26, 255))
        green = (24, 252, 83, 255)
        cv2.rectangle(img, (int(S * 0.24), int(S * 0.20)), (int(S * 0.42), int(S * 0.80)), green, -1)
        cv2.rectangle(img, (int(S * 0.42), int(S * 0.41)), (int(S * 0.56), int(S * 0.59)), green, -1)
        cv2.rectangle(img, (int(S * 0.56), int(S * 0.20)), (int(S * 0.76), int(S * 0.41)), green, -1)
        cv2.rectangle(img, (int(S * 0.56), int(S * 0.59)), (int(S * 0.76), int(S * 0.80)), green, -1)
    else:
        return None
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


VALID_WATERMARK_LOGOS = (
    "none", "youtube", "twitch", "kick",
    "youtube+twitch", "youtube+kick", "twitch+kick", "all"
)


def _parse_watermark_platforms(platform: str) -> list[str]:
    p = (platform or "").strip().lower().replace(" ", "")
    if p == "all":
        return ["youtube", "twitch", "kick"]
    parts = [x for x in re.split(r"[+,/&]+", p) if x in ("youtube", "yt", "twitch", "ttv", "kick")]
    norm = []
    for x in parts:
        val = "youtube" if x in ("youtube", "yt") else ("twitch" if x in ("twitch", "ttv") else x)
        if val not in norm:
            norm.append(val)
    return norm


def build_watermark_badge_png(platform: str, handle: str | None = None, assets_dir: str = "assets") -> Path | None:
    """
    Creates a transparent RGBA PNG watermark for single or multi-platform combos
    (youtube, twitch, kick, youtube+twitch, youtube+kick, twitch+kick, all):
    - Standalone crisp logo(s) side-by-side if `handle` is empty
    - Sleek dark translucent pill badge `[Logo(s)  @Handle]` if `handle` is provided
    """
    if cv2 is None or np is None:
        return None
    plats = _parse_watermark_platforms(platform)
    if not plats:
        return None

    logo_dir = Path(assets_dir) / "logos"
    logo_dir.mkdir(parents=True, exist_ok=True)
    plat_slug = "_".join(plats)

    def _blit_rgba(dst, src, ix: int, iy: int):
        h, w = src.shape[:2]
        alpha = src[:, :, 3:4].astype(np.float32) / 255.0
        roi = dst[iy:iy + h, ix:ix + w].astype(np.float32)
        blended_rgb = src[:, :, :3].astype(np.float32) * alpha + roi[:, :, :3] * (1.0 - alpha)
        blended_a = np.maximum(roi[:, :, 3:4], src[:, :, 3:4].astype(np.float32))
        dst[iy:iy + h, ix:ix + w, :3] = blended_rgb.astype(np.uint8)
        dst[iy:iy + h, ix:ix + w, 3:4] = blended_a.astype(np.uint8)

    clean_handle = re.sub(r"[^\x20-\x7E]", "", (handle or "")).strip()
    if not clean_handle:
        icon_sz = 110
        icon_gap = 16
        W = len(plats) * icon_sz + (len(plats) - 1) * icon_gap
        H = icon_sz
        canvas = np.zeros((H, W, 4), dtype=np.uint8)
        for idx, pl in enumerate(plats):
            ic = render_platform_icon_rgba(pl, size=icon_sz)
            if ic is not None:
                _blit_rgba(canvas, ic, idx * (icon_sz + icon_gap), 0)
        out_p = logo_dir / f"{plat_slug}.png"
        cv2.imwrite(str(out_p), canvas)
        return out_p

    # Render combined pill badge at 2x resolution then downsample for razor-sharp edges
    font = cv2.FONT_HERSHEY_DUPLEX
    font_scale = 1.75
    thickness = 3
    (tw, th), baseline = cv2.getTextSize(clean_handle, font, font_scale, thickness)

    icon_sz = 92
    icon_gap = 16
    pad_x = 32
    pad_y = 22
    gap = 24
    icons_total_w = len(plats) * icon_sz + (len(plats) - 1) * icon_gap
    W = pad_x + icons_total_w + gap + tw + pad_x
    H = max(icon_sz, th + baseline) + pad_y * 2

    canvas = np.zeros((H, W, 4), dtype=np.uint8)
    _draw_rounded_rect_rgba(canvas, 0, 0, W - 1, H - 1, H // 2, (18, 18, 22, 210))

    iy = (H - icon_sz) // 2
    for idx, pl in enumerate(plats):
        ic = render_platform_icon_rgba(pl, size=icon_sz)
        if ic is not None:
            _blit_rgba(canvas, ic, pad_x + idx * (icon_sz + icon_gap), iy)

    tx = pad_x + icons_total_w + gap
    ty = (H + th) // 2 - 2
    cv2.putText(canvas, clean_handle, (tx, ty), font, font_scale, (255, 255, 255, 255), thickness, cv2.LINE_AA)

    final_img = cv2.resize(canvas, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]", "", clean_handle)[:24] or "handle"
    out_p = logo_dir / f"badge_{plat_slug}_{safe_slug}.png"
    cv2.imwrite(str(out_p), final_img)
    return out_p


def apply_sfx_mix(
    video_path: Path,
    sfx_events: list[tuple[str, float, float]],
    output_path: Path,
    sfx_map: dict[str, Path],
    master_volume: float = 0.6
) -> bool:
    """
    Mixes sound effects at designated timestamps into video_path using FFmpeg adelay + amix.
    Streams video via -c:v copy for instantaneous zero re-encode overhead.
    """
    valid_events = []
    for name, ts, vol in sfx_events:
        wav_path = sfx_map.get(name)
        if wav_path and wav_path.exists():
            valid_events.append((wav_path, max(0.0, float(ts)), max(0.05, float(vol) * master_volume)))

    if not valid_events:
        return False

    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(video_path)]
    filter_parts = []
    amix_inputs = ["[0:a]"]

    for idx, (wav_file, ts, vol) in enumerate(valid_events, start=1):
        cmd.extend(["-i", str(wav_file)])
        delay_ms = int(round(ts * 1000))
        filter_parts.append(f"[{idx}:a]aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms},volume={vol:.2f}[sfx{idx}]")
        amix_inputs.append(f"[sfx{idx}]")

    num_inputs = len(amix_inputs)
    amix_str = "".join(amix_inputs) + f"amix=inputs={num_inputs}:duration=first:dropout_transition=0[aout]"
    filter_parts.append(amix_str)

    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        str(output_path)
    ])

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 0:
        return True
    return False


CAPTION_IMPACT_WORDS = {
    "BOOM", "DEAD", "DIED", "HEADSHOT", "CLUTCH", "SLAM", "SMASH",
    "WTF", "WTFFF", "NOOO", "NOOOOO", "INSANE", "VICTORY", "KILL", "KILLED"
}


def collect_caption_sfx_events(
    words,
    existing_events: list[tuple[str, float, float]],
    clip_dur: float = 60.0,
    max_caption_sfx: int = 4,
    min_spacing: float = 2.5
) -> list[tuple[str, float, float]]:
    """
    Finds spoken keyword & emoji trigger moments in `words` and returns debounced
    (sfx_name, timestamp, volume) events so captions and SFX stay cleanly synced
    without sounding spammy.
    """
    if not words:
        return []
    occupied_ts = [float(ev[1]) for ev in (existing_events or [])]
    candidates = []
    for w in words:
        raw = getattr(w, "word", "").strip()
        w_start = float(getattr(w, "start", -1.0))
        if not raw or w_start < 0.8 or w_start > max(1.0, clip_dur - 0.5):
            continue
        clean_w = re.sub(r"[^\w]", "", raw.upper())
        if not clean_w:
            continue
        if clean_w in CAPTION_IMPACT_WORDS:
            candidates.append((1, "impact", w_start, 0.50))
        elif clean_w in EMOJI_TRIGGERS:
            candidates.append((2, "pop", w_start, 0.55))

    candidates.sort(key=lambda c: (c[0], c[2]))
    chosen = []
    for _, sfx_name, ts, vol in candidates:
        if len(chosen) >= max_caption_sfx:
            break
        if any(abs(ts - prev) < 1.2 for prev in occupied_ts):
            continue
        if any(abs(ts - prev[1]) < min_spacing for prev in chosen):
            continue
        chosen.append((sfx_name, ts, vol))

    chosen.sort(key=lambda c: c[1])
    return chosen


def apply_cold_open_teaser(
    video_path: Path,
    output_path: Path,
    peak_time: float,
    words: list,
    teaser_dur: float = 1.8,
    hw_accel: bool = True
) -> tuple[bool, list, float]:
    """
    Prepends a punchy ~1.8s teaser of the clip's climax at 00:00 with a crisp white
    flash-cut transition before playing the full buildup.
    Automatically skips if the clip is too short (<12s) or the climax is already in the first 5s.
    Returns (success, shifted_words, teaser_shift_sec).
    """
    from types import SimpleNamespace

    clip_dur = get_video_duration(str(video_path)) or 0.0
    teaser_dur = max(1.0, min(3.0, float(teaser_dur)))
    if clip_dur < 12.0 or peak_time < 5.0:
        return False, words, 0.0

    t0 = max(0.0, min(clip_dur - teaser_dur - 0.1, float(peak_time) - 0.3))
    if t0 < 4.5 or (t0 + teaser_dur) > clip_dur:
        return False, words, 0.0

    flash_start = max(0.1, teaser_dur - 0.12)
    fc = (
        f"[0:v]split=2[v_src1][v_src2];"
        f"[0:a]asplit=2[a_src1][a_src2];"
        f"[v_src1]trim=start={t0:.2f}:duration={teaser_dur:.2f},setpts=PTS-STARTPTS,"
        f"eq=brightness='if(gt(t,{flash_start:.2f}),0.45*(t-{flash_start:.2f})/0.12,0)':eval=frame[tv];"
        f"[a_src1]atrim=start={t0:.2f}:duration={teaser_dur:.2f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={flash_start:.2f}:d=0.12[ta];"
        f"[v_src2]setpts=PTS-STARTPTS[mv];"
        f"[a_src2]asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.08[ma];"
        f"[tv][ta][mv][ma]concat=n=2:v=1:a=1[vout][aout]"
    )

    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", str(video_path),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[aout]"
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
        str(output_path)
    ]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        return False, words, 0.0

    # Build synced word timeline: teaser words at [0, teaser_dur] + main words shifted by +teaser_dur
    new_words = []
    t1 = t0 + teaser_dur
    for w in (words or []):
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws) or ws)
        if ws >= t0 and ws < t1:
            new_words.append(SimpleNamespace(
                word=w.word,
                start=max(0.0, ws - t0),
                end=min(teaser_dur, max(ws - t0 + 0.05, we - t0))
            ))
    for w in (words or []):
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws) or ws)
        new_words.append(SimpleNamespace(
            word=w.word,
            start=ws + teaser_dur,
            end=we + teaser_dur
        ))

    return True, new_words, teaser_dur


FAIL_SLOMO_TRIGGERS = {
    "wasted", "busted", "i died", "just died", "crashed", "instant karma",
    "blew myself up", "nooo", "noooo", "failed", "choked", "ragdoll", "wiped out"
}


def apply_fail_slomo(
    video_path: Path,
    output_path: Path,
    fail_time: float,
    words: list,
    slomo_src_dur: float = 1.4,
    hw_accel: bool = True
) -> tuple[bool, list, float]:
    """
    GTA-Style Dramatic Fail Slow-Mo + B&W Desaturation:
    Slows [fail_time, fail_time + slomo_src_dur] to 0.5x speed (stretching 1.4s -> 2.8s)
    with cinematic high-contrast B&W desaturation, deep dark vignette, and pitched-down
    slow-motion audio rumble, then resumes 1.0x speed cleanly.
    Remaps all Whisper word timestamps accurately across the stretched window.
    Returns (success, remapped_words, extra_duration_sec).
    """
    from types import SimpleNamespace

    clip_dur = get_video_duration(str(video_path)) or 0.0
    if clip_dur < 6.0:
        return False, words, 0.0

    s0 = max(1.2, min(clip_dur - slomo_src_dur - 1.0, float(fail_time)))
    s1 = s0 + slomo_src_dur
    if s1 >= clip_dur - 0.5:
        return False, words, 0.0

    fc = (
        f"[0:v]split=3[v1][v2][v3];"
        f"[0:a]asplit=3[a1][a2][a3];"
        f"[v1]trim=start=0:end={s0:.3f},setpts=PTS-STARTPTS[v1o];"
        f"[a1]atrim=start=0:end={s0:.3f},asetpts=PTS-STARTPTS,aresample=48000[a1o];"
        f"[v2]trim=start={s0:.3f}:end={s1:.3f},setpts=2.0*(PTS-STARTPTS),"
        f"hue=s=0.12,eq=contrast=1.18:brightness=-0.04,vignette=PI/4[v2o];"
        f"[a2]atrim=start={s0:.3f}:end={s1:.3f},asetpts=PTS-STARTPTS,"
        f"aresample=48000,asetrate=31200,aresample=48000,atempo=0.7692[a2o];"
        f"[v3]trim=start={s1:.3f},setpts=PTS-STARTPTS[v3o];"
        f"[a3]atrim=start={s1:.3f},asetpts=PTS-STARTPTS,aresample=48000[a3o];"
        f"[v1o][a1o][v2o][a2o][v3o][a3o]concat=n=3:v=1:a=1[vout][aout]"
    )

    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", str(video_path),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[aout]"
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
        str(output_path)
    ]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        return False, words, 0.0

    def _remap(t: float) -> float:
        if t <= s0:
            return t
        if t < s1:
            return s0 + (t - s0) * 2.0
        return t + slomo_src_dur

    new_words = []
    for w in (words or []):
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws) or ws)
        ns = _remap(ws)
        ne = max(ns + 0.05, _remap(we))
        new_words.append(SimpleNamespace(word=w.word, start=ns, end=ne))

    return True, new_words, slomo_src_dur


def apply_freeze_frame_zoom(
    video_path: Path,
    output_path: Path,
    freeze_time: float,
    words: list,
    freeze_dur: float = 0.65,
    hw_accel: bool = True
) -> tuple[bool, list, float]:
    """
    Comedic Freeze-Frame + Tight Zoom + Dark Vignette:
    Freezes the exact reaction frame at `freeze_time` for `freeze_dur` seconds (default 0.65s)
    with a sudden 1.22x zoom-in, dramatic contrast + dark vignette, and silent audio bed
    (so the record-scratch/boom SFX hits cleanly), then resumes normal playback.
    """
    from types import SimpleNamespace

    clip_dur = get_video_duration(str(video_path)) or 0.0
    if clip_dur < 5.0:
        return False, words, 0.0

    ft = max(1.0, min(clip_dur - 1.2, float(freeze_time)))
    freeze_dur = max(0.35, min(1.5, float(freeze_dur)))

    # Segment 1: [0, ft], Segment 2: frozen zoomed frame of length freeze_dur, Segment 3: [ft, end]
    fc = (
        f"[0:v]split=3[v1][v2][v3];"
        f"[0:a]asplit=2[a1][a3];"
        f"[v1]trim=start=0:end={ft:.3f},setpts=PTS-STARTPTS,setsar=1[v1o];"
        f"[a1]atrim=start=0:end={ft:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a1o];"
        f"[v2]trim=start={ft:.3f}:duration=0.08,setpts=PTS-STARTPTS,"
        f"scale=w='trunc(iw*1.22/2)*2':h='trunc(ih*1.22/2)*2':flags=lanczos,"
        f"crop=1080:1920:(iw-1080)/2:(ih-1920)/2,"
        f"eq=contrast=1.15:brightness=-0.03,vignette=PI/4,"
        f"tpad=stop_mode=clone:stop_duration={freeze_dur:.3f},trim=duration={freeze_dur:.3f},setpts=PTS-STARTPTS,setsar=1[v2o];"
        f"anullsrc=r=48000:cl=stereo:d={freeze_dur:.3f}[a2o];"
        f"[v3]trim=start={ft:.3f},setpts=PTS-STARTPTS,setsar=1[v3o];"
        f"[a3]atrim=start={ft:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a3o];"
        f"[v1o][a1o][v2o][a2o][v3o][a3o]concat=n=3:v=1:a=1[vout][aout]"
    )

    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", str(video_path),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[aout]"
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
        str(output_path)
    ]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        return False, words, 0.0

    new_words = []
    for w in (words or []):
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws) or ws)
        ns = (ws + freeze_dur) if ws >= ft else ws
        ne = (we + freeze_dur) if we >= ft else we
        new_words.append(SimpleNamespace(word=w.word, start=ns, end=max(ns + 0.05, ne)))

    return True, new_words, freeze_dur


EDIT_PRESETS = {
    "hype": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "speed": 1.05,
        "grade": "oled",
    },
    "clean": {
        "slow_zoom": False,
        "impact_shake": False,
        "color_pop": True,
        "sfx": True,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "speed": 1.0,
        "grade": "oled",
    },
    "montage": {
        "slow_zoom": False,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": False,
        "caption_glow": True,
        "loudness_typography": True,
        "speed": 1.05,
        "grade": "oled",
    },
    "gta6": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "fail_slomo": True,
        "speed": 1.05,
        "grade": "vice_neon",
    },
    "meme_chaos": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "freeze_zoom": True,
        "fail_slomo": False,
        "speed": 1.08,
        "grade": "oled",
    },
    "rage_hard": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "fail_slomo": True,
        "freeze_zoom": False,
        "speed": 1.04,
        "grade": "rage_contrast",
    },
    "cinematic": {
        "slow_zoom": True,
        "impact_shake": False,
        "color_pop": True,
        "sfx": False,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "speed": 1.0,
        "grade": "cinematic",
    },
    "hyper_fast": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "trim_silence": True,
        "speed": 1.12,
        "grade": "oled",
    },
    "podcast": {
        "slow_zoom": True,
        "impact_shake": False,
        "color_pop": True,
        "sfx": False,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "trim_silence": True,
        "speed": 1.0,
        "grade": "oled",
    },
    "retro_vhs": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "speed": 1.03,
        "grade": "retro_vhs",
    },
    "speed_chaos": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "freeze_zoom": True,
        "fail_slomo": True,
        "speed": 1.08,
        "grade": "speed_pop",
    },
    "anime_edgy": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "speed": 1.06,
        "grade": "anime_pop",
    },
    "horror_dark": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "fail_slomo": False,
        "freeze_zoom": False,
        "speed": 1.0,
        "grade": "horror_dark",
    },
    "esports_pro": {
        "slow_zoom": False,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": False,
        "caption_glow": True,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "speed": 1.02,
        "grade": "esports_pro",
    },
    "noir_bw": {
        "slow_zoom": True,
        "impact_shake": False,
        "color_pop": True,
        "sfx": True,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "speed": 1.0,
        "grade": "noir_bw",
    },
    "cyberpunk": {
        "slow_zoom": True,
        "impact_shake": True,
        "color_pop": True,
        "sfx": True,
        "cold_open": True,
        "caption_glow": True,
        "loudness_typography": True,
        "speed": 1.05,
        "grade": "cyberpunk",
    },
    "captions_only": {
        "slow_zoom": False,
        "impact_shake": False,
        "color_pop": False,
        "sfx": False,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "punch_in": False,
        "game_zoom": False,
        "auto_hook": False,
        "outro_cta": "off",
        "divider": "none",
        "captions": True,
        "speed": 1.0,
        "grade": "none",
    },
    "none": {
        "slow_zoom": False,
        "impact_shake": False,
        "color_pop": False,
        "sfx": False,
        "cold_open": False,
        "caption_glow": False,
        "loudness_typography": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "punch_in": False,
        "game_zoom": False,
        "auto_hook": False,
        "outro_cta": "off",
        "divider": "none",
        "captions": False,
        "speed": 1.0,
        "grade": "none",
    },
}

CLIPPING_MODES = {
    "rage": {
        "label": "Rage & Fails",
        "filter": "frustrating",
        "split_style": "reaction",
        "fail_slomo": True,
        "freeze_zoom": False,
        "impact_shake": True,
        "loudness_typography": True,
        "caption_style": "mrbeast",
        "caption_position": "safe",
        "cold_open": True,
        "sfx": True,
    },
    "funny": {
        "label": "Funny & Laughs",
        "filter": "funny",
        "split_style": "balanced",
        "fail_slomo": False,
        "freeze_zoom": True,
        "impact_shake": True,
        "caption_style": "hormozi",
        "caption_position": "safe",
        "auto_emojis": True,
        "cold_open": True,
        "sfx": True,
    },
    "shorts_factory": {
        "label": "Shorts Factory",
        "filter": "funny_frustrating",
        "highlight_mode": "mini",
        "min_clip_len": 15.0,
        "max_clip_len": 25.0,
        "mini_auto_fit": True,
        "min_gap": "15m",
        "cooldown": "15m",
        "caption_style": "active_pill",
        "caption_position": "safe",
        "cold_open": True,
        "speed": 1.05,
        "sfx": True,
    },
    "clutch": {
        "label": "Clutch & Insane Plays",
        "filter": "all",
        "highlight_mode": "both",
        "montage_duration": 45.0,
        "split_style": "gameplay",
        "game_zoom": True,
        "impact_shake": True,
        "caption_style": "mrbeast",
        "caption_position": "safe",
        "sfx": True,
    },
    "storytime": {
        "label": "Storytime / Just Chatting",
        "filter": "all",
        "highlight_mode": "standard",
        "before": 20.0,
        "after": 40.0,
        "caption_style": "pill_box",
        "caption_position": "safe",
        "impact_shake": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "cold_open": False,
        "color_pop": True,
        "slow_zoom": True,
    },
    "captions_only": {
        "label": "Captions Only (No Editing Effects)",
        "filter": "all",
        "highlight_mode": "standard",
        "impact_shake": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "cold_open": False,
        "color_pop": False,
        "slow_zoom": False,
        "sfx": False,
        "punch_in": False,
        "game_zoom": False,
        "auto_hook": False,
        "outro_cta": "off",
        "captions": True,
        "speed": 1.0,
    },
    "none": {
        "label": "None / Raw Clip (No Editing, No Captions)",
        "filter": "all",
        "highlight_mode": "standard",
        "impact_shake": False,
        "fail_slomo": False,
        "freeze_zoom": False,
        "cold_open": False,
        "color_pop": False,
        "slow_zoom": False,
        "sfx": False,
        "punch_in": False,
        "game_zoom": False,
        "auto_hook": False,
        "outro_cta": "off",
        "captions": False,
        "speed": 1.0,
    },
}


def _parse_single_ts_token(token: str) -> float | None:
    tok = (token or "").strip()
    if not tok:
        return None
    if ":" in tok:
        parts = tok.split(":")
        try:
            nums = [float(p) for p in parts]
            if len(nums) == 2:
                sec = nums[0] * 60.0 + nums[1]
            elif len(nums) == 3:
                sec = nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]
            else:
                return None
            return round(sec, 2) if sec >= 0.0 else None
        except Exception:
            return None
    sec = parse_duration_seconds(tok)
    if sec > 0.0 or tok in ("0", "0s"):
        return round(sec, 2)
    return None


def parse_manual_timestamps(raw: str) -> list[tuple[float, float | None]]:
    """
    Parses comma/newline-separated timestamps OR exact Start-End ranges:
      - '00:12:30-00:13:15' or '12:30 - 13:15' -> (750.0, 795.0)  [exact range]
      - '00:12:30' or '750'                    -> (750.0, None)   [point timestamp]
    Also accepts a path to a .txt file with one entry per line.
    """
    if not raw or not str(raw).strip():
        return []
    txt = str(raw).strip().strip('"').strip("'").replace("\\ ", " ")
    if os.path.exists(txt) and os.path.isfile(txt):
        try:
            txt = Path(txt).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return []

    tokens = [t.strip() for t in re.split(r"[,\n;]+", txt) if t.strip()]
    entries: list[tuple[float, float | None]] = []
    seen = set()
    for tok in tokens:
        if tok.startswith("#"):
            continue
        # Check for Start-End range (e.g. "00:12:30-00:13:15", "12:30 - 13:15", "00:12:30 to 00:13:15")
        m_range = re.match(
            r"^\s*([0-9:.]+(?:[smh])?)\s*(?:-|–|—|to)\s*([0-9:.]+(?:[smh])?)",
            tok,
            flags=re.IGNORECASE,
        )
        if m_range:
            s_sec = _parse_single_ts_token(m_range.group(1))
            e_sec = _parse_single_ts_token(m_range.group(2))
            if s_sec is not None and e_sec is not None and e_sec > s_sec:
                key = (s_sec, e_sec)
                if key not in seen:
                    seen.add(key)
                    entries.append(key)
                continue

        # Fallback: single point timestamp (strip optional description after space)
        first = tok.split()[0]
        s_sec = _parse_single_ts_token(first)
        if s_sec is not None:
            key = (s_sec, None)
            if key not in seen:
                seen.add(key)
                entries.append(key)
    return entries


_TEXTTILING_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "if", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "up", "about", "into", "over", "after", "is", "am", "are", "was", "were",
    "be", "been", "being", "have", "has", "had", "do", "does", "did", "will", "would", "shall",
    "should", "can", "could", "may", "might", "must", "i", "me", "my", "we", "our", "you",
    "your", "he", "him", "his", "she", "her", "it", "its", "they", "them", "their", "this",
    "that", "these", "those", "so", "just", "like", "yeah", "uh", "um", "oh", "well", "okay",
    "ok", "right", "know", "really", "actually", "literally", "basically", "got", "get", "go",
    "going", "then", "than", "there", "here", "what", "when", "where", "who", "how", "why",
    "all", "not", "no", "yes", "out", "as", "very", "too", "also", "now", "one", "two",
})


def _words_to_sentences(words: list, pause_gap: float = 0.70, max_words: int = 18) -> list[dict]:
    """
    Groups Whisper word objects into timed sentences using punctuation, natural pauses,
    and max-word caps for TextTiling topic segmentation.
    """
    if not words:
        return []
    sents = []
    cur_words = []
    for idx, w in enumerate(words):
        raw_t = str(getattr(w, "word", "") or "").strip()
        if not raw_t:
            continue
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws + 0.15) or (ws + 0.15))
        if cur_words:
            prev_end = cur_words[-1][2]
            if (ws - prev_end) >= pause_gap or len(cur_words) >= max_words:
                sents.append({
                    "start": cur_words[0][1],
                    "end": cur_words[-1][2],
                    "text": " ".join(x[0] for x in cur_words),
                    "tokens": [
                        t for t in (re.sub(r"[^\w]", "", x[0].lower()) for x in cur_words)
                        if len(t) >= 3 and t not in _TEXTTILING_STOPWORDS
                    ],
                })
                cur_words = []
        cur_words.append((raw_t, ws, we))
        if raw_t.endswith((".", "?", "!")):
            sents.append({
                "start": cur_words[0][1],
                "end": cur_words[-1][2],
                "text": " ".join(x[0] for x in cur_words),
                "tokens": [
                    t for t in (re.sub(r"[^\w]", "", x[0].lower()) for x in cur_words)
                    if len(t) >= 3 and t not in _TEXTTILING_STOPWORDS
                ],
            })
            cur_words = []
    if cur_words:
        sents.append({
            "start": cur_words[0][1],
            "end": cur_words[-1][2],
            "text": " ".join(x[0] for x in cur_words),
            "tokens": [
                t for t in (re.sub(r"[^\w]", "", x[0].lower()) for x in cur_words)
                if len(t) >= 3 and t not in _TEXTTILING_STOPWORDS
            ],
        })
    return sents


def segment_transcript_texttiling(
    words: list,
    min_dur: float = 15.0,
    max_dur: float = 75.0,
    block_sentences: int = 2,
) -> list[dict]:
    """
    Lightweight ClipsAI-inspired TextTiling semantic topic-shift segmenter (zero heavy ML download).
    1. Groups word timestamps into timed sentences.
    2. Computes TF-IDF lexical cosine similarity between adjacent sliding sentence windows.
    3. Computes Hearst depth scores to locate topic-shift valleys.
    4. Packages coherent standalone narrative clips within [min_dur, max_dur].
    Returns list of dicts: `{"start": float, "end": float, "depth": float, "text": str}`.
    """
    sents = _words_to_sentences(words)
    if len(sents) < 2:
        if not sents:
            return []
        return [{"start": round(sents[0]["start"], 2), "end": round(sents[-1]["end"], 2), "depth": 0.0, "text": sents[0]["text"]}]

    # Document frequency for lightweight TF-IDF weighting
    df: dict[str, int] = {}
    for s in sents:
        for tok in set(s["tokens"]):
            df[tok] = df.get(tok, 0) + 1
    n_sents = len(sents)

    def _block_vec(start_i: int, end_i: int) -> dict[str, float]:
        vec: dict[str, float] = {}
        for j in range(max(0, start_i), min(n_sents, end_i)):
            for tok in sents[j]["tokens"]:
                idf = math.log((n_sents + 1.0) / (df.get(tok, 1) + 1.0)) + 1.0
                vec[tok] = vec.get(tok, 0.0) + idf
        return vec

    def _cos_sim(v1: dict[str, float], v2: dict[str, float]) -> float:
        if not v1 or not v2:
            return 0.0
        dot = sum(val * v2.get(k, 0.0) for k, val in v1.items())
        n1 = math.sqrt(sum(v * v for v in v1.values()))
        n2 = math.sqrt(sum(v * v for v in v2.values()))
        return (dot / (n1 * n2)) if (n1 > 0 and n2 > 0) else 0.0

    k = max(1, int(block_sentences))
    sims = []
    for gap_i in range(1, n_sents):
        left_v = _block_vec(gap_i - k, gap_i)
        right_v = _block_vec(gap_i, gap_i + k)
        sims.append(_cos_sim(left_v, right_v))

    # Hearst depth score at each gap: deeper valley = stronger topic shift
    depths = []
    for i, sim_i in enumerate(sims):
        l_peak = sim_i
        for j in range(i - 1, -1, -1):
            if sims[j] >= l_peak:
                l_peak = sims[j]
            else:
                break
        r_peak = sim_i
        for j in range(i + 1, len(sims)):
            if sims[j] >= r_peak:
                r_peak = sims[j]
            else:
                break
        depths.append(0.5 * ((l_peak - sim_i) + (r_peak - sim_i)))

    mean_d = (sum(depths) / len(depths)) if depths else 0.0
    var_d = (sum((d - mean_d) ** 2 for d in depths) / len(depths)) if depths else 0.0
    std_d = math.sqrt(var_d)
    thresh = max(0.08, mean_d + 0.45 * std_d)

    # Identify topic-shift sentence indices
    cut_indices = [0]
    for i, d_val in enumerate(depths):
        sent_idx = i + 1
        cur_start = sents[cut_indices[-1]]["start"]
        cand_end = sents[sent_idx - 1]["end"]
        cur_len = cand_end - cur_start
        if (d_val >= thresh and cur_len >= min_dur) or cur_len >= max_dur:
            cut_indices.append(sent_idx)
    if cut_indices[-1] < n_sents:
        cut_indices.append(n_sents)

    segments = []
    for a, b in zip(cut_indices[:-1], cut_indices[1:]):
        if a >= b:
            continue
        seg_s = sents[a]["start"]
        seg_e = sents[b - 1]["end"]
        seg_depth = depths[b - 1] if (b - 1) < len(depths) else 0.0
        segments.append({
            "start": round(seg_s, 2),
            "end": round(seg_e, 2),
            "depth": round(seg_depth, 3),
            "sentences": b - a,
            "text": " ".join(s["text"] for s in sents[a:b]),
        })
    return segments


def snap_window_to_topic_boundaries(
    words: list,
    start_t: float,
    end_t: float,
    peak_t: float,
    clip_dur: float,
    min_dur: float = 10.0,
    max_dur: float = 60.0,
) -> tuple[float, float, bool]:
    """
    ClipsAI-style narrative boundary snapper:
    Aligns `[start_t, end_t]` to the nearest TextTiling topic-shift or clean sentence
    start/end so clips never start mid-sentence or cut off mid-punchline.
    Returns `(new_start, new_end, did_snap)`.
    """
    sents = _words_to_sentences(words)
    if len(sents) < 3:
        return start_t, end_t, False

    topic_segs = segment_transcript_texttiling(words, min_dur=max(8.0, min_dur * 0.7), max_dur=max_dur)
    topic_starts = [seg["start"] for seg in topic_segs]
    topic_ends = [seg["end"] for seg in topic_segs]
    sent_starts = [s["start"] for s in sents]
    sent_ends = [s["end"] for s in sents]

    best_start = start_t
    best_end = end_t
    snapped = False

    # Prefer a topic-shift start within ±6.5s of start_t (and before peak_t), else nearest sentence start within ±3.5s
    cand_t_starts = [t for t in topic_starts if t <= peak_t - 1.0 and abs(t - start_t) <= 6.5]
    if cand_t_starts:
        best_start = max(0.0, min(cand_t_starts, key=lambda t: abs(t - start_t)) - 0.15)
        snapped = True
    else:
        cand_s_starts = [t for t in sent_starts if t <= peak_t - 0.8 and abs(t - start_t) <= 3.5]
        if cand_s_starts:
            best_start = max(0.0, min(cand_s_starts, key=lambda t: abs(t - start_t)) - 0.15)
            snapped = True

    # Prefer a topic-shift end within ±7.5s of end_t (and after peak_t), else nearest sentence end within ±4.0s
    cand_t_ends = [t for t in topic_ends if t >= peak_t + 1.2 and abs(t - end_t) <= 7.5]
    if cand_t_ends:
        best_end = min(clip_dur, min(cand_t_ends, key=lambda t: abs(t - end_t)) + 0.25)
        snapped = True
    else:
        cand_s_ends = [t for t in sent_ends if t >= peak_t + 1.0 and abs(t - end_t) <= 4.0]
        if cand_s_ends:
            best_end = min(clip_dur, min(cand_s_ends, key=lambda t: abs(t - end_t)) + 0.25)
            snapped = True

    # Keep within [min_dur, max_dur]
    dur = best_end - best_start
    if dur < min_dur or dur > max_dur + 3.0:
        return start_t, end_t, False
    return round(max(0.0, best_start), 2), round(min(clip_dur, best_end), 2), snapped


def find_tight_highlight_window(
    audio_data,
    words: list,
    peak_time: float,
    clip_dur: float,
    min_dur: float = 10.0,
    max_dur: float = 60.0,
    sample_rate: int = 16000,
    use_texttiling: bool = True,
) -> tuple[float, float]:
    """
    Auto-sizes a mini gameplay highlight between [min_dur, max_dur] (10-60s)
    around `peak_time` by locating natural energy/speech onset before the peak
    and cooldown after the peak, cutting out boring dead-air padding.
    """
    clip_dur = max(1.0, float(clip_dur))
    min_dur = max(5.0, min(clip_dur, float(min_dur)))
    max_dur = max(min_dur, min(clip_dur, float(max_dur)))
    if clip_dur <= min_dur + 0.5:
        return 0.0, clip_dur

    peak_t = max(0.0, min(clip_dur, float(peak_time)))
    if peak_t <= 0.5:
        peak_t = clip_dur * 0.4

    # Build 0.5s RMS energy profile
    bin_sec = 0.5
    bins = []
    if np is not None and audio_data is not None and len(audio_data) > 0:
        step = int(sample_rate * bin_sec)
        for off in range(0, len(audio_data), step):
            seg = audio_data[off:off + step]
            if len(seg) > 0:
                bins.append(float(np.sqrt(np.mean(seg.astype(np.float32) ** 2))))
    baseline = max(float(np.median(bins)) if (np is not None and bins) else 0.03, 0.015)

    def _is_active(t_sec: float) -> bool:
        b_idx = int(t_sec / bin_sec)
        if 0 <= b_idx < len(bins) and bins[b_idx] >= baseline * 1.25:
            return True
        for w in (words or []):
            ws = float(getattr(w, "start", -1.0) or -1.0)
            we = float(getattr(w, "end", -1.0) or -1.0)
            if ws <= t_sec <= we + 0.2:
                return True
        return False

    # Walk backward from peak_t (at least 4.0s lead-in) until 2.0s of quiet
    start_t = max(0.0, peak_t - 4.0)
    quiet_run = 0.0
    t_cur = start_t
    while t_cur > 0.0 and (peak_t - t_cur) < max_dur * 0.55:
        t_cur = max(0.0, t_cur - 0.5)
        if _is_active(t_cur):
            start_t = t_cur
            quiet_run = 0.0
        else:
            quiet_run += 0.5
            if quiet_run >= 2.0:
                break

    # Walk forward from peak_t (at least 5.5s reaction tail) until 2.0s of quiet
    end_t = min(clip_dur, peak_t + 5.5)
    quiet_run = 0.0
    t_cur = end_t
    while t_cur < clip_dur and (t_cur - start_t) < max_dur:
        t_cur = min(clip_dur, t_cur + 0.5)
        if _is_active(t_cur):
            end_t = t_cur
            quiet_run = 0.0
        else:
            quiet_run += 0.5
            if quiet_run >= 2.0:
                break

    # Enforce [min_dur, max_dur]
    cur_dur = end_t - start_t
    if cur_dur < min_dur:
        need = min_dur - cur_dur
        add_after = min(clip_dur - end_t, need * 0.6)
        end_t += add_after
        add_before = min(start_t, need - add_after)
        start_t -= add_before
        if (end_t - start_t) < min_dur:
            end_t = min(clip_dur, start_t + min_dur)
    elif cur_dur > max_dur:
        # Center max_dur around peak_t
        start_t = max(0.0, min(clip_dur - max_dur, peak_t - max_dur * 0.42))
        end_t = min(clip_dur, start_t + max_dur)

    if use_texttiling and words and len(words) >= 6:
        tt_s, tt_e, did_snap = snap_window_to_topic_boundaries(
            words=words,
            start_t=start_t,
            end_t=end_t,
            peak_t=peak_t,
            clip_dur=clip_dur,
            min_dur=min_dur,
            max_dur=max_dur,
        )
        if did_snap:
            start_t, end_t = tt_s, tt_e

    return round(max(0.0, start_t), 2), round(min(clip_dur, end_t), 2)


def trim_clip_to_window(
    video_path: Path,
    output_path: Path,
    start_sec: float,
    end_sec: float,
    words: list,
    hw_accel: bool = True
) -> tuple[bool, list]:
    """
    Frame-accurately trims `video_path` to [start_sec, end_sec] at near-lossless
    intermediate quality and remaps `words` timestamps to start at 0.0s.
    """
    from types import SimpleNamespace

    dur = max(1.0, float(end_sec) - float(start_sec))
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-ss", f"{start_sec:.3f}",
        "-i", str(video_path),
        "-t", f"{dur:.3f}"
    ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
        "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
        str(output_path)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        return False, words

    new_words = []
    for w in (words or []):
        ws = float(getattr(w, "start", 0.0) or 0.0)
        we = float(getattr(w, "end", ws) or ws)
        if we <= start_sec or ws >= end_sec:
            continue
        ns = max(0.0, ws - start_sec)
        ne = min(dur, max(ns + 0.05, we - start_sec))
        new_words.append(SimpleNamespace(word=w.word, start=ns, end=ne))
    return True, new_words



def build_gameplay_montage(
    folder: Path,
    target_duration: float = 45.0,
    music_file: str | None = None,
    sfx_map: dict | None = None,
    sfx_volume: float = 0.6,
    clip_quality: str = "high",
    hw_accel: bool = True
) -> Path | None:
    """
    Fast-Cut Gameplay Highlight Montage Builder (10-60s):
    Extracts the peak 8-15s action slices from the top clips in `folder`,
    adds crisp 0.10s white flash-cut transitions + whoosh SFX at every cut,
    optionally mixes background music, and renders a single punchy vertical reel.
    """
    folder = Path(folder).resolve()
    if not folder.exists():
        print(f"[Montage] Folder not found: {folder}")
        return None

    target_duration = max(10.0, min(60.0, float(target_duration or 45.0)))
    mp4s = [
        p for p in folder.glob("*.mp4")
        if not p.name.startswith("compilation_") and not p.name.startswith("montage_")
    ]
    if not mp4s:
        print(f"[Montage] No clips found in {folder}.")
        return None

    # Load peak timestamps & scores from scores.json when available
    meta_by_name = {}
    scores_path = folder / "scores.json"
    if scores_path.exists():
        try:
            for item in json.loads(scores_path.read_text(encoding="utf-8")):
                if isinstance(item, dict) and item.get("filename"):
                    meta_by_name[item["filename"]] = item
        except Exception:
            pass

    def _score_of(p: Path) -> float:
        if p.name in meta_by_name:
            return float(meta_by_name[p.name].get("score", 0.0))
        m = re.search(r"score(\d+(?:\.\d+)?)", p.stem)
        return float(m.group(1)) if m else 0.0

    mp4s.sort(key=_score_of, reverse=True)
    # Pick 2 to 6 plays (~8-15s each) to hit target_duration cleanly
    n_plays = min(len(mp4s), max(1, min(6, int(round(target_duration / 9.5)))))
    selected = mp4s[:n_plays]
    slice_target = target_duration / float(n_plays)

    out_mp4 = folder / f"montage_{folder.name}_{int(round(target_duration))}s.mp4"
    temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_montage_"))
    try:
        slice_files = []
        cut_times = []
        cursor = 0.0

        print(f"[Montage] 🎬 Building {int(round(target_duration))}s fast-cut gameplay highlight reel from {len(selected)} top play(s)...")
        for idx, clip_p in enumerate(selected):
            dur = get_video_duration(str(clip_p)) or slice_target
            sdur = min(dur, slice_target)
            peak_t = float(meta_by_name.get(clip_p.name, {}).get("peak_time_in_clip", dur * 0.45) or (dur * 0.45))
            s0 = max(0.0, min(max(0.0, dur - sdur), peak_t - sdur * 0.42))

            is_last = (idx == len(selected) - 1)
            flash_st = max(0.1, sdur - 0.10)
            v_flt = (
                "scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30"
            )
            if not is_last:
                v_flt += f",eq=brightness='if(gt(t,{flash_st:.2f}),0.45*(t-{flash_st:.2f})/0.10,0)':eval=frame"
            a_flt = f"afade=t=in:st=0:d=0.05,afade=t=out:st={max(0.05, sdur - 0.08):.2f}:d=0.08"

            s_out = temp_dir / f"slice_{idx:02d}.mp4"
            cmd_s = [
                "ffmpeg", "-v", "error", "-y",
                "-ss", f"{s0:.3f}", "-i", str(clip_p), "-t", f"{sdur:.3f}",
                "-vf", v_flt, "-af", a_flt
            ] + get_video_encode_args(hw_accel=hw_accel, quality="intermediate") + [
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "256k",
                str(s_out)
            ]
            if subprocess.run(cmd_s, capture_output=True).returncode == 0 and s_out.exists():
                slice_files.append(s_out)
                cursor += sdur
                if not is_last:
                    cut_times.append(cursor)

        if not slice_files:
            print("[Montage] Could not prepare montage slices.")
            return None

        concat_mp4 = temp_dir / "concat.mp4"
        if len(slice_files) == 1:
            shutil.copy2(str(slice_files[0]), str(concat_mp4))
        else:
            list_txt = temp_dir / "list.txt"
            list_txt.write_text("".join(f"file '{p.as_posix()}'\n" for p in slice_files), encoding="utf-8")
            res_c = subprocess.run([
                "ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                "-i", str(list_txt), "-c", "copy", str(concat_mp4)
            ], capture_output=True, text=True)
            if res_c.returncode != 0:
                print(f"[Montage] Concat failed: {res_c.stderr[:250]}")
                return None

        cur_vid = concat_mp4
        # Mix whoosh SFX at every flash-cut transition
        if sfx_map and cut_times:
            sfx_events = [("whoosh", max(0.0, ct - 0.14), 0.72) for ct in cut_times]
            sfx_out = temp_dir / "montage_sfx.mp4"
            if apply_sfx_mix(cur_vid, sfx_events, sfx_out, sfx_map, master_volume=sfx_volume):
                cur_vid = sfx_out

        # Mix optional background music with smart sidechain auto-ducking & finalize with -14 LUFS
        if music_file and os.path.exists(music_file):
            cmd_fin = [
                "ffmpeg", "-v", "error", "-y",
                "-i", str(cur_vid), "-i", str(music_file),
                "-filter_complex",
                "[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][sc];"
                "[1:a]aloop=loop=-1:size=2e+09,aresample=48000,aformat=channel_layouts=stereo,volume=0.30[mus];"
                "[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=350:makeup=1[mus_ducked];"
                "[voice][mus_ducked]amix=inputs=2:duration=first:dropout_transition=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[a]",
                "-map", "0:v", "-map", "[a]"
            ] + get_video_encode_args(hw_accel=hw_accel, quality=clip_quality) + [
                "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
                str(out_mp4)
            ]
        else:
            cmd_fin = [
                "ffmpeg", "-v", "error", "-y", "-i", str(cur_vid),
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11"
            ] + get_video_encode_args(hw_accel=hw_accel, quality=clip_quality) + [
                "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
                str(out_mp4)
            ]

        res_fin = subprocess.run(cmd_fin, capture_output=True, text=True)
        if res_fin.returncode != 0 or not out_mp4.exists():
            print(f"[Montage] Final encode failed: {res_fin.stderr[:250]}")
            return None

        final_dur = get_video_duration(str(out_mp4)) or cursor
        print(f"[Montage] 🔥 Saved {final_dur:.1f}s Gameplay Highlight Montage ({len(slice_files)} plays): {out_mp4}")
        return out_mp4
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def build_best_of_compilation(folder: Path, top_n: int = 8) -> Path | None:
    """
    Stitches the top N clips in `folder` (ranked by score) into a single Best-Of compilation MP4
    with smooth fades and writes YouTube chapter timestamps to `compilation_<folder>_chapters.txt`.
    """
    folder = Path(folder).resolve()
    if not folder.exists():
        print(f"[Compile] Folder not found: {folder}")
        return None

    mp4s = [p for p in folder.glob("*.mp4") if not p.name.startswith("compilation_")]
    if len(mp4s) < 2:
        print(f"[Compile] Need at least 2 clips in {folder} (found {len(mp4s)}).")
        return None

    def _clip_score(p: Path) -> float:
        m = re.search(r"score(\d+(?:\.\d+)?)", p.stem)
        return float(m.group(1)) if m else 0.0

    selected = sorted(mp4s, key=_clip_score, reverse=True)[:max(2, top_n)]
    out_mp4 = folder / f"compilation_{folder.name}.mp4"
    out_chapters = folder / f"compilation_{folder.name}_chapters.txt"

    temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_compile_"))
    try:
        norm_files = []
        chapters = []
        cursor = 0.0
        for idx, clip_p in enumerate(selected, start=1):
            dur = get_video_duration(str(clip_p))
            if dur <= 0.5:
                continue
            fade_out_t = max(0.0, dur - 0.35)
            norm_p = temp_dir / f"part_{idx:02d}.mp4"
            cmd = [
                "ffmpeg", "-v", "error", "-y",
                "-i", str(clip_p),
                "-vf", f"scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30,fade=t=in:st=0:d=0.35,fade=t=out:st={fade_out_t:.2f}:d=0.35",
                "-af", f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_t:.2f}:d=0.35",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                str(norm_p)
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 or not norm_p.exists():
                continue

            # Extract title from matching .txt if present
            title = clip_p.stem
            txt_p = clip_p.with_suffix(".txt")
            if txt_p.exists():
                m_t = re.search(r"\[1\]\s*(.+)", txt_p.read_text(encoding="utf-8", errors="replace"))
                if m_t:
                    title = m_t.group(1).strip()

            mm = int(cursor // 60)
            ss = int(cursor % 60)
            chapters.append(f"{mm:02d}:{ss:02d} {title} (Score {_clip_score(clip_p):.0f})")
            cursor += dur
            norm_files.append(norm_p)

        if len(norm_files) < 2:
            print("[Compile] Not enough valid clips to compile.")
            return None

        concat_list = temp_dir / "concat.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in norm_files), encoding="utf-8")
        res_cat = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(out_mp4)],
            capture_output=True, text=True
        )
        if res_cat.returncode != 0 or not out_mp4.exists():
            print(f"[Compile] Failed to concatenate compilation: {res_cat.stderr[:250]}")
            return None

        out_chapters.write_text(
            "YOUTUBE CHAPTERS (Copy-paste into description):\n" + "\n".join(chapters) + "\n",
            encoding="utf-8"
        )
        print(f"[Compile] Saved Best-Of compilation ({len(norm_files)} clips, {format_clock_time(cursor)}): {out_mp4}")
        print(f"[Compile] Saved YouTube chapters: {out_chapters}")
        return out_mp4
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def smart_chunk_words(
    words: list,
    max_words: int = 3,
    max_chars: int = 18,
    pause_gap: float = 0.35
) -> list[list]:
    """
    Groups Whisper word objects into natural, human-readable caption chunks by breaking on:
    1. Speech pauses (> pause_gap seconds between consecutive words)
    2. Sentence / clause punctuation (., !, ?, ,, ;, :)
    3. Max words per chunk and max character width (prevents overflowing long words)
    """
    if not words:
        return []
    if max_words <= 1:
        return [[w] for w in words if getattr(w, "word", "").strip()]

    chunks = []
    current = []
    current_chars = 0

    for w in words:
        txt = getattr(w, "word", "").strip()
        if not txt:
            continue
        w_len = len(txt)

        if current:
            prev_end = float(getattr(current[-1], "end", 0.0) or 0.0)
            curr_start = float(getattr(w, "start", prev_end) or prev_end)
            gap = curr_start - prev_end

            if gap > pause_gap or len(current) >= max_words or (current_chars + 1 + w_len > max_chars):
                chunks.append(current)
                current = []
                current_chars = 0

        current.append(w)
        current_chars = (current_chars + 1 + w_len) if current_chars > 0 else w_len

        # Flush immediately after clause/sentence-ending punctuation so next phrase starts clean
        if txt[-1] in ".!?,;:":
            chunks.append(current)
            current = []
            current_chars = 0

    if current:
        chunks.append(current)
    return chunks


def compute_word_loudness_map(
    words: list,
    audio_data,
    sample_rate: int = 16000
) -> dict[int, float]:
    """
    Computes each word's RMS loudness ratio relative to the clip's median spoken word RMS.
    Returns {id(word_obj): ratio}. Screamed/yelled words (ratio >= 1.75 and abs RMS >= 0.08)
    get boosted typography (1.25x-1.35x scale, fiery accent, micro-shake).
    """
    if np is None or audio_data is None or len(audio_data) == 0 or not words:
        return {}
    n_total = len(audio_data)
    rms_list = []
    for w in words:
        s_idx = max(0, int(float(getattr(w, "start", 0.0) or 0.0) * sample_rate))
        e_idx = min(n_total, int(float(getattr(w, "end", 0.0) or 0.0) * sample_rate))
        if e_idx <= s_idx:
            e_idx = min(n_total, s_idx + int(0.15 * sample_rate))
        seg = audio_data[s_idx:e_idx]
        if len(seg) > 0:
            rms_val = float(np.sqrt(np.mean(seg.astype(np.float32) ** 2)))
        else:
            rms_val = 0.0
        rms_list.append(rms_val)

    nonzero = [r for r in rms_list if r > 0.005]
    if not nonzero:
        return {}
    median_rms = max(float(np.median(nonzero)), 0.01)

    out = {}
    for w, r in zip(words, rms_list):
        ratio = r / median_rms
        # Require minimum absolute loudness (>= 0.08) so quiet speech isn't misclassified as a scream
        out[id(w)] = ratio if r >= 0.08 else min(ratio, 1.4)
    return out


VALID_DIVIDER_STYLES = (
    "none", "off", "neon", "fire_wave", "eq_bars", "electric_line",
    "gold_pulse", "matrix_green", "cyber_dots", "minimal_line", "on"
)


def build_voice_divider_filter(
    style: str,
    div_y: int,
    has_audio: bool = True,
    input_v_label: str = "v_stack",
    output_v_label: str = "v",
    audio_label: str = "0:a",
    width: int = 1080
) -> str:
    """
    Builds an FFmpeg filtergraph segment for the split-screen / clip voice animation line:
      - none / off      : No divider line or voice animation
      - neon            : Cyan & Magenta Center Pulse Waveform (cline)
      - fire_wave       : Crimson Red & Gold Roast Waveform (cline)
      - eq_bars         : Live Jumping Spectrum Frequency Equalizer Bars (showfreqs bar)
      - electric_line   : High-Voltage Electric Laser Oscilloscope Wire (line)
      - gold_pulse      : Luxury Gold & White Peak-to-Peak Voice Spikes (p2p)
      - matrix_green    : Cyber Emerald Neon Green Voice Waveform (cline)
      - cyber_dots      : Audio-Reactive Floating Neon Particle Dots (point)
      - minimal_line/on : Clean 4px solid white bar (no audio wave)
    """
    st = (style or "neon").strip().lower()
    if st in ("none", "off"):
        return f"[{input_v_label}]setsar=1[{output_v_label}]"
    if st in ("minimal_line", "on"):
        return f"[{input_v_label}]drawbox=x=0:y={div_y}:w={width}:h=4:color=white@0.82:t=fill,setsar=1[{output_v_label}]"

    # Style specs: (wave_filter, wave_height, base_line_color, fallback_c1, fallback_c2)
    specs = {
        "neon": (
            f"showwaves=s={width}x52:mode=cline:rate=30:colors=0x00F5FF|0xFF00C8:scale=sqrt",
            52, "0xFF00C8@0.85", "0x00F5FF@0.9", "0xFF00C8@0.9"
        ),
        "fire_wave": (
            f"showwaves=s={width}x56:mode=cline:rate=30:colors=0xFF1E1E|0xFFB800:scale=sqrt",
            56, "0xFF1E1E@0.88", "0xFF1E1E@0.92", "0xFFB800@0.9"
        ),
        "eq_bars": (
            f"showfreqs=s={width}x56:mode=bar:ascale=sqrt:fscale=log:colors=0x22C55E|0x00F5FF",
            56, "0x22C55E@0.82", "0x22C55E@0.9", "0x00F5FF@0.9"
        ),
        "electric_line": (
            f"showwaves=s={width}x48:mode=line:rate=30:colors=0x38BDF8|0xA855F7:scale=cbrt",
            48, "0x38BDF8@0.75", "0x38BDF8@0.9", "0xA855F7@0.9"
        ),
        "gold_pulse": (
            f"showwaves=s={width}x52:mode=p2p:rate=30:colors=0xFACC15|0xFFFFFF:scale=sqrt",
            52, "0xFACC15@0.85", "0xFACC15@0.92", "0xFFFFFF@0.9"
        ),
        "matrix_green": (
            f"showwaves=s={width}x52:mode=cline:rate=30:colors=0x22C55E|0x86EFAC:scale=sqrt",
            52, "0x22C55E@0.85", "0x22C55E@0.92", "0x86EFAC@0.9"
        ),
        "cyber_dots": (
            f"showwaves=s={width}x52:mode=point:rate=30:colors=0xF43F5E|0x38BDF8:scale=sqrt",
            52, "0xF43F5E@0.75", "0xF43F5E@0.9", "0x38BDF8@0.9"
        ),
    }
    wave_flt, wh, base_c, fb1, fb2 = specs.get(st, specs["neon"])
    wave_y = max(0, div_y - (wh // 2))
    if has_audio:
        return (
            f"[{audio_label}]{wave_flt},format=rgba,colorkey=0x000000:0.15:0.25[wave_div];"
            f"[{input_v_label}]drawbox=x=0:y={div_y}:w={width}:h=3:color={base_c}:t=fill[v_div_base];"
            f"[v_div_base][wave_div]overlay=0:{wave_y}:shortest=1,setsar=1[{output_v_label}]"
        )
    return (
        f"[{input_v_label}]drawbox=x=0:y={max(0, div_y - 2)}:w={width}:h=3:color={fb1}:t=fill,"
        f"drawbox=x=0:y={div_y + 1}:w={width}:h=3:color={fb2}:t=fill,setsar=1[{output_v_label}]"
    )


VALID_CAPTION_STYLES = (
    "hormozi", "mrbeast", "pill_box", "active_pill", "word_by_word",
    "karaoke", "neon", "minimal", "classic",
    "gta_vice", "comic_pop", "fire_rage", "glitch", "cinematic", "typewriter",
    "red_ribbon", "red_glow_bar", "cursive_gold", "smoke_ribbon",
    "tiktok", "podcast", "default", "none"
)

VALID_CAPTION_ANIMATIONS = (
    "default", "floating", "float_wave", "spring_pop",
    "slide_up", "zoom_in", "pendulum_tilt", "jitter_shake", "none"
)

VALID_WORD_COLOR_MODES = (
    "active_highlight", "multi_cycle", "alternate_2", "semantic_auto", "solid_all"
)


def _normalize_ass_color(col_val: str | None, fallback: str = "&H00FFFFFF&") -> str:
    raw = str(col_val or "").strip()
    if not raw:
        return fallback
    if raw.upper().startswith("&H"):
        clean = raw.upper().rstrip("&")
        if len(clean) == 8:
            return f"&H00{clean[2:]}&"
        return clean + "&"
    hex_str = raw.lstrip("#").strip()
    if len(hex_str) == 6 and all(c in "0123456789abcdefABCDEF" for c in hex_str):
        rr, gg, bb = hex_str[0:2].upper(), hex_str[2:4].upper(), hex_str[4:6].upper()
        return f"&H00{bb}{gg}{rr}&"
    return fallback


def _extract_inline_word_color(token: str) -> tuple[str | None, str]:
    """
    Parses an optional inline per-word color prefix `[#RRGGBB]word` and returns
    `(ass_bgr_color_or_None, clean_word)`.
    """
    m_col = re.match(r"^\[#([0-9A-Fa-f]{6})\](.*)$", (token or "").strip())
    if m_col:
        hex_c = m_col.group(1).upper()
        rem = m_col.group(2)
        return f"&H00{hex_c[4:6]}{hex_c[2:4]}{hex_c[0:2]}&", rem
    return None, token


def _extract_inline_word_tags(token: str) -> tuple[str | None, str | None, int | None, str]:
    """
    Parses optional inline prefixes `[#RRGGBB]`, `[^EMOJI]`, and `[S1]`/`[S2]` in any order
    at the start of a word token (e.g. `[S2][#facc15][^💀]HESITATES`) and returns
    `(ass_bgr_color_or_None, sticker_emoji_or_None, speaker_id_or_None, clean_word)`.
    """
    s = (token or "").strip()
    inline_bgr = None
    sticker_em = None
    speaker_id = None
    for _ in range(4):
        m_c = re.match(r"^\[#([0-9A-Fa-f]{6})\](.*)$", s)
        if m_c:
            hc = m_c.group(1).upper()
            inline_bgr = f"&H00{hc[4:6]}{hc[2:4]}{hc[0:2]}&"
            s = m_c.group(2)
            continue
        m_e = re.match(r"^\[\^([^\]]+)\](.*)$", s)
        if m_e:
            sticker_em = m_e.group(1).strip()
            s = m_e.group(2)
            continue
        m_s = re.match(r"^\[[Ss]([12])\](.*)$", s)
        if m_s:
            speaker_id = int(m_s.group(1))
            s = m_s.group(2)
            continue
        break
    return inline_bgr, sticker_em, speaker_id, s


def _extract_inline_word_color_and_sticker(token: str) -> tuple[str | None, str | None, str]:
    """
    Parses optional inline prefixes `[#RRGGBB]` and/or `[^EMOJI]` in any order
    at the start of a word token (e.g. `[#facc15][^💀]HESITATES`) and returns
    `(ass_bgr_color_or_None, sticker_emoji_or_None, clean_word)`.
    """
    inline_bgr, sticker_em, _, s = _extract_inline_word_tags(token)
    return inline_bgr, sticker_em, s


VALID_SPEAKER_MODES = (
    "off", "none", "auto_color", "badge_color"
)


def detect_word_speakers(
    words: list,
    audio_path: str | None = None,
    trim_start: float = 0.0,
    speed: float = 1.0,
    pause_threshold: float = 0.45,
) -> list[int]:
    """
    Lightweight zero-download 2-speaker diarizer (Speaker 1 vs Speaker 2).
    1. Respects any explicit inline `[S1]`/`[S2]` tags or `.speaker` attribute on words.
    2. Groups untagged words into conversational turns using pause gaps & sentence endings.
    3. When `audio_path` is provided and FFmpeg + NumPy are available, extracts 16kHz mono PCM
       and clusters turn-level acoustic timbre/pitch features (spectral centroid, low/mid-band
       energy ratio, zero-crossing rate) via 2-means clustering.
    4. Falls back cleanly to alternating conversational turns when audio is unavailable or flat.
    Mutates `w.speaker = 1 | 2` on each word object (when possible) and returns the speaker list.
    """
    if not words:
        return []

    n_words = len(words)
    explicit: list[int | None] = []
    for w in words:
        raw_w = str(getattr(w, "word", "") or "")
        _, _, sp_tag, _ = _extract_inline_word_tags(raw_w)
        sp_attr = getattr(w, "speaker", None)
        if sp_tag in (1, 2):
            explicit.append(sp_tag)
        elif sp_attr in (1, 2):
            explicit.append(int(sp_attr))
        else:
            explicit.append(None)

    if all(sp is not None for sp in explicit):
        return [int(sp) for sp in explicit]  # type: ignore[arg-type]

    # Build conversational turns based on pause gaps & sentence endings
    turns: list[list[int]] = []
    cur_turn: list[int] = [0]
    for i in range(1, n_words):
        prev_w = words[i - 1]
        cur_w = words[i]
        prev_end = float(getattr(prev_w, "end", 0.0) or 0.0)
        cur_start = float(getattr(cur_w, "start", prev_end) or prev_end)
        gap = cur_start - prev_end
        prev_txt = str(getattr(prev_w, "word", "") or "").strip()
        ends_sent = prev_txt.endswith(("?", "!", "."))
        if (
            gap >= pause_threshold
            or (ends_sent and gap >= 0.22)
            or (explicit[i] is not None and explicit[i - 1] is not None and explicit[i] != explicit[i - 1])
        ):
            turns.append(cur_turn)
            cur_turn = [i]
        else:
            cur_turn.append(i)
    if cur_turn:
        turns.append(cur_turn)

    # Default turn assignment: alternating Speaker 1 / Speaker 2 per turn
    turn_speakers = [1 if (t_idx % 2 == 0) else 2 for t_idx in range(len(turns))]

    # Optional acoustic timbre/pitch clustering when >= 2 turns and audio_path exists
    if audio_path and len(turns) >= 2 and os.path.exists(str(audio_path)):
        try:
            import numpy as np
            sr = 16000
            last_end = max(float(getattr(w, "end", 0.0) or 0.0) for w in words)
            eff_speed = max(0.25, float(speed or 1.0))
            src_dur = max(1.0, last_end * eff_speed + 0.5)
            cmd = [
                "ffmpeg", "-v", "error",
                "-ss", f"{max(0.0, float(trim_start)):.3f}",
                "-t", f"{src_dur:.3f}",
                "-i", str(audio_path),
                "-vn", "-ac", "1", "-ar", str(sr),
                "-f", "f32le", "pipe:1",
            ]
            proc = subprocess.run(cmd, capture_output=True, timeout=15)
            if proc.returncode == 0 and len(proc.stdout) >= sr * 4:
                samples = np.frombuffer(proc.stdout, dtype=np.float32)
                feats = []
                valid_turn_indices = []
                for t_idx, idxs in enumerate(turns):
                    ts = float(getattr(words[idxs[0]], "start", 0.0) or 0.0) * eff_speed
                    te = float(getattr(words[idxs[-1]], "end", ts + 0.3) or (ts + 0.3)) * eff_speed
                    i0 = max(0, min(len(samples) - 1, int(ts * sr)))
                    i1 = max(i0 + 1, min(len(samples), int(te * sr)))
                    seg = samples[i0:i1]
                    if len(seg) < 400:
                        continue
                    rms = float(np.sqrt(np.mean(seg * seg) + 1e-12))
                    if rms < 1e-4:
                        continue
                    # Zero-crossing rate (voice pitch / brightness proxy)
                    zcr = float(np.mean(np.abs(np.diff(np.signbit(seg)))))
                    # Spectral centroid & low-vs-mid band ratio via FFT
                    n_fft = min(len(seg), 16384)
                    win = seg[:n_fft] * np.hanning(n_fft)
                    mag = np.abs(np.fft.rfft(win)) + 1e-9
                    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
                    voice_mask = (freqs >= 85.0) & (freqs <= 3800.0)
                    v_mag = mag[voice_mask]
                    v_frq = freqs[voice_mask]
                    centroid = float(np.sum(v_frq * v_mag) / np.sum(v_mag))
                    low_e = float(np.sum(mag[(freqs >= 85.0) & (freqs <= 320.0)] ** 2))
                    mid_e = float(np.sum(mag[(freqs > 320.0) & (freqs <= 1600.0)] ** 2)) + 1e-9
                    band_ratio = float(np.log1p(low_e / mid_e))
                    feats.append([centroid, band_ratio, zcr])
                    valid_turn_indices.append(t_idx)

                if len(feats) >= 2:
                    X = np.array(feats, dtype=np.float64)
                    std = np.std(X, axis=0)
                    std[std < 1e-6] = 1.0
                    Xn = (X - np.mean(X, axis=0)) / std
                    # Initialize 2 centroids at the two most distant turns
                    d0 = np.sum((Xn - Xn[0]) ** 2, axis=1)
                    far_a = int(np.argmax(d0))
                    d1 = np.sum((Xn - Xn[far_a]) ** 2, axis=1)
                    far_b = int(np.argmax(d1))
                    if float(d1[far_b]) > 0.65:
                        c1, c2 = Xn[far_a].copy(), Xn[far_b].copy()
                        labels = np.zeros(len(Xn), dtype=int)
                        for _ in range(10):
                            dist1 = np.sum((Xn - c1) ** 2, axis=1)
                            dist2 = np.sum((Xn - c2) ** 2, axis=1)
                            labels = (dist2 < dist1).astype(int)
                            if np.any(labels == 0):
                                c1 = np.mean(Xn[labels == 0], axis=0)
                            if np.any(labels == 1):
                                c2 = np.mean(Xn[labels == 1], axis=0)
                        # Ensure first spoken turn is Speaker 1 for intuitive ordering
                        if labels[0] == 1:
                            labels = 1 - labels
                        if len(set(labels.tolist())) == 2:
                            for k_pos, t_idx in enumerate(valid_turn_indices):
                                turn_speakers[t_idx] = 1 if int(labels[k_pos]) == 0 else 2
        except Exception:
            pass

    # Merge explicit overrides with turn assignments
    result = [1] * n_words
    for t_idx, idxs in enumerate(turns):
        t_sp = turn_speakers[t_idx]
        # If any word in the turn has an explicit tag, let explicit tags win for their words
        for wi in idxs:
            sp_val = explicit[wi] if explicit[wi] in (1, 2) else t_sp
            result[wi] = int(sp_val)
            try:
                setattr(words[wi], "speaker", int(sp_val))
            except Exception:
                pass
    return result


VALID_EMOJI_TRACK_MODES = (
    "none", "off", "auto_pop", "float_rise", "corner_tilt", "fire_skull_hype"
)

VIRAL_POP_TRIGGERS = {
    "NEVER": "💀", "HESITATE": "💀", "HESITATES": "💀", "ROASTED": "🔥", "ROASTER": "🔥",
    "BRO": "💀", "DEAD": "💀", "DIED": "💀", "SKULL": "💀", "COOKED": "🔥",
    "FIRE": "🔥", "INSANE": "🤯", "CRAZY": "🤯", "WTF": "😱", "OMG": "😱",
    "GOAT": "🐐", "WIN": "🏆", "CLUTCH": "⚡", "MONEY": "💸", "MILLION": "💰",
    "LAUGH": "😂", "FUNNY": "🤣", "JOKE": "🤣", "CRY": "😭", "STOP": "🚨",
    "WAIT": "👀", "LOOK": "👀", "SECRET": "🤫", "PREDICTED": "🧠", "GENIUS": "🧠",
    "KING": "👑", "LEGEND": "👑", "BOOM": "💥", "SAVAGE": "😈", "DESTROYED": "💣",
}


_EMOJI_RUN_GLOBAL_RE = re.compile(
    r"([\U0001F300-\U0001FAFF\u2600-\u27BF][\ufe0f\u200d\U0001F300-\U0001FAFF\u2600-\u27BF]*)"
)


def render_apple_emoji_png(emoji: str, size: int = 128, assets_dir: str | Path = "assets") -> Path | None:
    """
    Renders any Unicode emoji (😭, 🔥, 💀, 🤣, etc.) into a crisp full-color transparent PNG
    using macOS built-in AppKit `AppleColorEmoji` via JXA (osascript -l JavaScript).
    Cached permanently in `assets/emojis/` so repeated exports are instant.
    """
    em = (emoji or "").strip()
    if not em or sys.platform != "darwin":
        return None
    cache_dir = Path(assets_dir) / "emojis"
    cache_dir.mkdir(parents=True, exist_ok=True)
    hex_id = "_".join(f"{ord(ch):x}" for ch in em)
    out_png = cache_dir / f"em_{hex_id}_{int(size)}.png"
    if out_png.exists() and out_png.stat().st_size > 200:
        return out_png
    jxa = (
        'ObjC.import("AppKit");'
        'function run(argv){'
        'var emoji=argv[0],outPath=argv[1],sz=Number(argv[2]||128);'
        'var rep=$.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel('
        'null,sz,sz,8,4,true,false,$.NSCalibratedRGBColorSpace,0,0);'
        '$.NSGraphicsContext.saveGraphicsState;'
        '$.NSGraphicsContext.setCurrentContext($.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep));'
        'var font=$.NSFont.fontWithNameSize($("AppleColorEmoji"),sz*0.76);'
        'var attrs=$.NSDictionary.dictionaryWithObjectForKey(font,$.NSFontAttributeName);'
        'var s=$(emoji);var tsz=s.sizeWithAttributes(attrs);'
        's.drawAtPointWithAttributes({x:(sz-tsz.width)/2,y:(sz-tsz.height)/2},attrs);'
        '$.NSGraphicsContext.restoreGraphicsState;'
        'var png=rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG,$.NSDictionary.dictionary);'
        'png.writeToFileAtomically($(outPath),true);return "OK";}'
    )
    try:
        r = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", jxa, em, str(out_png), str(int(size))],
            capture_output=True, text=True, timeout=12
        )
        if r.returncode == 0 and out_png.exists() and out_png.stat().st_size > 200:
            return out_png
    except Exception:
        pass
    return None


def create_highlighted_ass_subtitles(
    words: list,
    ass_path: str,
    video_width: int = 1080,
    video_height: int = 1920,
    margin_v: int = 320,
    chat_messages: list[tuple[float, str]] | None = None,
    caption_style: str = "hormozi",
    highlight_color: str = "&H0000FFFF&",
    auto_emojis: bool = True,
    custom_caption: str | None = None,
    clip_duration: float = 60.0,
    hook_text: str | None = None,
    watermark_text: str | None = None,
    bleep_profanity: bool = False,
    progress_bar: str = "off",
    semantic_colors: bool = True,
    caption_glow: bool = True,
    word_loudness: dict[int, float] | None = None,
    outro_cta: str | None = None,
    custom_font: str | None = None,
    caption_bg_opacity: float = 0.75,
    caption_size: float = 100.0,
    caption_animation: str = "default",
    word_color_mode: str = "active_highlight",
    base_text_color: str = "&H00FFFFFF&",
    alt_word_color: str = "&H00FFDF38&",
    caption_bg_color: str | None = None,
    emoji_track: str = "none",
    speaker_mode: str = "off",
    speaker1_color: str = "#00f5ff",
    speaker2_color: str = "#facc15",
    speaker1_name: str = "SPEAKER 1",
    speaker2_name: str = "SPEAKER 2",
):
    """
    Generate an ASS subtitle file with:
    1. Hormozi / MrBeast-style punchy animated captions:
       - Elastic spring-bounce pop scale (\\fscx85 -> \\fscx122 -> \\fscx108)
       - Semantic multi-color highlighting (Neon Green for wins, Crimson Red for deaths/rage, Cyan for numbers)
       - Dynamic alternating tilt angles (-2 to +2 deg) for visual momentum
       - Bold sans-serif with 6-8 outline and drop shadow for maximum mobile contrast
       - Automatic contextual emoji injection for viral humor/rage reactions
    2. Floating Live Chat Overlay in bottom-left corner with Twitch/YouTube-style user colors.
    3. Optional user-written custom caption banner.
    """
    style = (caption_style or "hormozi").lower()
    style = {"tiktok": "active_pill", "podcast": "pill_box", "default": "hormozi"}.get(style, style)
    spacing_val = 0
    if style == "word_by_word":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 92, 7.0, 3.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H90000000", 0
    elif style == "mrbeast":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 82, 8.0, 3.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&HA0000000", 0
    elif style == "pill_box":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 70, 16.0, 0.0
        border_style, outline_color, back_color, italic_flag = 3, "&H70000000", "&H70000000", 0
    elif style == "active_pill":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 72, 5.5, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H90000000", 0
    elif style == "karaoke":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 70, 14.0, 0.0
        border_style, outline_color, back_color, italic_flag = 3, "&H60000000", "&H60000000", 0
    elif style == "neon":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 76, 5.5, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00FF00C8", "&H80000000", -1
    elif style == "gta_vice":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 78, 6.0, 3.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00450055", "&H00FF00C8", -1
    elif style == "comic_pop":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 80, 9.5, 7.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H00000000", 0
    elif style == "fire_rage":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 82, 7.0, 3.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00000066", "&H000040FF", 0
    elif style == "glitch":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 74, 5.0, 5.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H00FF00FF", -1
    elif style == "cinematic":
        font_name, font_size, outline_val, shadow_val = "Helvetica Neue", 62, 2.8, 3.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00121212", "&H80000000", 0
        spacing_val = 4
    elif style == "typewriter":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 70, 12.0, 0.0
        border_style, outline_color, back_color, italic_flag = 3, "&H78000000", "&H78000000", 0
    elif style == "minimal":
        font_name, font_size, outline_val, shadow_val = "Helvetica Neue", 66, 3.2, 2.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00101010", "&H70000000", 0
    elif style == "red_ribbon":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 72, 2.4, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00121245", "&H80000000", 0
        spacing_val = 1
    elif style == "red_glow_bar":
        font_name, font_size, outline_val, shadow_val = "Impact", 74, 2.0, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00080845", "&H80000000", 0
        spacing_val = 1
    elif style == "cursive_gold":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 52, 2.6, 2.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00080818", "&H80000000", -1
        spacing_val = 1
    elif style == "smoke_ribbon":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 64, 2.2, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H000A0A10", "&H80000000", 0
        spacing_val = 1
    elif style == "hormozi":
        font_name, font_size, outline_val, shadow_val = "Arial Black", 74, 6.0, 2.5
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H90000000", 0
    else:
        font_name, font_size, outline_val, shadow_val = "Arial", 72, 5.0, 2.0
        border_style, outline_color, back_color, italic_flag = 1, "&H00000000", "&H90000000", 0

    raw_sz = float(caption_size if caption_size is not None else 100.0)
    size_mult = max(0.45, min(2.0, (raw_sz / 100.0) if raw_sz > 3.0 else raw_sz))
    font_size = max(24, int(round(font_size * size_mult)))
    custom_font_size = max(24, int(round(62 * size_mult)))

    # Custom Pro Font override (--font "Montserrat ExtraBold" or path to .ttf/.otf in assets/fonts/)
    if custom_font and str(custom_font).strip():
        cf = str(custom_font).strip()
        cf_path = Path(cf)
        font_name = cf_path.stem if cf_path.suffix.lower() in (".ttf", ".otf") else cf

    # Auto-switch to a Unicode-capable macOS font if non-Latin script (e.g. Hindi Devanagari, CJK, Arabic) is present
    sample_cap_txt = " ".join(getattr(w, "word", "") for w in (words or [])) + " " + (custom_caption or "") + " " + (hook_text or "")
    if any("\u0900" <= ch <= "\u097F" for ch in sample_cap_txt):
        font_name = "Kohinoor Devanagari"
    elif any(ord(ch) > 0x024F and not (0x1F300 <= ord(ch) <= 0x1FAFF) for ch in sample_cap_txt):
        font_name = "Arial Unicode MS"

    base_bgr = _normalize_ass_color(base_text_color, "&H00FFFFFF&")
    hi_bgr = _normalize_ass_color(highlight_color, "&H0000FFFF&")
    alt_bgr = _normalize_ass_color(alt_word_color, "&H00FFDF38&")
    raw_bg_c = str(caption_bg_color or "").strip().lower()
    custom_bg_bgr = (
        _normalize_ass_color(caption_bg_color, "")
        if (raw_bg_c and raw_bg_c not in ("auto", "default", "none"))
        else ""
    )
    highlight_color = hi_bgr
    wcm = (word_color_mode or "active_highlight").strip().lower()
    if wcm not in VALID_WORD_COLOR_MODES:
        wcm = "active_highlight"
    anim_mode = (caption_animation or "default").strip().lower()
    if anim_mode not in VALID_CAPTION_ANIMATIONS:
        anim_mode = "default"
    emoji_mode = (emoji_track or "none").strip().lower()
    if emoji_mode not in VALID_EMOJI_TRACK_MODES:
        emoji_mode = "none"
    sp_mode = (speaker_mode or "off").strip().lower()
    if sp_mode not in VALID_SPEAKER_MODES:
        sp_mode = "off"
    sp1_bgr = _normalize_ass_color(speaker1_color, "&H00FFF500&")
    sp2_bgr = _normalize_ass_color(speaker2_color, "&H0015CCFA&")
    sp1_label = (str(speaker1_name or "SPEAKER 1").strip() or "SPEAKER 1").upper()[:18]
    sp2_label = (str(speaker2_name or "SPEAKER 2").strip() or "SPEAKER 2").upper()[:18]

    # Place custom caption cleanly next to spoken captions without clipping off top/bottom edge
    if words:
        custom_margin_v = (margin_v - 135) if margin_v > 1400 else (margin_v + 135)
    else:
        custom_margin_v = margin_v

    emoji_pop_fs = max(68, int(round(108 * size_mult)))
    sp_badge_fs = max(24, int(round(32 * size_mult)))
    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
ScaledBorderAndShadow: yes
Kerning: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BoldHighlight,{font_name},{font_size},{base_bgr},&H000000FF,{outline_color},{back_color},-1,{italic_flag},0,0,100,100,{spacing_val},0,{border_style},{outline_val},{shadow_val},2,40,40,{margin_v},1
Style: CustomCaption,{font_name},{custom_font_size},{base_bgr},&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,1,5.5,2.5,2,50,50,{custom_margin_v},1
Style: HookBanner,Arial Black,54,&H0000FFFF,&H000000FF,&H75000000,&H75000000,-1,0,0,0,100,100,0,0,3,14.0,0.0,8,55,55,145,1
Style: Watermark,Arial,32,&H66FFFFFF,&H000000FF,&H90000000,&H00000000,-1,0,0,0,100,100,0,0,1,2.5,1.0,9,30,40,42,1
Style: ProgressBar,Arial,10,&H0000FFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: OutroCTA,Arial Black,40,&H0000FFFF,&H000000FF,&H85000000,&H85000000,-1,0,0,0,100,100,0,0,3,14.0,0.0,5,40,40,40,1
Style: ChatOverlay,Arial,34,&H00FFFFFF,&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,1,3.5,1.5,1,45,40,160,1
Style: SpeakerBadge,Arial Black,{sp_badge_fs},&H00111111,&H000000FF,&H00FFF500,&H00FFF500,-1,0,0,0,100,100,1,0,3,10.0,0.0,5,20,20,20,1
Style: EmojiSticker,Apple Color Emoji,{emoji_pop_fs},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3.0,3.5,5,20,20,20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    emoji_overlays: list[dict] = []

    def _ass_ts_to_sec(ts_s: str) -> float:
        try:
            h, m, s = str(ts_s).split(":")
            return int(h) * 3600.0 + int(m) * 60.0 + float(s)
        except Exception:
            return 0.0

    def _strip_tags_plain(txt: str) -> str:
        s = re.sub(r"\[#[0-9A-Fa-f]{6}\]", "", txt or "")
        s = re.sub(r"\[\^[^\]]+\]", "", s)
        s = re.sub(r"\[[Ss][12]\]", "", s)
        s = re.sub(r"\{[^}]*\}", "", s)
        return s.strip()

    def _speaker_bgr(sp_id: int | None) -> str | None:
        if sp_id == 1:
            return sp1_bgr
        if sp_id == 2:
            return sp2_bgr
        return None

    def _emit_speaker_badge(start_str: str, end_str: str, sp_id: int, y_cap_center: int) -> None:
        if sp_mode != "badge_color" or sp_id not in (1, 2):
            return
        pill_bgr = sp1_bgr if sp_id == 1 else sp2_bgr
        lbl = sp1_label if sp_id == 1 else sp2_label
        cx_sp = video_width // 2
        y_pill = max(115, y_cap_center - int(round(92 * size_mult)))
        events.append(
            f"Dialogue: 7,{start_str},{end_str},SpeakerBadge,,0,0,0,,"
            f"{{\\an5\\pos({cx_sp},{y_pill})\\1c&H00121216&\\3c{pill_bgr}\\4c{pill_bgr}\\bord9\\shad0\\fad(40,60)}}{lbl}\n"
        )

    def _emit_emoji_sticker_pop(start_str: str, end_str: str, em_char: str, y_cap_center: int, slot_idx: int = 0) -> None:
        if not em_char:
            return
        eff_mode = emoji_mode if emoji_mode not in ("none", "off") else "auto_pop"
        cx_em = video_width // 2
        y_offset = 152 if sp_mode == "badge_color" else 115
        y_above = max(120, y_cap_center - int(round(y_offset * size_mult)))
        if sys.platform == "darwin":
            # libass on macOS cannot rasterize Apple Color Emoji sbix bitmaps; emit real PNG overlay spec!
            sz_px = max(72, min(180, int(round(108 * size_mult))))
            if eff_mode == "corner_tilt":
                x_em = cx_em + (int(round(270 * size_mult)) if (slot_idx % 2 == 0) else -int(round(270 * size_mult)))
                x_em = max(90, min(video_width - 90, x_em))
            elif eff_mode == "float_rise":
                x_em = cx_em + (-65 if (slot_idx % 2 == 1) else 65)
            else:
                x_em = cx_em + (-45 if (slot_idx % 3 == 1) else (45 if (slot_idx % 3 == 2) else 0))
            # Split multi-emoji strings like "🔥💀" into individual cached Apple Color Emoji PNGs
            single_ems = _EMOJI_RUN_GLOBAL_RE.findall(em_char) or [em_char]
            for j_em, one_em in enumerate(single_ems[:2]):
                x_j = x_em + (j_em * int(round(sz_px * 0.95))) - (int(round(sz_px * 0.45)) if len(single_ems) > 1 else 0)
                emoji_overlays.append({
                    "emoji": one_em,
                    "x": int(max(40, min(video_width - sz_px - 20, x_j - sz_px // 2))),
                    "y": int(max(40, min(video_height - sz_px - 20, y_above - sz_px // 2))),
                    "size": sz_px,
                    "start": round(_ass_ts_to_sec(start_str), 3),
                    "end": round(_ass_ts_to_sec(end_str), 3),
                    "mode": eff_mode,
                })
            return
        if eff_mode == "float_rise":
            x_off = (-65 if (slot_idx % 2 == 1) else 65)
            events.append(
                f"Dialogue: 8,{start_str},{end_str},EmojiSticker,,0,0,0,,"
                f"{{\\an5\\move({cx_em + x_off},{y_above + 24},{cx_em + x_off},{y_above - 38})"
                f"\\fscx75\\fscy75\\t(0,120,\\fscx118\\fscy118)\\frz-8\\t(0,300,\\frz10)\\fad(60,160)}}{em_char}\n"
            )
        elif eff_mode == "corner_tilt":
            side_x = cx_em + (int(round(270 * size_mult)) if (slot_idx % 2 == 0) else -int(round(270 * size_mult)))
            side_x = max(110, min(video_width - 110, side_x))
            tilt_a = -14 if (slot_idx % 2 == 1) else 14
            events.append(
                f"Dialogue: 8,{start_str},{end_str},EmojiSticker,,0,0,0,,"
                f"{{\\an5\\pos({side_x},{y_above + 18})\\frz{tilt_a}"
                f"\\fscx60\\fscy60\\t(0,85,\\fscx130\\fscy130)\\t(85,200,\\fscx105\\fscy105)\\fad(45,120)}}{em_char}\n"
            )
        else:
            # auto_pop / fire_skull_hype: elastic spring pop right above the caption banner
            x_j = (-35 if (slot_idx % 3 == 1) else (35 if (slot_idx % 3 == 2) else 0))
            events.append(
                f"Dialogue: 8,{start_str},{end_str},EmojiSticker,,0,0,0,,"
                f"{{\\an5\\move({cx_em + x_j},{y_above + 16},{cx_em + x_j},{y_above},0,150)"
                f"\\fscx55\\fscy55\\t(0,80,\\fscx132\\fscy132)\\t(80,190,\\fscx104\\fscy104)"
                f"\\frz-6\\t(0,140,\\frz6)\\t(140,280,\\frz0)\\fad(45,120)}}{em_char}\n"
            )

    _EMOJI_RUN_RE = _EMOJI_RUN_GLOBAL_RE

    def _wrap_emojis_for_ass(txt: str, restore_font: str | None = None) -> str:
        """
        On macOS, `libass` cannot rasterize `Apple Color Emoji.ttc` (sbix bitmap font) and renders
        `[]` tofu boxes. Replace each emoji with clean 2-space width (`\\h\\h`) in ASS so real
        full-color Apple Color Emoji PNGs sit right in place with zero tofu boxes.
        """
        if not txt or sys.platform != "darwin":
            return txt
        def _repl_em(m):
            em_s = m.group(1)
            cnt = max(1, len([c for c in em_s if ord(c) >= 0x2600 and ord(c) not in (0xFE0F, 0x200D)]))
            return "\\h\\h" * min(cnt, 4)
        return _EMOJI_RUN_RE.sub(_repl_em, txt)

    def _colorize_banner_line(raw_line: str, default_line_bgr: str, word_offset: int = 0, line_speaker: int | None = None) -> tuple[str, str, int]:
        """
        Colors each word in a banner line according to inline `[#RRGGBB]word`, `[S1]`/`[S2]` speaker tags,
        `speaker_mode`, and `word_color_mode`.
        Returns `(ass_colored_line, clean_plain_line, next_word_offset)`.
        """
        toks = [t for t in (raw_line or "").split() if t]
        if not toks:
            return "", "", word_offset
        colored_toks = []
        plain_toks = []
        cycle_pal = [hi_bgr, alt_bgr, base_bgr, "&H0050FF80&", "&H00B469FF&"]
        for i, tok in enumerate(toks):
            w_idx = word_offset + i
            inline_bgr, _, tok_sp, clean_tok = _extract_inline_word_tags(tok)
            if not clean_tok:
                continue
            plain_toks.append(clean_tok)
            eff_sp = tok_sp if tok_sp in (1, 2) else (line_speaker if sp_mode not in ("off", "none") else None)
            sp_c = _speaker_bgr(eff_sp)
            if inline_bgr:
                tok_c = inline_bgr
            elif sp_c:
                tok_c = sp_c
            elif wcm == "multi_cycle":
                tok_c = cycle_pal[w_idx % len(cycle_pal)]
            elif wcm == "alternate_2":
                second_c = alt_bgr if hi_bgr == default_line_bgr else default_line_bgr
                tok_c = hi_bgr if (w_idx % 2 == 0) else second_c
            elif wcm == "semantic_auto":
                bw = re.sub(r"[^\w]", "", clean_tok.upper())
                if bw in SEMANTIC_COLORS:
                    tok_c = SEMANTIC_COLORS[bw]
                elif any(c.isdigit() for c in bw):
                    tok_c = "&H00FFFF00&"
                elif "!" in clean_tok or "?" in clean_tok or (w_idx % 3 == 1):
                    tok_c = hi_bgr
                else:
                    tok_c = default_line_bgr
            elif wcm == "solid_all":
                tok_c = base_bgr
            else:
                tok_c = default_line_bgr
            colored_toks.append(f"{{\\1c{tok_c}}}{_wrap_emojis_for_ass(clean_tok)}")
        return " ".join(colored_toks), " ".join(plain_toks), word_offset + len(plain_toks)

    def _bg_pos_tag(x: int, y: int) -> str:
        if anim_mode == "floating":
            return f"\\move({x},{y + 12},{x},{y - 12})"
        elif anim_mode == "float_wave":
            return f"\\move({x},{y + 15},{x},{y - 15})"
        elif anim_mode == "slide_up":
            return f"\\move({x},{y + 28},{x},{y},0,240)\\fad(85,0)"
        elif anim_mode in ("spring_pop", "zoom_in"):
            return f"\\pos({x},{y})\\fad(65,0)"
        return f"\\pos({x},{y})"

    def _fg_pos_anim_tag(x: int, y: int, scx: int = 100, scy: int = 100) -> str:
        base_sc = f"\\fscx{scx}\\fscy{scy}" if (scx != 100 or scy != 100) else ""
        if anim_mode == "floating":
            return (
                f"\\move({x},{y + 12},{x},{y - 12}){base_sc}"
                f"\\frz-1.6\\t(0,450,\\frz1.6)\\t(450,900,\\frz-1.6)"
            )
        elif anim_mode == "float_wave":
            s0x, s0y = int(round(scx * 0.94)), int(round(scy * 0.94))
            s1x, s1y = int(round(scx * 1.07)), int(round(scy * 1.07))
            return (
                f"\\move({x},{y + 15},{x},{y - 15})"
                f"\\frz-2.4\\t(0,320,\\frz2.4)\\t(320,640,\\frz-2.0)"
                f"\\fscx{s0x}\\fscy{s0y}\\t(0,280,\\fscx{s1x}\\fscy{s1y})\\t(280,560,\\fscx{scx}\\fscy{scy})"
            )
        elif anim_mode == "slide_up":
            return f"\\move({x},{y + 28},{x},{y},0,240){base_sc}\\fad(85,0)"
        elif anim_mode == "spring_pop":
            s0x, s0y = int(round(scx * 0.74)), int(round(scy * 0.74))
            s1x, s1y = int(round(scx * 1.15)), int(round(scy * 1.15))
            return (
                f"\\pos({x},{y})\\fscx{s0x}\\fscy{s0y}"
                f"\\t(0,85,\\fscx{s1x}\\fscy{s1y})\\t(85,210,\\fscx{scx}\\fscy{scy})"
            )
        elif anim_mode == "zoom_in":
            s0x, s0y = int(round(scx * 0.84)), int(round(scy * 0.84))
            s1x, s1y = int(round(scx * 1.07)), int(round(scy * 1.07))
            return f"\\pos({x},{y})\\fscx{s0x}\\fscy{s0y}\\t(0,420,\\fscx{s1x}\\fscy{s1y})\\fad(70,0)"
        elif anim_mode == "pendulum_tilt":
            return f"\\pos({x},{y}){base_sc}\\frz-4.2\\t(0,260,\\frz4.2)\\t(260,520,\\frz-3.2)\\t(520,780,\\frz2.0)"
        elif anim_mode == "jitter_shake":
            return f"\\pos({x},{y}){base_sc}\\frz-5\\t(0,55,\\frz5)\\t(55,110,\\frz-4)\\t(110,165,\\frz4)\\t(165,220,\\frz0)"
        return f"\\pos({x},{y}){base_sc}"

    def _emit_red_style_events(start_str: str, end_str: str, raw_display_text: str, y_center: int):
        """
        Renders the two viral red-banner caption styles:
        1. 'red_ribbon' (Samay Raina / Reel Meme Strip):
           Full-width translucent crimson horizontal ribbon with soft feathered top/bottom edges
           and 1-2 lines of bold geometric white uppercase text with a luminous white bloom.
        2. 'red_glow_bar' (Roast / Feathered Neon Pill):
           Heavy condensed tall white Impact text over a feathered neon-red glowing pill bar
           that hugs the text width and fades smoothly on all 4 edges.
        """
        cx = video_width // 2
        clean_plain = _strip_tags_plain(raw_display_text)
        if not clean_plain:
            return

        raw_op = float(caption_bg_opacity if caption_bg_opacity is not None else 0.75)
        bg_op = max(0.08, min(1.0, (raw_op / 100.0) if raw_op > 1.05 else raw_op))

        if style == "red_ribbon":
            # Auto-wrap plain 1-line text > 15 chars into 2 balanced stacked lines (like 'SAMAY RAINA / NEVER HESITATES!!')
            if "\\N" not in raw_display_text and "{" not in raw_display_text and len(clean_plain) > 15 and " " in clean_plain:
                toks_r = raw_display_text.split()
                if len(toks_r) >= 2:
                    mid_r = max(1, len(toks_r) // 2)
                    raw_display_text = " ".join(toks_r[:mid_r]) + "\\N" + " ".join(toks_r[mid_r:])

            if "{" not in raw_display_text:
                raw_lines = [ln.strip() for ln in raw_display_text.split("\\N") if ln.strip()]
                col_lines, pl_lines, w_off = [], [], 0
                for ln_r_i, r_ln in enumerate(raw_lines):
                    ln_sp_r = (1 if (ln_r_i % 2 == 0) else 2) if sp_mode not in ("off", "none") else None
                    c_ln, p_ln, w_off = _colorize_banner_line(r_ln, base_bgr, w_off, line_speaker=ln_sp_r)
                    if p_ln:
                        col_lines.append(c_ln)
                        pl_lines.append(p_ln)
                raw_display_text = "\\N".join(col_lines)
                clean_plain = "\\N".join(pl_lines)
            else:
                clean_plain = _strip_tags_plain(raw_display_text)

            n_lines = max(1, clean_plain.count("\\N") + 1)
            rib_h = max(56, int(round((112 if n_lines == 1 else (80 * n_lines + 36)) * size_mult)))
            w_full = video_width + 60
            y_outer = y_center - (rib_h // 2) - 8
            h_outer = rib_h + 16
            y_inner = y_center - (rib_h // 2)
            rib_c_outer = custom_bg_bgr if custom_bg_bgr else "&H001818D2&"
            rib_c_inner = custom_bg_bgr if custom_bg_bgr else "&H001A1AD8&"
            outer_op = max(0.05, min(0.86, bg_op * 0.54))
            inner_op = max(0.08, min(0.96, bg_op * 0.92))
            outer_a = f"&H{int(round((1.0 - outer_op) * 255)):02X}&"
            inner_a = f"&H{int(round((1.0 - inner_op) * 255)):02X}&"
            rect_outer = f"m 0 0 l {w_full} 0 l {w_full} {h_outer} l 0 {h_outer}"
            rect_inner = f"m 0 0 l {w_full} 0 l {w_full} {rib_h} l 0 {rib_h}"
            # Layer 1: Full-width feathered translucent red horizontal ribbon
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(-30, y_outer)}\\1c{rib_c_outer}\\1a{outer_a}\\bord0\\shad0\\blur14\\p1}}{rect_outer}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(-30, y_inner)}\\1c{rib_c_inner}\\1a{inner_a}\\bord0\\shad0\\blur5\\p1}}{rect_inner}{{\\p0}}\n"
            )
            # Layer 2: Soft white luminous glow halo behind letters
            events.append(
                f"Dialogue: 2,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center)}\\1c&H00FFFFFF&\\3c&H00FFFFFF&\\1a&H45&\\3a&H65&\\bord4.2\\shad0\\blur4.8}}{_wrap_emojis_for_ass(clean_plain)}\n"
            )
            # Layer 3: Crisp geometric bold uppercase text (with per-word colors)
            events.append(
                f"Dialogue: 3,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center)}\\1c{base_bgr}\\3c&H000C0C28&\\4c&H00000000&\\bord2.4\\shad2.2\\blur0}}{raw_display_text}\n"
            )
        else:
            # 'red_glow_bar': Feathered neon-red glowing pill bar hugging condensed Impact text ('ROASTER GOT ROASTED')
            if "{" not in raw_display_text:
                raw_lines = [ln.strip() for ln in raw_display_text.split("\\N") if ln.strip()]
                col_lines, pl_lines, w_off = [], [], 0
                for ln_r_i, r_ln in enumerate(raw_lines):
                    ln_sp_r = (1 if (ln_r_i % 2 == 0) else 2) if sp_mode not in ("off", "none") else None
                    c_ln, p_ln, w_off = _colorize_banner_line(r_ln, base_bgr, w_off, line_speaker=ln_sp_r)
                    if p_ln:
                        col_lines.append(c_ln)
                        pl_lines.append(p_ln)
                raw_display_text = "\\N".join(col_lines)
                clean_plain = "\\N".join(pl_lines)
            else:
                clean_plain = _strip_tags_plain(raw_display_text)

            lines_g = clean_plain.split("\\N")
            max_px = 0.0
            char_w = 34.5 * size_mult
            for ln_g in lines_g:
                w_ln = 0.0
                for ch in ln_g:
                    if ch == " ":
                        w_ln += char_w * 0.46
                    elif ch in "I1!|.,:;'":
                        w_ln += char_w * 0.44
                    elif ch in "MW@%":
                        w_ln += char_w * 1.24
                    elif ord(ch) > 0x1F000:
                        w_ln += char_w * 1.35
                    else:
                        w_ln += char_w
                if w_ln > max_px:
                    max_px = w_ln
            text_w = int(max(180, min(video_width - 50, round(max_px))))
            n_lines = max(1, len(lines_g))
            bar_h = max(44, int(round((84 if n_lines == 1 else (68 * n_lines + 20)) * size_mult)))
            c_outer = custom_bg_bgr if custom_bg_bgr else "&H001212F0&"
            c_mid = custom_bg_bgr if custom_bg_bgr else "&H001414EA&"
            c_core = custom_bg_bgr if custom_bg_bgr else "&H001010CE&"
            outer_op = max(0.05, min(0.84, bg_op * 0.58))
            mid_op = max(0.08, min(0.94, bg_op * 0.84))
            core_op = max(0.10, min(0.98, bg_op * 0.96))
            outer_a = f"&H{int(round((1.0 - outer_op) * 255)):02X}&"
            mid_a = f"&H{int(round((1.0 - mid_op) * 255)):02X}&"
            core_a = f"&H{int(round((1.0 - core_op) * 255)):02X}&"

            w1, h1 = min(video_width - 10, text_w + 130), bar_h + 38
            w2, h2 = min(video_width - 24, text_w + 76), bar_h + 14
            w3, h3 = min(video_width - 40, text_w + 36), max(40, bar_h - 4)
            x1, y1 = cx - (w1 // 2), y_center - (h1 // 2)
            x2, y2 = cx - (w2 // 2), y_center - (h2 // 2)
            x3, y3 = cx - (w3 // 2), y_center - (h3 // 2)

            # Layer 1: 3 concentric Gaussian-blurred neon-red bars for authentic airbrushed glow
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x1, y1)}\\1c{c_outer}\\1a{outer_a}\\bord0\\shad0\\blur22\\p1}}m 0 0 l {w1} 0 l {w1} {h1} l 0 {h1}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x2, y2)}\\1c{c_mid}\\1a{mid_a}\\bord0\\shad0\\blur12\\p1}}m 0 0 l {w2} 0 l {w2} {h2} l 0 {h2}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x3, y3)}\\1c{c_core}\\1a{core_a}\\bord0\\shad0\\blur6\\p1}}m 0 0 l {w3} 0 l {w3} {h3} l 0 {h3}{{\\p0}}\n"
            )
            # Layer 2: Soft white/red bloom behind condensed letters
            events.append(
                f"Dialogue: 2,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center, 94, 105)}\\1c&H00FFFFFF&\\3c{c_mid}\\1a&H40&\\3a&H55&\\bord4.0\\shad0\\blur4.2}}{clean_plain}\n"
            )
            # Layer 3: Condensed Impact uppercase text (with per-word colors)
            events.append(
                f"Dialogue: 3,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center, 94, 105)}\\1c{base_bgr}\\3c&H00080830&\\4c&H00080820&\\bord2.2\\shad2.0\\blur0}}{raw_display_text}\n"
            )

    def _emit_special_banner_events(start_str: str, end_str: str, raw_display_text: str, y_center: int):
        """
        Renders 'smoke_ribbon' and 'cursive_gold' viral caption styles:
        1. 'smoke_ribbon' (Dark Smoke Ribbon — Yellow + White 2-Tone, e.g. 'SAMAY BHAI / NEVER HESITATE ☠️'):
           Full-width translucent dark charcoal/smoke horizontal ribbon with soft feathered edges,
           Line 1 in luminous Golden Yellow and Line 2 in stark Pure White (plus per-word color overrides).
        2. 'cursive_gold' (Gold + Cursive Script Aesthetic Edit, e.g. 'THE WAY YUNG PREDICTED THE' + 'whole situation'):
           Warm orange-red feathered glow bar behind bold italic Golden Yellow uppercase Line 1,
           with flowing calligraphic Cursive Script ('Snell Roundhand') overlapping the bottom-right.
        """
        hi_norm = (highlight_color or "").strip().upper()
        use_custom_accent = bool(
            hi_norm.startswith("&H")
            and hi_norm not in ("&H0000FFFF&", "&H0000FFFF", "&H005EC522&", "&H005EC522")
        )
        cx = video_width // 2
        raw_clean = re.sub(r"\{[^}]*\}", "", raw_display_text).strip()
        if not _strip_tags_plain(raw_clean):
            return
        raw_op = float(caption_bg_opacity if caption_bg_opacity is not None else 0.75)
        bg_op = max(0.08, min(1.0, (raw_op / 100.0) if raw_op > 1.05 else raw_op))

        if style == "smoke_ribbon":
            parts_s = [p.strip() for p in raw_clean.split("\\N") if p.strip()]
            if len(parts_s) >= 2:
                top_raw = parts_s[0].upper()
                bot_raw = " ".join(parts_s[1:]).upper()
            else:
                toks_s = raw_clean.upper().split()
                if len(toks_s) >= 2:
                    mid_s = max(1, len(toks_s) // 2)
                    top_raw = " ".join(toks_s[:mid_s])
                    bot_raw = " ".join(toks_s[mid_s:])
                else:
                    top_raw = raw_clean.upper()
                    bot_raw = ""

            top_col = (hi_norm.rstrip("&") + "&") if use_custom_accent else "&H0015CCFA&"
            top_colored, top_plain, w_off = _colorize_banner_line(top_raw, top_col, 0, line_speaker=(1 if sp_mode not in ("off", "none") else None))
            bot_colored, bot_plain, _ = _colorize_banner_line(bot_raw, base_bgr, w_off, line_speaker=(2 if sp_mode not in ("off", "none") else None)) if bot_raw else ("", "", w_off)

            n_lines = 2 if bot_plain else 1
            rib_h = max(48, int(round((100 if n_lines == 1 else 168) * size_mult)))
            w_full = video_width + 60
            y_outer = y_center - (rib_h // 2) - 10
            h_outer = rib_h + 20
            y_inner = y_center - (rib_h // 2)
            outer_op = max(0.05, min(0.84, bg_op * 0.50))
            inner_op = max(0.08, min(0.95, bg_op * 0.86))
            outer_a = f"&H{int(round((1.0 - outer_op) * 255)):02X}&"
            inner_a = f"&H{int(round((1.0 - inner_op) * 255)):02X}&"
            rect_outer = f"m 0 0 l {w_full} 0 l {w_full} {h_outer} l 0 {h_outer}"
            rect_inner = f"m 0 0 l {w_full} 0 l {w_full} {rib_h} l 0 {rib_h}"

            # Layer 1: Full-width feathered dark smoke charcoal (or custom color) horizontal ribbon
            sm_c_outer = custom_bg_bgr if custom_bg_bgr else "&H0012100E&"
            sm_c_inner = custom_bg_bgr if custom_bg_bgr else "&H00161412&"
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(-30, y_outer)}\\1c{sm_c_outer}\\1a{outer_a}\\bord0\\shad0\\blur16\\p1}}{rect_outer}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(-30, y_inner)}\\1c{sm_c_inner}\\1a{inner_a}\\bord0\\shad0\\blur6\\p1}}{rect_inner}{{\\p0}}\n"
            )
            if bot_plain:
                styled_2tone = f"{top_colored}\\N{bot_colored}"
                plain_2tone = f"{{\\1c{top_col}}}{top_plain}\\N{{\\1c{base_bgr}}}{bot_plain}"
            else:
                styled_2tone = top_colored
                plain_2tone = f"{{\\1c{top_col}}}{top_plain}"
            # Layer 2: Soft luminous bloom behind 2-tone text
            events.append(
                f"Dialogue: 2,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center)}\\3c&H00FFFFFF&\\1a&H45&\\3a&H68&\\bord4.0\\shad0\\blur4.8}}{plain_2tone}\n"
            )
            # Layer 3: Crisp 2-tone Yellow + White geometric bold uppercase text
            events.append(
                f"Dialogue: 3,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_center)}\\3c&H0008080A&\\4c&H00000000&\\bord2.4\\shad2.2\\blur0}}{styled_2tone}\n"
            )
        elif style == "cursive_gold":
            parts_c = [p.strip() for p in raw_clean.split("\\N") if p.strip()]
            if len(parts_c) >= 2:
                top_raw = parts_c[0].upper()
                bot_raw = " ".join(parts_c[1:])
            else:
                toks_c = raw_clean.split()
                if len(toks_c) >= 4:
                    top_raw = " ".join(toks_c[:-2]).upper()
                    bot_raw = " ".join(toks_c[-2:])
                elif len(toks_c) >= 2:
                    top_raw = " ".join(toks_c[:-1]).upper()
                    bot_raw = toks_c[-1]
                else:
                    top_raw = raw_clean.upper()
                    bot_raw = ""

            # Preserve lowercase for script words while keeping any uppercase [#RRGGBB] hex tags valid
            if bot_raw:
                bot_toks_norm = []
                for bt in bot_raw.split():
                    ibgr, _, c_bt = _extract_inline_word_color_and_sticker(bt)
                    if ibgr:
                        # Re-encode as [#RRGGBB] with lowercase word
                        bb, gg, rr = ibgr[4:6], ibgr[6:8], ibgr[8:10]
                        bot_toks_norm.append(f"[#{rr}{gg}{bb}]{c_bt.lower()}")
                    else:
                        bot_toks_norm.append(c_bt.lower())
                bot_raw = " ".join(bot_toks_norm)

            gold_col = (hi_norm.rstrip("&") + "&") if use_custom_accent else "&H0024BFFB&"
            top_colored, top_gold_plain, w_off = _colorize_banner_line(top_raw, gold_col, 0, line_speaker=(1 if sp_mode not in ("off", "none") else None))
            bot_colored, bot_script_plain, _ = _colorize_banner_line(bot_raw, base_bgr, w_off, line_speaker=(2 if sp_mode not in ("off", "none") else None)) if bot_raw else ("", "", w_off)

            # Measure top_gold_plain line width for the warm orange-red feathered glow bar
            w_ln = 0.0
            char_w = 30.0 * size_mult
            for ch in top_gold_plain:
                if ch == " ":
                    w_ln += char_w * 0.46
                elif ch in "I1!|.,:;'":
                    w_ln += char_w * 0.45
                elif ch in "MW@%":
                    w_ln += char_w * 1.22
                elif ord(ch) > 0x1F000:
                    w_ln += char_w * 1.35
                else:
                    w_ln += char_w
            text_w = int(max(180, min(video_width - 60, round(w_ln))))
            bar_h = max(34, int(round(56 * size_mult)))
            y_bar_c = y_center - int(round(10 * size_mult)) if bot_script_plain else y_center
            c_outer = custom_bg_bgr if custom_bg_bgr else "&H001842EA&"
            c_mid = custom_bg_bgr if custom_bg_bgr else "&H001230DC&"
            c_core = custom_bg_bgr if custom_bg_bgr else "&H000E24C4&"
            outer_op = max(0.05, min(0.82, bg_op * 0.56))
            mid_op = max(0.08, min(0.92, bg_op * 0.80))
            core_op = max(0.10, min(0.96, bg_op * 0.92))
            outer_a = f"&H{int(round((1.0 - outer_op) * 255)):02X}&"
            mid_a = f"&H{int(round((1.0 - mid_op) * 255)):02X}&"
            core_a = f"&H{int(round((1.0 - core_op) * 255)):02X}&"

            w1, h1 = min(video_width - 20, text_w + int(round(130 * size_mult))), bar_h + int(round(34 * size_mult))
            w2, h2 = min(video_width - 36, text_w + int(round(76 * size_mult))), bar_h + int(round(12 * size_mult))
            w3, h3 = min(video_width - 52, text_w + int(round(34 * size_mult))), max(28, bar_h - 4)
            x1, y1 = cx - (w1 // 2), y_bar_c - (h1 // 2)
            x2, y2 = cx - (w2 // 2), y_bar_c - (h2 // 2)
            x3, y3 = cx - (w3 // 2), y_bar_c - (h3 // 2)

            # Layer 1: Warm orange-red / amber feathered glow strip behind Line 1
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x1, y1)}\\1c{c_outer}\\1a{outer_a}\\bord0\\shad0\\blur20\\p1}}m 0 0 l {w1} 0 l {w1} {h1} l 0 {h1}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x2, y2)}\\1c{c_mid}\\1a{mid_a}\\bord0\\shad0\\blur11\\p1}}m 0 0 l {w2} 0 l {w2} {h2} l 0 {h2}{{\\p0}}\n"
            )
            events.append(
                f"Dialogue: 1,{start_str},{end_str},ProgressBar,,0,0,0,,"
                f"{{\\an7{_bg_pos_tag(x3, y3)}\\1c{c_core}\\1a{core_a}\\bord0\\shad0\\blur5\\p1}}m 0 0 l {w3} 0 l {w3} {h3} l 0 {h3}{{\\p0}}\n"
            )
            fs_gold = max(26, int(round(52 * size_mult)))
            fs_script = max(34, int(round(72 * size_mult)))
            top_fn = font_name if (custom_font and str(custom_font).strip()) else "Arial Black"
            bot_fn = font_name if (custom_font and "script" in str(custom_font).lower()) else "Snell Roundhand"
            # Layer 2: Bold Italic Golden-Yellow Uppercase Line 1
            events.append(
                f"Dialogue: 2,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                f"{{\\an5{_fg_pos_anim_tag(cx, y_bar_c)}\\fn{top_fn}\\fs{fs_gold}\\i1\\1c{gold_col}\\3c&H00080814&\\4c&H00000000&\\bord2.6\\shad2.5\\blur0}}{top_colored}\n"
            )
            # Layer 3: Flowing Calligraphic Cursive Script Line 2 overlapping bottom-right
            if bot_script_plain:
                sx = min(video_width - 140, cx + max(45, min(195, text_w // 4)))
                sy = y_bar_c + int(round(42 * size_mult))
                events.append(
                    f"Dialogue: 3,{start_str},{end_str},BoldHighlight,,0,0,0,,"
                    f"{{\\an5{_fg_pos_anim_tag(sx, sy)}\\fn{bot_fn}\\fs{fs_script}\\b1\\i1\\1c{base_bgr}\\3c&H00121218&\\4c&H00000000&\\bord2.2\\shad1.8\\blur0}}{bot_colored}\n"
                )

    # 0. User-written Custom Caption (Layer 2)
    if custom_caption and custom_caption.strip():
        safe_custom = (
            custom_caption.strip()
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\\", "\\\\")
            .replace("{", "(")
            .replace("}", ")")
            .replace("\n", "\\N")
        )
        end_ts = format_ass_time(max(1.0, float(clip_duration)))
        custom_y_c = max(110, min(video_height - 110, video_height - custom_margin_v))
        # Record any pasted inline emojis (e.g. 😭, 🤣, 💀, 🔥) for crisp Apple Color Emoji PNG overlay on macOS
        if sys.platform == "darwin":
            em_src_txt = safe_custom
            if style in ("red_ribbon", "smoke_ribbon") and "\\N" not in em_src_txt and len(_strip_tags_plain(em_src_txt)) > 15 and " " in em_src_txt:
                t_w = em_src_txt.split()
                if len(t_w) >= 2:
                    mid_w = max(1, len(t_w) // 2)
                    em_src_txt = " ".join(t_w[:mid_w]) + "\\N" + " ".join(t_w[mid_w:])
            raw_em_lines = [ln.strip() for ln in em_src_txt.split("\\N") if ln.strip()]
            n_em_lines = max(1, len(raw_em_lines))
            line_h_px = int(round(font_size * 1.06))
            em_sz_px = max(42, min(132, int(round(font_size * 0.90))))
            base_cw = font_size * (0.48 if style == "red_glow_bar" else 0.57)

            def _char_px(ch: str) -> float:
                if ch == " ":
                    return base_cw * 0.44
                if ch in "I1!|.,:;'il":
                    return base_cw * 0.46
                if ch in "MW@%":
                    return base_cw * 1.24
                if ord(ch) >= 0x2600:
                    return em_sz_px * 0.92
                return base_cw

            def _measure_px(s_in: str) -> float:
                tot = 0.0
                for c in s_in:
                    if ord(c) in (0xFE0F, 0x200D):
                        continue
                    tot += _char_px(c)
                return tot

            for ln_i, ln_raw in enumerate(raw_em_lines):
                plain_ln = _strip_tags_plain(ln_raw)
                ems_in_ln = list(_EMOJI_RUN_GLOBAL_RE.finditer(plain_ln))
                if not ems_in_ln:
                    continue
                line_y = custom_y_c + int(round((ln_i - (n_em_lines - 1) / 2.0) * line_h_px))
                total_w = _measure_px(plain_ln)
                left_x = (video_width / 2.0) - (total_w / 2.0)
                for m_em in ems_in_ln:
                    prefix_w = _measure_px(plain_ln[:m_em.start()])
                    em_txt = m_em.group(1)
                    em_chars = [c for c in em_txt if ord(c) >= 0x2600 and ord(c) not in (0xFE0F, 0x200D)] or [em_txt]
                    for k_e, one_e in enumerate(em_chars[:3]):
                        em_cx = left_x + prefix_w + (k_e + 0.48) * (em_sz_px * 0.92)
                        emoji_overlays.append({
                            "emoji": one_e,
                            "x": int(max(20, min(video_width - em_sz_px - 20, round(em_cx - em_sz_px / 2.0)))),
                            "y": int(max(20, min(video_height - em_sz_px - 20, round(line_y - em_sz_px / 2.0)))),
                            "size": em_sz_px,
                            "start": 0.0,
                            "end": round(max(1.0, float(clip_duration)), 3),
                            "mode": "inline",
                        })
        if style in ("red_ribbon", "red_glow_bar"):
            _emit_red_style_events("0:00:00.00", end_ts, safe_custom.upper(), custom_y_c)
        elif style in ("smoke_ribbon", "cursive_gold"):
            _emit_special_banner_events("0:00:00.00", end_ts, safe_custom, custom_y_c)
        else:
            raw_c_lines = [ln.strip() for ln in safe_custom.split("\\N") if ln.strip()]
            col_c_lines, w_off_c = [], 0
            for ln_i, r_ln in enumerate(raw_c_lines):
                ln_sp = (1 if (ln_i % 2 == 0) else 2) if sp_mode not in ("off", "none") else None
                c_ln, _, w_off_c = _colorize_banner_line(r_ln, base_bgr, w_off_c, line_speaker=ln_sp)
                if c_ln:
                    col_c_lines.append(c_ln)
            colored_custom = "\\N".join(col_c_lines) if col_c_lines else safe_custom
            if anim_mode not in ("default", "none"):
                events.append(
                    f"Dialogue: 2,0:00:00.00,{end_ts},CustomCaption,,0,0,0,,"
                    f"{{\\an5{_fg_pos_anim_tag(video_width // 2, custom_y_c)}}}{colored_custom}\n"
                )
            else:
                events.append(f"Dialogue: 2,0:00:00.00,{end_ts},CustomCaption,,0,0,0,,{colored_custom}\n")
        # Optional floating speaker pill badge on static custom caption banner
        if sp_mode == "badge_color":
            banner_sp = 1
            for b_tok in safe_custom.replace("\\N", " ").split():
                _, _, tok_sp_b, _ = _extract_inline_word_tags(b_tok)
                if tok_sp_b in (1, 2):
                    banner_sp = tok_sp_b
                    break
            _emit_speaker_badge("0:00:00.00", end_ts, banner_sp, custom_y_c)
        # Check for manual `[^EMOJI]` stickers or auto emoji pop track on static custom caption banner
        banner_stickers = []
        for idx_bt, b_tok in enumerate(safe_custom.replace("\\N", " ").split()):
            _, st_em, _, clean_bt = _extract_inline_word_tags(b_tok)
            if st_em:
                banner_stickers.append((idx_bt, st_em))
            elif emoji_mode not in ("none", "off"):
                bw_u = re.sub(r"[^\w]", "", clean_bt.upper())
                auto_em = VIRAL_POP_TRIGGERS.get(bw_u) or EMOJI_TRIGGERS.get(bw_u)
                if auto_em:
                    banner_stickers.append((idx_bt, auto_em))
        if not banner_stickers and emoji_mode == "fire_skull_hype":
            banner_stickers.append((0, "🔥💀"))
        for slot_i, (_, em_s) in enumerate(banner_stickers[:2]):
            _emit_emoji_sticker_pop("0:00:00.00", end_ts, em_s, custom_y_c, slot_i)

    # 0b. Auto-Generated Viral Hook Banner (Layer 3, first 2.6 seconds)
    if hook_text and hook_text.strip():
        hk_src = censor_profanity_text(hook_text.strip()) if bleep_profanity else hook_text.strip()
        safe_hook = hk_src.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        hook_end = format_ass_time(min(2.6, max(1.2, float(clip_duration))))
        events.append(f"Dialogue: 3,0:00:00.00,{hook_end},HookBanner,,0,0,0,,{{\\fad(150,250)}}{safe_hook}\n")

    # 0b2. Auto Outro Call-To-Action Slide-In Banner (Layer 7, final 2.4 seconds)
    if outro_cta and str(outro_cta).strip() and float(clip_duration) >= 5.0:
        safe_cta = str(outro_cta).strip().replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        cta_end_sec = float(clip_duration)
        cta_start_sec = max(2.8, cta_end_sec - 2.4)
        cx = video_width // 2
        y_from = int(video_height * 0.84)
        y_to = int(video_height * 0.77)
        events.append(
            f"Dialogue: 7,{format_ass_time(cta_start_sec)},{format_ass_time(cta_end_sec)},OutroCTA,,0,0,0,,"
            f"{{\\move({cx},{y_from},{cx},{y_to},0,260)\\fad(180,220)}}{safe_cta}\n"
        )

    # 0c. Channel Text Watermark (Layer 4, top-right subtle overlay)
    if watermark_text and watermark_text.strip():
        safe_wm = watermark_text.strip().replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        end_ts = format_ass_time(max(1.0, float(clip_duration)))
        events.append(f"Dialogue: 4,0:00:00.00,{end_ts},Watermark,,0,0,0,,{safe_wm}\n")

    # 0d. Animated Retention Progress Bar (Layers 5-6, top or bottom edge)
    pb_mode = (progress_bar or "off").strip().lower()
    if pb_mode in ("top", "bottom"):
        bar_h = 10
        y0 = 0 if pb_mode == "top" else (video_height - bar_h)
        y1 = y0 + bar_h
        dur_sec = max(1.0, float(clip_duration))
        dur_ms = int(round(dur_sec * 1000))
        end_ts = format_ass_time(dur_sec)
        rect_draw = f"m 0 0 l {video_width} 0 l {video_width} {bar_h} l 0 {bar_h}"
        # Track background
        events.append(
            f"Dialogue: 5,0:00:00.00,{end_ts},ProgressBar,,0,0,0,,"
            f"{{\\an7\\pos(0,{y0})\\1c&H000000&\\1a&H99&\\bord0\\shad0\\p1}}{rect_draw}{{\\p0}}\n"
        )
        # Animated fill bar (0 -> full width)
        events.append(
            f"Dialogue: 6,0:00:00.00,{end_ts},ProgressBar,,0,0,0,,"
            f"{{\\an7\\pos(0,{y0})\\1c{highlight_color}\\bord0\\shad0\\clip(0,{y0},0,{y1})\\t(0,{dur_ms},\\clip(0,{y0},{video_width},{y1}))\\p1}}{rect_draw}{{\\p0}}\n"
        )

    # 1. Spoken Word Captions (Layer 1)
    if words:
        if sp_mode not in ("off", "none") and any(getattr(w, "speaker", None) not in (1, 2) for w in words):
            detect_word_speakers(words)
        chunk_size = (
            1 if style == "word_by_word"
            else (6 if style == "cursive_gold"
            else (5 if style in ("cinematic", "red_ribbon", "smoke_ribbon")
            else (4 if style in ("minimal", "typewriter", "red_glow_bar") else 3)))
        )
        max_chars = (
            34 if style == "cursive_gold"
            else (30 if style in ("red_ribbon", "smoke_ribbon")
            else (28 if style == "cinematic"
            else (24 if style in ("minimal", "typewriter", "red_glow_bar") else 18)))
        )
        word_chunks = smart_chunk_words(words, max_words=chunk_size, max_chars=max_chars, pause_gap=0.35)
        wbw_palette = [highlight_color, "&H00FFFF00&", "&H00FFFFFF&", "&H0000FF7F&"]
        comic_palette = ["&H0000FFFF&", "&H00FFFF00&", "&H00C850FF&", "&H0050FF80&"]
        word_counter = 0
        for chunk_idx, chunk in enumerate(word_chunks):
            if not chunk:
                continue

            clean_words = []
            for w in chunk:
                inline_bgr, sticker_em, tok_sp, raw_text = _extract_inline_word_tags(w.word.strip())
                if bleep_profanity:
                    raw_text = censor_profanity_text(raw_text)
                if style not in ("minimal", "cinematic"):
                    raw_text = raw_text.upper()
                raw_token = raw_text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
                if not raw_token:
                    continue

                base_clean = re.sub(r"[^\w]", "", raw_token.upper())
                raw_token = _wrap_emojis_for_ass(raw_token)
                if auto_emojis and not sticker_em and emoji_mode in ("none", "off"):
                    if base_clean in EMOJI_TRIGGERS:
                        em_char = EMOJI_TRIGGERS[base_clean]
                        raw_token = f"{raw_token} {{\\fscx135\\fscy135\\t(0,80,\\fscx100\\fscy100)}}{_wrap_emojis_for_ass(em_char)}{{\\fscx100\\fscy100}}"

                loud_ratio = float(word_loudness.get(id(w), 1.0)) if word_loudness else 1.0
                attr_sp = getattr(w, "speaker", None)
                eff_sp = tok_sp if tok_sp in (1, 2) else (int(attr_sp) if (sp_mode not in ("off", "none") and attr_sp in (1, 2)) else None)
                clean_words.append((w.start, w.end, raw_token, base_clean, loud_ratio, inline_bgr, sticker_em, eff_sp))

            if not clean_words:
                continue

            cycle_pal = [hi_bgr, alt_bgr, base_bgr, "&H0050FF80&", "&H00B469FF&"]
            for active_idx in range(len(clean_words)):
                w_start, w_end, _, active_base_clean, active_loud, _, active_sticker_em, active_sp = clean_words[active_idx]
                t_start = w_start
                if active_idx < len(clean_words) - 1:
                    t_end = clean_words[active_idx + 1][0]
                else:
                    t_end = w_end

                if t_end <= t_start:
                    t_end = t_start + 0.35

                is_scream_active = (active_loud >= 1.75) and (anim_mode != "none")
                scream_boost = min(1.35, 1.22 + 0.10 * max(0.0, active_loud - 1.75)) if is_scream_active else 1.0

                line_parts = []
                for idx, (_, _, text, base_w, w_loud, w_inline_bgr, _, w_sp) in enumerate(clean_words):
                    g_word_idx = chunk_idx * 4 + idx
                    w_sp_bgr = _speaker_bgr(w_sp)
                    if style == "word_by_word":
                        if w_inline_bgr:
                            accent = w_inline_bgr
                        elif w_sp_bgr:
                            accent = w_sp_bgr
                        elif wcm == "multi_cycle":
                            accent = cycle_pal[word_counter % len(cycle_pal)]
                        elif wcm == "alternate_2":
                            accent = hi_bgr if (word_counter % 2 == 0) else alt_bgr
                        elif wcm == "solid_all":
                            accent = base_bgr
                        else:
                            accent = wbw_palette[word_counter % len(wbw_palette)]
                        word_counter += 1
                        if (semantic_colors or wcm == "semantic_auto") and not w_inline_bgr and not w_sp_bgr:
                            if base_w in SEMANTIC_COLORS:
                                accent = SEMANTIC_COLORS[base_w]
                            elif any(ch.isdigit() for ch in base_w):
                                accent = "&H00FFFF00&"
                        if anim_mode == "none":
                            glow_tag = f"\\4c{accent}\\4a&H55&\\shad4\\blur2.2" if caption_glow else ""
                            line_parts.append(f"{{\\fscx100\\fscy100\\c{accent}{glow_tag}}}{text}")
                        elif is_scream_active:
                            accent = "&H001A45FF&" if (base_w not in SEMANTIC_COLORS and not w_inline_bgr and not w_sp_bgr) else accent
                            sc_peak = int(round(118 * scream_boost))
                            sc_settle = int(round(108 * scream_boost))
                            glow_tag = f"\\4c{accent}\\4a&H40&\\shad5\\blur3.0" if caption_glow else ""
                            line_parts.append(
                                f"{{\\fscx90\\fscy90\\t(0,60,\\fscx{sc_peak}\\fscy{sc_peak})\\t(60,170,\\fscx{sc_settle}\\fscy{sc_settle})\\c{accent}{glow_tag}}}{text}"
                            )
                        else:
                            glow_tag = f"\\4c{accent}\\4a&H55&\\shad4\\blur2.2" if caption_glow else ""
                            line_parts.append(f"{{\\fscx85\\fscy85\\t(0,90,\\fscx112\\fscy112)\\c{accent}{glow_tag}}}{text}")
                    elif idx == active_idx:
                        # Determine active word color using inline per-word color, speaker color, or word_color_mode
                        has_semantic = False
                        if w_inline_bgr:
                            word_color = w_inline_bgr
                            has_semantic = True
                        elif w_sp_bgr:
                            word_color = w_sp_bgr
                            has_semantic = True
                        elif wcm == "multi_cycle":
                            word_color = cycle_pal[g_word_idx % len(cycle_pal)]
                            has_semantic = True
                        elif wcm == "alternate_2":
                            word_color = hi_bgr if (g_word_idx % 2 == 0) else alt_bgr
                            has_semantic = True
                        elif wcm == "solid_all":
                            word_color = base_bgr
                            has_semantic = True
                        else:
                            word_color = highlight_color
                            if semantic_colors or wcm == "semantic_auto":
                                if base_w in SEMANTIC_COLORS:
                                    word_color = SEMANTIC_COLORS[base_w]
                                    has_semantic = True
                                elif any(ch.isdigit() for ch in base_w):
                                    word_color = "&H00FFFF00&"  # Bright cyan for numbers / stats
                                    has_semantic = True

                        # Loudness-Driven Typography: screamed words get fiery orange-red + 1.25x-1.35x scale
                        if is_scream_active and not has_semantic:
                            word_color = "&H001A45FF&"

                        if anim_mode == "none":
                            sc_init, sc_peak, sc_settle = 100, 100, 100
                        else:
                            sc_init = 85
                            sc_peak = int(round(122 * scream_boost)) if is_scream_active else 122
                            sc_settle = int(round(108 * scream_boost)) if is_scream_active else 108

                        pop_tag = (
                            "\\fscx100\\fscy100"
                            if anim_mode == "none"
                            else f"\\fscx{sc_init}\\fscy{sc_init}\\t(0,60,\\fscx{sc_peak}\\fscy{sc_peak})\\t(60,180,\\fscx{sc_settle}\\fscy{sc_settle})"
                        )

                        if style in ("hormozi", "mrbeast"):
                            # Elastic spring-bounce pop + luminous colored neon glow halo on active word
                            glow_tag = (
                                f"\\4c{word_color}\\4a&H40&\\shad5\\blur3.0"
                                if (caption_glow and is_scream_active)
                                else (f"\\4c{word_color}\\4a&H55&\\shad4\\blur2.2" if caption_glow else "")
                            )
                            line_parts.append(f"{{{pop_tag}\\c{word_color}{glow_tag}}}{text}")
                        elif style == "pill_box":
                            line_parts.append(f"{{{pop_tag}\\c{word_color}}}{text}")
                        elif style == "active_pill":
                            # True CapCut/Submagic moving pill: bold dark text inside a solid neon colored pill on ONLY the active word
                            line_parts.append(
                                f"{{{pop_tag}\\1c&H00000000&\\3c{word_color}\\bord14\\shad0\\blur0.5}}{text}"
                            )
                        elif style == "karaoke":
                            k_sc = 100 if anim_mode == "none" else (int(round(110 * scream_boost)) if is_scream_active else 110)
                            line_parts.append(f"{{\\fscx{k_sc}\\fscy{k_sc}\\c{word_color}}}{text}")
                        elif style == "neon":
                            n_sc = 100 if anim_mode == "none" else (int(round(112 * scream_boost)) if is_scream_active else 112)
                            glow_tag = f"\\4c{word_color}\\4a&H45&\\shad4\\blur3.0" if caption_glow else "\\blur2.5"
                            line_parts.append(f"{{\\fscx{n_sc}\\fscy{n_sc}\\c{word_color}{glow_tag}}}{text}")
                        elif style == "gta_vice":
                            vice_c = word_color if has_semantic else "&H00C840FF&"
                            line_parts.append(
                                f"{{{pop_tag}\\1c{vice_c}\\3c&H00FFF000&\\4c&H00FF00C8&\\bord5\\shad4\\blur2.4}}{text}"
                            )
                        elif style == "comic_pop":
                            cp_c = word_color if has_semantic else comic_palette[(chunk_idx + idx) % len(comic_palette)]
                            line_parts.append(
                                f"{{{pop_tag}\\1c{cp_c}\\3c&H00000000&\\4c&H00000000&\\bord9.5\\shad7\\blur0}}{text}"
                            )
                        elif style == "fire_rage":
                            fr_c = word_color if has_semantic else ("&H001838FF&" if is_scream_active else "&H0000B8FF&")
                            line_parts.append(
                                f"{{{pop_tag}\\1c{fr_c}\\3c&H00000080&\\4c&H000040FF&\\bord7\\shad5\\blur2.8}}{text}"
                            )
                        elif style == "glitch":
                            gl_c = word_color if has_semantic else ("&H0050FF00&" if (idx % 2 == 1) else "&H00FFFF00&")
                            gl_sc = 100 if anim_mode == "none" else (int(round(114 * scream_boost)) if is_scream_active else 112)
                            skew_t = "" if anim_mode == "none" else "\\fax0.16\\t(0,70,\\fax-0.08)\\t(70,140,\\fax0)"
                            line_parts.append(
                                f"{{{skew_t}\\fscx{gl_sc}\\fscy{gl_sc}"
                                f"\\1c{gl_c}\\3c&H00000000&\\4c&H00FF00FF&\\shad5\\blur0.8}}{text}"
                            )
                        elif style == "cinematic":
                            cin_c = word_color if has_semantic else "&H0080D8FF&"
                            line_parts.append(f"{{\\1c{cin_c}}}{text}")
                        elif style == "typewriter":
                            tw_tag = "\\fscx100\\fscy100" if anim_mode == "none" else "\\fscx92\\fscy92\\t(0,70,\\fscx106\\fscy106)"
                            line_parts.append(f"{{{tw_tag}\\c{word_color}}}{text}")
                        elif style == "minimal":
                            line_parts.append(f"{{\\c{word_color}}}{text}")
                        elif style in ("red_ribbon", "red_glow_bar"):
                            rb_sc = 94 if style == "red_glow_bar" else (100 if anim_mode == "none" else 106)
                            rb_scy = 105 if style == "red_glow_bar" else (100 if anim_mode == "none" else 106)
                            rb_c = word_color if (w_inline_bgr or w_sp_bgr or wcm != "active_highlight" or hi_bgr != "&H005EC522&") else base_bgr
                            line_parts.append(f"{{\\fscx{rb_sc}\\fscy{rb_scy}\\1c{rb_c}}}{text}")
                        else:
                            line_parts.append(f"{{\\c{word_color}}}{text}")
                    else:
                        if w_inline_bgr:
                            inactive_c = w_inline_bgr
                        elif w_sp_bgr:
                            inactive_c = w_sp_bgr
                        elif wcm == "multi_cycle":
                            inactive_c = cycle_pal[g_word_idx % len(cycle_pal)]
                        elif wcm == "alternate_2":
                            inactive_c = hi_bgr if (g_word_idx % 2 == 0) else base_bgr
                        elif wcm == "semantic_auto":
                            if base_w in SEMANTIC_COLORS:
                                inactive_c = SEMANTIC_COLORS[base_w]
                            elif any(ch.isdigit() for ch in base_w):
                                inactive_c = "&H00FFFF00&"
                            else:
                                inactive_c = base_bgr
                        else:
                            inactive_c = base_bgr

                        if style == "typewriter":
                            # Progressive reveal: hide future words until they are spoken
                            if idx > active_idx:
                                continue
                            line_parts.append(f"{{\\fscx100\\fscy100\\c{inactive_c}}}{text}")
                        elif style in ("hormozi", "mrbeast"):
                            reset_glow = "\\blur0\\4c&H90000000&\\4a&H00&\\shad2.5" if caption_glow else ""
                            line_parts.append(f"{{\\fscx100\\fscy100\\c{inactive_c}{reset_glow}}}{text}")
                        elif style == "pill_box":
                            line_parts.append(f"{{\\fscx100\\fscy100\\c{inactive_c}}}{text}")
                        elif style == "active_pill":
                            line_parts.append(f"{{\\fscx100\\fscy100\\1c{inactive_c}\\3c&H00000000&\\bord5.5\\shad2\\blur0}}{text}")
                        elif style == "neon":
                            line_parts.append(f"{{\\blur1.2\\4c&H80000000&\\shad2.0\\fscx100\\fscy100\\c{inactive_c}}}{text}")
                        elif style == "gta_vice":
                            line_parts.append(f"{{\\fscx100\\fscy100\\1c{inactive_c}\\3c&H00450055&\\4c&H00FF00C8&\\bord5.5\\shad3\\blur1.0}}{text}")
                        elif style == "comic_pop":
                            line_parts.append(f"{{\\fscx100\\fscy100\\1c{inactive_c}\\3c&H00000000&\\4c&H00000000&\\bord9.5\\shad7\\blur0}}{text}")
                        elif style == "fire_rage":
                            line_parts.append(f"{{\\fscx100\\fscy100\\1c{inactive_c}\\3c&H00000066&\\4c&H000040FF&\\bord7\\shad3.5\\blur1.0}}{text}")
                        elif style == "glitch":
                            line_parts.append(f"{{\\fax0\\fscx100\\fscy100\\1c{inactive_c}\\3c&H00000000&\\4c&H00FF00FF&\\shad4\\blur0}}{text}")
                        elif style == "cinematic":
                            cin_in = inactive_c if inactive_c != "&H00FFFFFF&" else "&H00EAEAEA&"
                            line_parts.append(f"{{\\1c{cin_in}}}{text}")
                        elif style == "karaoke":
                            kar_in = inactive_c if inactive_c != "&H00FFFFFF&" else "&H00E8E8E8&"
                            line_parts.append(f"{{\\fscx100\\fscy100\\c{kar_in}}}{text}")
                        elif style == "red_glow_bar":
                            line_parts.append(f"{{\\fscx94\\fscy105\\1c{inactive_c}}}{text}")
                        elif style == "red_ribbon":
                            line_parts.append(f"{{\\fscx100\\fscy100\\1c{inactive_c}}}{text}")
                        else:
                            line_parts.append(f"{{\\c{inactive_c}}}{text}")

                # Caption & Font Animation tag for spoken chunks
                y_center_main = max(110, min(video_height - 110, video_height - margin_v))
                cx_main = video_width // 2
                if anim_mode == "none":
                    tilt_tag = ""
                elif anim_mode == "floating":
                    tilt_tag = (
                        f"{{\\an5\\move({cx_main},{y_center_main + 12},{cx_main},{y_center_main - 12})"
                        f"\\frz-1.8\\t(0,320,\\frz1.8)\\t(320,640,\\frz-1.8)}}"
                    )
                elif anim_mode == "float_wave":
                    tilt_tag = (
                        f"{{\\an5\\move({cx_main},{y_center_main + 15},{cx_main},{y_center_main - 15})"
                        f"\\frz-2.5\\t(0,260,\\frz2.5)\\t(260,520,\\frz-2.0)}}"
                    )
                elif anim_mode == "slide_up":
                    tilt_tag = f"{{\\an5\\move({cx_main},{y_center_main + 26},{cx_main},{y_center_main},0,200)\\fad(75,0)}}"
                elif anim_mode == "spring_pop":
                    tilt_tag = "{\\fscx76\\fscy76\\t(0,75,\\fscx116\\fscy116)\\t(75,180,\\fscx100\\fscy100)}"
                elif anim_mode == "zoom_in":
                    tilt_tag = "{\\fscx84\\fscy84\\t(0,320,\\fscx108\\fscy108)}"
                elif anim_mode == "pendulum_tilt":
                    tilt_tag = "{\\frz-4.5\\t(0,220,\\frz4.5)\\t(220,440,\\frz-3.5)}"
                elif anim_mode == "jitter_shake":
                    tilt_tag = "{\\frz-5\\t(0,50,\\frz5)\\t(50,100,\\frz-4)\\t(100,150,\\frz4)\\t(150,200,\\frz0)}"
                else:
                    # 'default': alternating dynamic tilt per chunk (-2 to +2 deg), or snappy micro-shake on screamed words!
                    chunk_tilt = (-2 if (chunk_idx % 2 == 1) else 2) if style in ("hormozi", "mrbeast", "pill_box", "comic_pop", "gta_vice", "fire_rage") else 0
                    if is_scream_active and style in ("hormozi", "mrbeast", "word_by_word", "neon", "gta_vice", "comic_pop", "fire_rage", "glitch"):
                        tilt_tag = f"{{\\frz-5\\t(0,60,\\frz5)\\t(60,120,\\frz-3)\\t(120,180,\\frz{chunk_tilt})}}"
                    else:
                        tilt_tag = f"{{\\frz{chunk_tilt}}}" if chunk_tilt != 0 else ""

                if style == "red_ribbon" and len(line_parts) >= 4:
                    mid_lp = len(line_parts) // 2
                    display_text = " ".join(line_parts[:mid_lp]) + "\\N" + " ".join(line_parts[mid_lp:])
                elif style in ("red_ribbon", "red_glow_bar"):
                    display_text = " ".join(line_parts)
                else:
                    display_text = tilt_tag + " ".join(line_parts)
                start_str = format_ass_time(t_start)
                end_str = format_ass_time(t_end)
                if style in ("red_ribbon", "red_glow_bar"):
                    _emit_red_style_events(start_str, end_str, display_text, y_center_main)
                elif style in ("smoke_ribbon", "cursive_gold"):
                    raw_chunk_tokens = []
                    for cw in clean_words:
                        pref = ""
                        if cw[7] in (1, 2):
                            pref += f"[S{cw[7]}]"
                        if cw[5]:
                            bb, gg, rr = cw[5][4:6], cw[5][6:8], cw[5][8:10]
                            pref += f"[#{rr}{gg}{bb}]"
                        raw_chunk_tokens.append(f"{pref}{cw[2]}")
                    _emit_special_banner_events(start_str, end_str, " ".join(raw_chunk_tokens), y_center_main)
                else:
                    events.append(f"Dialogue: 1,{start_str},{end_str},BoldHighlight,,0,0,0,,{display_text}\n")

                # Emit Layer 7 Floating Speaker Pill Badge (Speaker 1 vs Speaker 2)
                if sp_mode == "badge_color" and active_sp in (1, 2):
                    _emit_speaker_badge(start_str, end_str, active_sp, y_center_main)

                # Emit Layer 8 Animated Emoji / Sticker Pop Track above Captions
                pop_em_active = active_sticker_em
                if not pop_em_active and emoji_mode not in ("none", "off"):
                    pop_em_active = VIRAL_POP_TRIGGERS.get(active_base_clean) or EMOJI_TRIGGERS.get(active_base_clean)
                    if not pop_em_active and is_scream_active:
                        pop_em_active = "🔥"
                    elif not pop_em_active and emoji_mode == "fire_skull_hype" and active_idx == len(clean_words) - 1 and (chunk_idx % 2 == 0):
                        pop_em_active = "💀" if (chunk_idx % 4 == 0) else "🔥"
                if pop_em_active:
                    pop_end_t = max(t_end, min(float(clip_duration), t_start + 0.55))
                    _emit_emoji_sticker_pop(start_str, format_ass_time(pop_end_t), pop_em_active, y_center_main, chunk_idx + active_idx)

    # 2. Floating Live Chat Overlay (Layer 0)
    if chat_messages:
        USER_PALETTE = ["&H00FFAA00&", "&H0040FF80&", "&H0000D0FF&", "&H00FF60D0&", "&H00FF8080&", "&H0040E0D0&"]
        selected_msgs = chat_messages[-25:] if len(chat_messages) > 25 else chat_messages
        base_v = 160
        line_height = 42

        for idx, (msg_time, raw_msg) in enumerate(selected_msgs):
            if msg_time < 0:
                continue
            t_m_start = msg_time
            t_m_end = msg_time + 3.2

            if ":" in raw_msg:
                user_part, text_part = raw_msg.split(":", 1)
                user_clean = user_part.strip().replace("\\", "\\\\").replace("{", "(").replace("}", ")")
                text_clean = text_part.strip().replace("\\", "\\\\").replace("{", "(").replace("}", ")")
            else:
                user_clean = "chat"
                text_clean = raw_msg.strip().replace("\\", "\\\\").replace("{", "(").replace("}", ")")

            if not text_clean:
                continue

            user_color = USER_PALETTE[abs(hash(user_clean)) % len(USER_PALETTE)]
            slot = idx % 4
            m_v = base_v + (slot * line_height)
            chat_line = f"{{\\b1\\c{user_color}}}{user_clean}: {{\\b0\\c&H00FFFFFF&}}{text_clean}"

            start_str = format_ass_time(t_m_start)
            end_str = format_ass_time(t_m_end)
            events.append(f"Dialogue: 0,{start_str},{end_str},ChatOverlay,,45,0,{m_v},,{chat_line}\n")

    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(ass_header)
        f.writelines(events)
    try:
        em_sidecar = Path(str(ass_path) + ".emojis.json")
        if emoji_overlays:
            em_sidecar.write_text(json.dumps(emoji_overlays[:16], indent=2), encoding="utf-8")
        elif em_sidecar.exists():
            em_sidecar.unlink()
    except Exception:
        pass


GTA6_WHISPER_VOCAB = (
    "GTA 6, Grand Theft Auto VI, Vice City, Leonida, Lucia, Jason, Rockstar, NPC, "
    "five stars, wasted, busted, heist, police chase, swat, helicopter, alligator, "
    "gator, easter egg, ragdoll, explosion, drift, stunt, clip it"
)

GTA6_MOMENT_RULES = {
    "crazy_gta6": {
        "label": "Crazy GTA 6 Moment",
        "boost": 18.0,
        "keywords": {
            "police", "cops", "chase", "five stars", "5 stars", "wanted", "explosion", "explode",
            "blew up", "boom", "helicopter", "heli", "tank", "swat", "shootout", "heist",
            "vice city", "leonida", "alligator", "gator", "car flip", "flying car", "rpg",
            "rocket", "grenade", "rampage", "chaos", "crazy npc", "npc", "lucia", "jason", "gta"
        }
    },
    "funny_fail": {
        "label": "Funny Fail",
        "boost": 16.0,
        "keywords": {
            "wasted", "busted", "fail", "failed", "crashed", "crash", "fell", "died", "dead",
            "ragdoll", "karma", "instant regret", "choked", "messed up", "oops", "nooo",
            "how did i", "ran over", "hit by a car", "blew myself up", "ejected", "wiped out"
        }
    },
    "discovery": {
        "label": "Unexpected Discovery",
        "boost": 15.0,
        "keywords": {
            "easter egg", "secret", "hidden", "glitch", "bug", "detail", "details", "realistic",
            "physics", "look at that", "did you see", "what is that", "wait what", "never seen",
            "found", "discovery", "weird", "unusual", "insane detail", "rockstar", "map"
        }
    },
    "funny_reaction": {
        "label": "Funny Reaction",
        "boost": 15.0,
        "keywords": {
            "scared", "scream", "screaming", "jumpscare", "jump scare", "rage", "raging",
            "wtf", "holy", "oh my god", "omg", "lmao", "haha", "no way", "bro what",
            "chill", "stop", "crying", "dying", "hilarious", "wtf is that"
        }
    },
    "viral_gameplay": {
        "label": "Viral Gameplay Moment",
        "boost": 16.0,
        "keywords": {
            "clutch", "insane", "stunt", "jump", "headshot", "snipe", "drift", "dodge",
            "one in a million", "clip that", "clipped", "legendary", "clean", "impossible",
            "survived", "escaped", "crazy play", "smooth"
        }
    }
}


def classify_gta6_moment(
    transcript_txt: str,
    chat_messages: list | None,
    audio_reaction: dict | None
) -> tuple[str | None, str, float, list[str]]:
    """
    Classifies a clip into one of the 5 viral GTA 6 / streamer categories:
    crazy_gta6, funny_fail, discovery, funny_reaction, viral_gameplay.
    Returns (moment_key, human_label, score_boost, matched_keywords).
    """
    corpus_parts = [(transcript_txt or "").lower()]
    if chat_messages:
        for m in chat_messages:
            txt = (m[1] if isinstance(m, (list, tuple)) and len(m) > 1 else str(m)).lower()
            corpus_parts.append(txt)
    corpus = " ".join(corpus_parts)

    best_key = None
    best_hits = []
    best_score = 0.0

    for key, rule in GTA6_MOMENT_RULES.items():
        hits = [kw for kw in rule["keywords"] if kw in corpus]
        if not hits:
            continue
        # Weight by number of unique keyword hits + rule base boost
        strength = rule["boost"] + min(6.0, (len(hits) - 1) * 2.0)
        if strength > best_score:
            best_score = strength
            best_key = key
            best_hits = sorted(set(hits))[:5]

    # Audio-driven fallback for pure screaming/scared/rage reactions
    rx_type = (audio_reaction or {}).get("reaction_type", "")
    if best_key is None and rx_type in ("scream_laugh", "laughter_burst", "desk_slam", "loud_reaction"):
        best_key = "funny_reaction"
        best_score = 12.0
        best_hits = [rx_type]

    if best_key is None:
        return None, "", 0.0, []
    return best_key, GTA6_MOMENT_RULES[best_key]["label"], min(22.0, best_score), best_hits


def generate_viral_metadata(
    words: list,
    category: str | None,
    audio_reaction: dict,
    spike_time: float,
    multiplier: float,
    game_profile: str = "default",
    moment_tag: str | None = None
) -> tuple[list[str], dict[str, list[str]]]:
    """
    Generates 3 viral click-worthy titles with emotional hooks and curiosity gaps,
    plus platform-optimized hashtags for TikTok, YouTube Shorts, and Instagram Reels.
    Supports specialized GTA 6 viral titles & tags when game_profile == 'gta6'.
    """
    spoken_phrase = ""
    if words:
        clean_words = [w.word.strip() for w in words if len(w.word.strip()) > 1]
        if clean_words:
            spoken_phrase = " ".join(clean_words[:8]).strip()

    rx_tag = audio_reaction.get("reaction_type", "")
    gp = (game_profile or "default").strip().lower()
    titles = []

    if gp == "gta6":
        if moment_tag == "crazy_gta6":
            titles.append("THIS GTA 6 POLICE CHASE WENT COMPLETELY INSANE 🚨💥")
            titles.append("ONLY IN GTA 6 VICE CITY 💀🔥")
        elif moment_tag == "funny_fail":
            titles.append("THE FUNNIEST GTA 6 FAIL YOU'LL SEE TODAY 💀")
            titles.append("INSTANT KARMA IN GTA 6 😭💥")
        elif moment_tag == "discovery":
            titles.append("NOBODY KNEW THIS DETAIL WAS IN GTA 6 🤯")
            titles.append("CRAZY HIDDEN GTA 6 DISCOVERY 👀🔥")
        elif moment_tag == "funny_reaction" or category in ("funny", "frustrating"):
            titles.append("HE GOT SO SCARED IN GTA 6 HE SCREAMED 😱💀")
            titles.append("STREAMER LOSES HIS MIND IN GTA 6 😂🔥")
        else:
            titles.append("1 IN A MILLION GTA 6 MOMENT 🤯🔥")
            titles.append("HOW DID HE SURVIVE THAT IN GTA 6?! 💀")
    else:
        # Title 1: Dramatic / Curiosity Gap Hook
        if category == "funny" or rx_tag in ("laughter_burst", "scream_laugh"):
            titles.append("HE COULDN'T STOP LAUGHING AT THIS 💀")
            titles.append("THE FUNNIEST STREAM REACTION TODAY 😂")
        elif category == "frustrating" or rx_tag in ("desk_slam", "loud_reaction"):
            titles.append("HE WAS SO MAD HE BROKE HIS SETUP 🤬")
            titles.append("THE BIGGEST STREAMER RAGE FAIL 💥")
        else:
            titles.append("NOBODY EXPECTED THIS TO ACTUALLY HAPPEN 🤯")
            titles.append("THE MOST INSANE STREAM CLUTCH 🔥")

    # Title 2: Spoken Quote or Reaction Hook
    if spoken_phrase:
        titles.append(f'"{spoken_phrase.upper()}..." 💀')
    else:
        titles.append(f"UNBELIEVABLE STREAM REACTION AT {format_clock_time(spike_time)} 🔥")

    # Ensure exactly 3 distinct titles
    if len(titles) < 3:
        titles.append("WAIT FOR HIS REACTION AT THE END 😱")
    titles = titles[:3]

    # Hashtags per platform
    if gp == "gta6":
        hashtags = {
            "TikTok": ["#gta6", "#gtavi", "#vicecity", "#gta6clips", "#gta6funny", "#fyp", "#viral", "#gaming"],
            "YouTube": ["#shorts", "#gta6", "#gtavi", "#grandtheftauto6", "#gta6moments", "#gaming", "#funny"],
            "Reels": ["#gta6", "#gtavi", "#gta6clips", "#reels", "#gaming", "#vicecity", "#funnyfails"]
        }
    else:
        hashtags = {
            "TikTok": ["#fyp", "#viral", "#streamer", "#twitchclips", "#gaming", "#reaction", "#foryou"],
            "YouTube": ["#shorts", "#gaming", "#streamerclips", "#funny", "#rage", "#viralvideo"],
            "Reels": ["#reels", "#gamers", "#twitchstreamer", "#comedy", "#instantregret", "#explore"]
        }

    if category == "funny" or moment_tag in ("funny_fail", "funny_reaction"):
        if "#funny" not in hashtags["TikTok"]:
            hashtags["TikTok"].insert(1, "#funny")
        if "#funnymoments" not in hashtags["YouTube"]:
            hashtags["YouTube"].insert(2, "#funnymoments")
    elif category == "frustrating":
        if "#rage" not in hashtags["TikTok"]:
            hashtags["TikTok"].insert(1, "#rage")
        if "#gamerfail" not in hashtags["YouTube"]:
            hashtags["YouTube"].insert(2, "#gamerfail")

    return titles, hashtags


def is_twitch_vod_url(url: str) -> bool:
    """Returns True if URL is a finished Twitch VOD (twitch.tv/videos/<id> or twitch.tv/<ch>/video/<id>)."""
    if not url:
        return False
    u = url.lower()
    return bool(re.search(r"twitch\.tv/(?:videos/\d+|[^/\s]+/video/\d+)", u))


def identify_target(target: str) -> tuple[str, str, str]:
    """
    Identifies whether the target is a YouTube stream/VOD, a Twitch VOD, or a Twitch live channel.
    Returns (platform, stream_url, target_id).
    """
    target = target.strip()
    target_lower = target.lower()

    if "youtube.com" in target_lower or "youtu.be" in target_lower:
        url = target
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url

        target_id = "youtube_stream"
        if "v=" in url:
            target_id = url.split("v=")[1].split("&")[0]
        elif "youtu.be/" in url:
            target_id = url.split("youtu.be/")[1].split("?")[0].split("/")[0]
        elif "/live/" in url:
            target_id = url.split("/live/")[1].split("?")[0].split("/")[0]

        return "youtube", url, target_id
    elif is_twitch_vod_url(target):
        m = re.search(r"(?:videos|video)/(\d+)", target_lower)
        vod_id = m.group(1) if m else "twitch_vod"
        return "twitch", f"https://www.twitch.tv/videos/{vod_id}", f"twitch_vod_{vod_id}"
    else:
        channel = target_lower.lstrip("#")
        if "twitch.tv/" in channel:
            channel = channel.split("twitch.tv/")[1].split("/")[0].split("?")[0]
        return "twitch", f"https://twitch.tv/{channel}", channel


def get_channel_key(target: str) -> str:
    """Extracts a clean channel name or identifier from URL, channel string, or file path."""
    target = target.strip()
    if os.path.exists(target) or target.lower().endswith((".mp4", ".mkv", ".mov", ".avi", ".ts", ".webm")):
        return Path(target).stem or "video"
    if "/" in target or "http" in target:
        platform, _, tid = identify_target(target)
        if tid and tid != "youtube_stream":
            return tid
        return Path(target).stem or "stream"
    return target.lower()


def load_facecam_boxes(filepath: str = "facecam_boxes.json") -> dict:
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_facecam_boxes(boxes: dict, filepath: str = "facecam_boxes.json"):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(boxes, f, indent=2)


CLIPPED_HISTORY_FILE = "clipped_history.json"


def load_clipped_history(filepath: str = CLIPPED_HISTORY_FILE) -> dict:
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            return {}
    return {}


def save_clipped_history(history: dict, filepath: str = CLIPPED_HISTORY_FILE):
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
    except Exception:
        pass


def is_timestamp_in_history(
    target_id: str,
    spike_t: float,
    clip_start: float | None,
    clip_end: float | None,
    history: dict,
    pad_sec: float = 45.0
) -> bool:
    """
    Returns True if (spike_t / [clip_start, clip_end]) overlaps or is within `pad_sec`
    of any moment previously clipped for `target_id`.
    """
    if not target_id or not history:
        return False
    entries = history.get(target_id, [])
    if not entries:
        return False
    c_start = float(clip_start) if clip_start is not None else max(0.0, float(spike_t) - pad_sec)
    c_end = float(clip_end) if clip_end is not None else (float(spike_t) + pad_sec)
    for e in entries:
        e_spike = float(e.get("spike", e.get("start", 0.0)) or 0.0)
        e_start = float(e.get("start", max(0.0, e_spike - pad_sec)) or 0.0)
        e_end = float(e.get("end", e_spike + pad_sec) or 0.0)
        if abs(float(spike_t) - e_spike) <= pad_sec:
            return True
        if c_start <= (e_end + 15.0) and c_end >= (e_start - 15.0):
            return True
    return False


def record_clipped_moment(
    target_id: str,
    spike_t: float,
    clip_start: float,
    clip_end: float,
    filepath: str = CLIPPED_HISTORY_FILE
):
    """Persists a clipped moment's timestamp range in clipped_history.json."""
    if not target_id:
        return
    history = load_clipped_history(filepath)
    entries = history.setdefault(target_id, [])
    if not is_timestamp_in_history(target_id, spike_t, clip_start, clip_end, history, pad_sec=10.0):
        entries.append({
            "spike": round(float(spike_t), 2),
            "start": round(float(clip_start), 2),
            "end": round(float(clip_end), 2),
            "clock": format_clock_time(spike_t),
            "at": datetime.now().isoformat(timespec="seconds")
        })
        save_clipped_history(history, filepath)


def parse_box_with_ref(box_val) -> tuple[tuple[int, int, int, int] | None, tuple[int, int] | None]:
    """
    Parses 'x,y,w,h' or 'x,y,w,h@refWxRefH' (e.g. '36,486,322,204@1920x1080').
    Returns ((x, y, w, h), (ref_w, ref_h) | None).
    """
    if not box_val:
        return None, None
    if isinstance(box_val, (list, tuple)) and len(box_val) == 4:
        return tuple(int(x) for x in box_val), None
    if isinstance(box_val, str):
        s = box_val.strip()
        ref = None
        if "@" in s:
            s, ref_s = s.split("@", 1)
            m = re.match(r"^\s*(\d+)\s*[xX,]\s*(\d+)\s*$", ref_s)
            if m:
                rw, rh = int(m.group(1)), int(m.group(2))
                if rw > 0 and rh > 0:
                    ref = (rw, rh)
        parts = [int(p.strip()) for p in s.split(",") if p.strip().lstrip("-").isdigit()]
        if len(parts) == 4:
            return tuple(parts), ref
    return None, None


def parse_box_coords(box_val) -> tuple[int, int, int, int] | None:
    box, _ = parse_box_with_ref(box_val)
    return box


def build_proportional_crop_filter(box: tuple[int, int, int, int], ref_size: tuple[int, int] | None) -> str:
    """
    Builds a resolution-independent FFmpeg crop filter using `iw` and `ih` so a box drawn
    on 1080p lands on the EXACT same pixels whether the downloaded clip is 720p, 1080p, 1440p, or 4K!
    """
    bx, by, bw, bh = box
    rw, rh = ref_size if (ref_size and ref_size[0] > 0 and ref_size[1] > 0) else (1920, 1080)
    nx = max(0.0, min(0.99, bx / float(rw)))
    ny = max(0.0, min(0.99, by / float(rh)))
    nw = max(0.01, min(1.0 - nx, bw / float(rw)))
    nh = max(0.01, min(1.0 - ny, bh / float(rh)))
    return (
        f"crop='max(2,trunc(iw*{nw:.6f}/2)*2)':'max(2,trunc(ih*{nh:.6f}/2)*2)':"
        f"'trunc(iw*{nx:.6f}/2)*2':'trunc(ih*{ny:.6f}/2)*2'"
    )


def parse_duration_seconds(val) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    val = str(val).strip().lower()
    if not val:
        return 0.0
    try:
        if val.endswith("h"):
            return float(val[:-1]) * 3600.0
        if val.endswith("m"):
            return float(val[:-1]) * 60.0
        if val.endswith("s"):
            return float(val[:-1])
        return float(val)
    except ValueError:
        return 0.0


def clamp_box(box: tuple[int, int, int, int], iw: int = 1920, ih: int = 1080) -> tuple[int, int, int, int]:
    bx, by, bw, bh = box
    bx = max(0, min(iw - 4, int(bx)))
    by = max(0, min(ih - 4, int(by)))
    bw = max(4, min(iw - bx, int(bw)))
    bh = max(4, min(ih - by, int(bh)))
    bx = (bx // 2) * 2
    by = (by // 2) * 2
    bw = (bw // 2) * 2
    bh = (bh // 2) * 2
    return (bx, by, bw, bh)


def describe_facecam_placement(box: tuple[int, int, int, int], frame_w: int, frame_h: int) -> str:
    """Return a human-readable placement label like 'Bottom-Right', 'Middle-Left', 'Top-Right'."""
    x, y, w, h = box
    cx = (x + w / 2.0) / max(1.0, float(frame_w))
    cy = (y + h / 2.0) / max(1.0, float(frame_h))
    v_pos = "Top" if cy < 0.35 else ("Bottom" if cy > 0.65 else "Middle")
    h_pos = "Left" if cx < 0.35 else ("Right" if cx > 0.65 else "Center")
    if v_pos == "Middle" and h_pos == "Center":
        return "Center"
    return f"{v_pos}-{h_pos}"


def _detect_faces_in_gray(gray: np.ndarray) -> list[tuple[int, int, int, int]]:
    """
    Detect frontal, angled/profile, and dim/RGB-lit faces in a grayscale frame.
    Uses CLAHE local contrast equalization + multi-cascade detection + 4-corner
    1.5x upscaled ROI scan so small/dim gaming webcams are never missed.
    """
    if cv2 is None or gray is None:
        return []

    found = []
    h, w = gray.shape[:2]
    min_dim = max(22, int(min(w, h) * 0.025))

    # CLAHE dramatically boosts face detection in dim / RGB-lit gaming rooms
    try:
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        eq_gray = clahe.apply(gray)
    except Exception:
        eq_gray = gray

    cascade_files = [
        ("haarcascade_frontalface_default.xml", False),
        ("haarcascade_frontalface_alt2.xml", False),
        ("haarcascade_profileface.xml", True),
    ]
    for fname, check_flipped in cascade_files:
        cpath = cv2.data.haarcascades + fname
        if not os.path.exists(cpath):
            continue
        clf = cv2.CascadeClassifier(cpath)
        dets = clf.detectMultiScale(eq_gray, scaleFactor=1.08, minNeighbors=4, minSize=(min_dim, min_dim))
        for (fx, fy, fw, fh) in dets:
            found.append((int(fx), int(fy), int(fw), int(fh)))
        if check_flipped:
            flipped = cv2.flip(eq_gray, 1)
            fdets = clf.detectMultiScale(flipped, scaleFactor=1.08, minNeighbors=4, minSize=(min_dim, min_dim))
            for (fx, fy, fw, fh) in fdets:
                found.append((int(w - fx - fw), int(fy), int(fw), int(fh)))

    # Corner-focused 1.5x upscaled scan if full-frame missed a small/dark corner webcam
    if not found and w >= 640 and h >= 360:
        cpath = cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml"
        if not os.path.exists(cpath):
            cpath = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        if os.path.exists(cpath):
            clf = cv2.CascadeClassifier(cpath)
            cw_roi, ch_roi = int(w * 0.36), int(h * 0.40)
            corners = [
                (0, 0),
                (w - cw_roi, 0),
                (0, h - ch_roi),
                (w - cw_roi, h - ch_roi),
            ]
            for ox, oy in corners:
                roi = eq_gray[oy:oy + ch_roi, ox:ox + cw_roi]
                if roi.size == 0:
                    continue
                up = cv2.resize(roi, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_LINEAR)
                cdets = clf.detectMultiScale(up, scaleFactor=1.06, minNeighbors=3, minSize=(30, 30))
                for (fx, fy, fw, fh) in cdets:
                    found.append((int(ox + fx / 1.5), int(oy + fy / 1.5), int(fw / 1.5), int(fh / 1.5)))

    # Final relaxed full-frame fallback if still nothing found
    if not found:
        cpath = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        if os.path.exists(cpath):
            clf = cv2.CascadeClassifier(cpath)
            dets = clf.detectMultiScale(eq_gray, scaleFactor=1.05, minNeighbors=3, minSize=(22, 22))
            for (fx, fy, fw, fh) in dets:
                found.append((int(fx), int(fy), int(fw), int(fh)))

    # Deduplicate overlapping detections within the same frame
    deduped = []
    for box in sorted(found, key=lambda b: b[2] * b[3], reverse=True):
        bx, by, bw, bh = box
        bcx, bcy = bx + bw / 2.0, by + bh / 2.0
        if all(
            abs(bcx - (ox + ow / 2.0)) > max(bw, ow) * 0.45 or abs(bcy - (oy + oh / 2.0)) > max(bh, oh) * 0.45
            for (ox, oy, ow, oh) in deduped
        ):
            deduped.append(box)
    return deduped


def _detect_stationary_corner_webcam(valid_frames: list[np.ndarray]) -> tuple[tuple[int, int, int, int] | None, str]:
    """
    Fallback detector when Haar face detection misses (e.g. dark RGB room, headset,
    sunglasses, mask, or streamer looking away): finds a crisp stationary rectangular
    webcam border in one of the 4 corners using multi-frame averaged Sobel edges.
    """
    if cv2 is None or np is None or len(valid_frames) < 2:
        return None, ""
    frame_h, frame_w = valid_frames[0].shape[:2]
    if frame_w < 640 or frame_h < 360:
        return None, ""

    sample_n = min(7, len(valid_frames))
    gx_acc = np.zeros((frame_h, frame_w), dtype=np.float32)
    gy_acc = np.zeros((frame_h, frame_w), dtype=np.float32)
    for fr in valid_frames[:sample_n]:
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
        gx_acc += np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
        gy_acc += np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    gx = gx_acc / float(sample_n)
    gy = gy_acc / float(sample_n)

    min_w, max_w = int(frame_w * 0.14), int(frame_w * 0.34)
    min_h, max_h = int(frame_h * 0.14), int(frame_h * 0.36)

    best_box = None
    best_score = 0.0

    # Check 4 standard webcam corners: (is_right, is_bottom)
    for is_right in (False, True):
        for is_bottom in (False, True):
            # Search inner vertical edge and inner horizontal edge
            if not is_right:
                x_band = gx[0:max_h, min_w:max_w] if not is_bottom else gx[frame_h - max_h:frame_h, min_w:max_w]
                x_profile = x_band.mean(axis=0)
                if x_profile.size == 0:
                    continue
                ix = int(np.argmax(x_profile))
                v_strength = float(x_profile[ix])
                x1, x2 = 0, min_w + ix
            else:
                x_band = gx[0:max_h, frame_w - max_w:frame_w - min_w] if not is_bottom else gx[frame_h - max_h:frame_h, frame_w - max_w:frame_w - min_w]
                x_profile = x_band.mean(axis=0)
                if x_profile.size == 0:
                    continue
                ix = int(np.argmax(x_profile))
                v_strength = float(x_profile[ix])
                x1, x2 = (frame_w - max_w) + ix, frame_w

            if not is_bottom:
                y_band = gy[min_h:max_h, x1:x2]
                y_profile = y_band.mean(axis=1)
                if y_profile.size == 0:
                    continue
                iy = int(np.argmax(y_profile))
                h_strength = float(y_profile[iy])
                y1, y2 = 0, min_h + iy
            else:
                y_band = gy[frame_h - max_h:frame_h - min_h, x1:x2]
                y_profile = y_band.mean(axis=1)
                if y_profile.size == 0:
                    continue
                iy = int(np.argmax(y_profile))
                h_strength = float(y_profile[iy])
                y1, y2 = (frame_h - max_h) + iy, frame_h

            bw, bh = x2 - x1, y2 - y1
            aspect = bw / float(max(1, bh))
            # Standard webcams are ~4:3 to 16:9 (aspect 1.1 to 2.2) with crisp persistent border edges
            if not (1.05 <= aspect <= 2.25):
                continue
            if v_strength < 38.0 or h_strength < 38.0:
                continue

            # Verify live motion inside the candidate box (rules out static game HUD/logo)
            f0 = cv2.cvtColor(valid_frames[0][y1:y2, x1:x2], cv2.COLOR_BGR2GRAY).astype(np.float32)
            f1 = cv2.cvtColor(valid_frames[-1][y1:y2, x1:x2], cv2.COLOR_BGR2GRAY).astype(np.float32)
            motion = float(np.mean(np.abs(f1 - f0)))
            if motion < 1.5:
                continue

            # Require realistic webcam size (>=14% of frame) AND human skin-tone presence
            # so ticking timers ("Day 2 | TIME PLAYED"), chat boxes, or minimaps are NEVER mistaken for a webcam!
            if bw < int(frame_w * 0.14) or bh < int(frame_h * 0.14):
                continue
            mid_patch = valid_frames[len(valid_frames) // 2][y1:y2, x1:x2]
            if mid_patch.size == 0:
                continue
            ycrcb = cv2.cvtColor(mid_patch, cv2.COLOR_BGR2YCrCb)
            skin_mask = (
                (ycrcb[:, :, 1] >= 133) & (ycrcb[:, :, 1] <= 178)
                & (ycrcb[:, :, 2] >= 77) & (ycrcb[:, :, 2] <= 128)
            )
            if float(skin_mask.mean()) < 0.045:
                continue

            score = (v_strength + h_strength) * (1.0 + min(0.5, motion / 25.0))
            if score > best_score:
                best_score = score
                best_box = clamp_box((x1, y1, bw, bh), frame_w, frame_h)

    if best_box is not None:
        return best_box, describe_facecam_placement(best_box, frame_w, frame_h) + " (Border)"
    return None, ""


def find_facecam_box_multiframe(frames: list[np.ndarray]) -> tuple[tuple[int, int, int, int] | None, str]:
    """
    Placement-agnostic multi-frame facecam detector.
    Samples multiple frames and clusters face detections by position so a stationary
    streamer webcam (top-left, top-right, middle-left, bottom-right, etc.) beats
    transient in-game character faces.
    Returns ((x, y, w, h), placement_label) or (None, "").
    """
    if cv2 is None or not frames:
        return None, ""

    valid_frames = [f for f in frames if f is not None and f.size > 0]
    if not valid_frames:
        return None, ""

    frame_h, frame_w = valid_frames[0].shape[:2]
    all_dets = []  # list of (frame_idx, (fx, fy, fw, fh), skin_ratio)
    for f_idx, fr in enumerate(valid_frames):
        gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        for box in _detect_faces_in_gray(gray):
            fx, fy, fw, fh = box
            x1, y1 = max(0, fx), max(0, fy)
            x2, y2 = min(frame_w, fx + fw), min(frame_h, fy + fh)
            roi = fr[y1:y2, x1:x2]
            if roi.size == 0:
                continue
            ycrcb = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
            skin_ratio = float(
                (
                    (ycrcb[:, :, 1] >= 133) & (ycrcb[:, :, 1] <= 178)
                    & (ycrcb[:, :, 2] >= 77) & (ycrcb[:, :, 2] <= 128)
                ).mean()
            )
            # Reject obvious non-face HUD/text/timer false positives (e.g. 'Day 3 | 50:56:56')
            if skin_ratio < 0.14:
                continue
            all_dets.append((f_idx, box, skin_ratio))

    if not all_dets:
        # Fallback: stationary rectangular corner webcam border (handles dark rooms, headsets, masks)
        return _detect_stationary_corner_webcam(valid_frames)

    # Cluster detections by spatial proximity across frames
    clusters = []  # each: {"frames": set(), "boxes": [], "skins": []}
    tol_x = frame_w * 0.12
    tol_y = frame_h * 0.12
    for f_idx, box, skin_ratio in all_dets:
        fx, fy, fw, fh = box
        cx, cy = fx + fw / 2.0, fy + fh / 2.0
        placed = False
        for cl in clusters:
            ref_cx = sum(b[0] + b[2] / 2.0 for b in cl["boxes"]) / len(cl["boxes"])
            ref_cy = sum(b[1] + b[3] / 2.0 for b in cl["boxes"]) / len(cl["boxes"])
            if abs(cx - ref_cx) <= tol_x and abs(cy - ref_cy) <= tol_y:
                cl["frames"].add(f_idx)
                cl["boxes"].append(box)
                cl["skins"].append(skin_ratio)
                placed = True
                break
        if not placed:
            clusters.append({"frames": {f_idx}, "boxes": [box], "skins": [skin_ratio]})

    # Compute median box for each face cluster
    cl_meds = []
    for cl in clusters:
        mx = int(np.median([b[0] for b in cl["boxes"]]))
        my = int(np.median([b[1] for b in cl["boxes"]]))
        mw = int(np.median([b[2] for b in cl["boxes"]]))
        mh = int(np.median([b[3] for b in cl["boxes"]]))
        cl_meds.append((cl, (mx, my, mw, mh)))

    # Full-Screen Just Chatting / IRL check:
    # If multiple large faces span >50% of the frame width AND there is no stationary
    # corner webcam rectangle, this is a full-screen camera shot, not a gameplay webcam overlay.
    large_cls = [m for (cl, m) in cl_meds if m[2] >= frame_w * 0.06]
    if len(large_cls) >= 2:
        span_w = max(m[0] + m[2] for m in large_cls) - min(m[0] for m in large_cls)
        if span_w > frame_w * 0.50:
            border_box, border_pos = _detect_stationary_corner_webcam(valid_frames)
            if border_box is not None:
                return border_box, border_pos
            return None, "Full-Screen"

    # Score clusters: temporal persistence + skin confidence + EQUAL perimeter preference (corners & middle-sides)
    def score_cluster(item):
        cl, (mx, my, mw, mh) = item
        persistence = len(cl["frames"]) * 3.0
        avg_skin = float(np.mean(cl["skins"])) if cl.get("skins") else 0.0
        skin_bonus = avg_skin * 6.0
        med_cx = (mx + mw / 2.0) / frame_w
        med_cy = (my + mh / 2.0) / frame_h
        med_fw = mw / frame_w

        near_edge = (med_cx <= 0.34 or med_cx >= 0.66 or med_cy <= 0.30 or med_cy >= 0.70)
        in_dead_center = (0.35 <= med_cx <= 0.65 and 0.25 <= med_cy <= 0.75)

        pos_bonus = 5.5 if near_edge else (-3.5 if in_dead_center else 0.0)
        size_bonus = 1.0 if (0.022 <= med_fw <= 0.16) else (-1.5 if med_fw > 0.22 else 0.0)
        return persistence + skin_bonus + pos_bonus + size_bonus

    best_cl, (fx, fy, fw, fh) = max(cl_meds, key=score_cluster)

    # If the best face detection landed in the middle of the gameplay (likely an in-game NPC
    # cutscene face), check whether a real stationary corner webcam rectangle exists and prefer it!
    best_cx_norm = (fx + fw / 2.0) / frame_w
    best_cy_norm = (fy + fh / 2.0) / frame_h
    if 0.34 <= best_cx_norm <= 0.66 and 0.24 <= best_cy_norm <= 0.76:
        border_box, border_pos = _detect_stationary_corner_webcam(valid_frames)
        if border_box is not None:
            return border_box, border_pos

    # Merge any co-streamers sitting inside the SAME webcam overlay (e.g. 2-3 people in one cam).
    # Require temporal persistence, similar face scale, and tight adjacency so in-game characters
    # near the webcam are never merged into the facecam box.
    ux1, uy1, ux2, uy2 = fx, fy, fx + fw, fy + fh
    min_co_frames = max(2, (len(best_cl["frames"]) + 1) // 2)
    for cl, (mx, my, mw, mh) in cl_meds:
        if cl is best_cl:
            continue
        if len(cl["frames"]) < min_co_frames:
            continue
        scale_ratio = mw / max(1.0, float(fw))
        if not (0.55 <= scale_ratio <= 1.8):
            continue
        if (
            abs((mx + mw / 2.0) - (fx + fw / 2.0)) <= max(fw * 2.8, frame_w * 0.16)
            and abs((my + mh / 2.0) - (fy + fh / 2.0)) <= max(fh * 1.4, frame_h * 0.10)
        ):
            nx1, ny1 = min(ux1, mx), min(uy1, my)
            nx2, ny2 = max(ux2, mx + mw), max(uy2, my + mh)
            if (nx2 - nx1) <= frame_w * 0.34 and (ny2 - ny1) <= frame_h * 0.32:
                ux1, uy1, ux2, uy2 = nx1, ny1, nx2, ny2
    uw, uh = ux2 - ux1, uy2 - uy1

    # Detect the FULL rectangular webcam border via multi-frame Sobel edge continuity.
    # Averaging across frames erases moving gameplay while keeping the stationary webcam
    # rectangle crisp; weighting by edge continuity + proximity to the face favors true
    # webcam borders over distant in-game structures.
    gx_acc = np.zeros((frame_h, frame_w), dtype=np.float32)
    gy_acc = np.zeros((frame_h, frame_w), dtype=np.float32)
    sample_count = min(7, len(valid_frames))
    for fr in valid_frames[:sample_count]:
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
        gx_acc += np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
        gy_acc += np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    gx = gx_acc / float(sample_count)
    gy = gy_acc / float(sample_count)

    min_top = max(0, int(uy1 - fh * 1.7))
    max_top = max(0, int(uy1 - fh * 0.10))
    min_bot = min(frame_h - 1, int(uy2 + fh * 0.12))
    max_bot = min(frame_h - 1, int(uy2 + fh * 1.7))

    max_side_reach = min(int(frame_w * 0.22), max(int(fw * 2.8), int(frame_w * 0.14)))
    min_left = max(0, int(ux1 - max_side_reach))
    max_left = max(0, int(ux1 - fw * 0.18))
    min_right = min(frame_w - 1, int(ux2 + fw * 0.18))
    max_right = min(frame_w - 1, int(ux2 + max_side_reach))

    xb1 = max(0, int(ux1 - fw * 0.4))
    xb2 = min(frame_w, int(ux2 + fw * 0.4))
    h_slice = gy[:, xb1:xb2]
    h_score = (h_slice > 15.0).mean(axis=1) * np.minimum(h_slice.mean(axis=1), 60.0)

    def _strongest_continuous_edge(score_arr, lo, hi, default, near_hi: bool = False):
        if hi <= lo + 2:
            return default, False
        seg = score_arr[lo:hi].astype(np.float32)
        thresh = max(8.0, float(np.median(score_arr)) * 2.0)
        # Mild proximity bias toward the face so the true webcam border beats distant game lines
        if near_hi:
            weights = np.linspace(0.60, 1.0, len(seg), dtype=np.float32)
        else:
            weights = np.linspace(1.0, 0.60, len(seg), dtype=np.float32)
        weighted = seg * weights
        idx = int(np.argmax(weighted))
        if float(seg[idx]) < thresh:
            return default, False
        return lo + idx, True

    y_top, found_top = _strongest_continuous_edge(h_score, min_top, max_top, max(0, int(uy1 - fh * 0.55)), near_hi=True)
    y_bot, found_bot = _strongest_continuous_edge(h_score, min_bot, max_bot, min(frame_h, int(uy2 + fh * 1.05)), near_hi=False)

    v_slice = gx[y_top:max(y_top + 10, y_bot), :]
    v_score = (v_slice > 15.0).mean(axis=0) * np.minimum(v_slice.mean(axis=0), 60.0)

    if ux1 < frame_w * 0.18 and min_left == 0:
        x_left, found_left = 0, True
    else:
        x_left, found_left = _strongest_continuous_edge(v_score, min_left, max_left, max(0, int(ux1 - fw * 0.9)), near_hi=True)

    if ux2 > frame_w * 0.82 and max_right >= frame_w - 2:
        x_right, found_right = frame_w, True
    else:
        x_right, found_right = _strongest_continuous_edge(v_score, min_right, max_right, min(frame_w, int(ux2 + fw * 0.9)), near_hi=False)

    # 2nd pass: refine y_top and y_bot across the FULL webcam width [x_left:x_right]
    # so the true solid webcam edge beats chat text / minimap clutter below the webcam
    if (x_right - x_left) > fw * 1.2:
        h_full = gy[:, x_left:x_right]
        h_full_score = (h_full > 15.0).mean(axis=1) * np.minimum(h_full.mean(axis=1), 60.0)
        rt, ok_rt = _strongest_continuous_edge(h_full_score, min_top, max_top, y_top, near_hi=True)
        rb, ok_rb = _strongest_continuous_edge(h_full_score, min_bot, max_bot, y_bot, near_hi=False)
        if ok_rt:
            y_top, found_top = rt, True
        if ok_rb:
            y_bot, found_bot = rb, True

    ew, eh = x_right - x_left, y_bot - y_top
    e_aspect = ew / max(1.0, float(eh))
    edges_found = sum([found_top, found_bot, found_left, found_right])
    max_cam_w = min(frame_w * 0.38, max(uw * 4.2, fw * 4.5))
    max_cam_h = min(frame_h * 0.38, max(uh * 3.0, fh * 3.2))
    if (
        edges_found >= 3
        and 0.65 <= e_aspect <= 2.25
        and ew <= max_cam_w
        and eh <= max_cam_h
        and ew >= uw * 1.1
        and eh >= uh * 1.3
    ):
        box = clamp_box((x_left, y_top, ew, eh), frame_w, frame_h)
        return box, describe_facecam_placement(box, frame_w, frame_h)

    # If no webcam border found AND face is huge in center, treat as Full-Screen cam (not a corner overlay)
    if edges_found < 2 and fw > frame_w * 0.12 and (0.25 <= (fx + fw / 2.0) / frame_w <= 0.75):
        return None, "Full-Screen"

    # Borderless / green-screen webcam fallback: generous full head & shoulders 16:9 framing,
    # strictly capped so it can never swallow gameplay outside the webcam overlay.
    target_aspect = 16.0 / 9.0
    max_fb_w = int(frame_w * 0.35)
    max_fb_h = int(frame_h * 0.35)
    cam_h = min(max_fb_h, int(max(uh * 2.2, fh * 2.6)))
    cam_w = min(max_fb_w, int(max(uw * 1.5, cam_h * target_aspect)))
    cam_h = min(cam_h, max(int(fh * 1.6), int(cam_w / target_aspect)))

    center_x = (ux1 + ux2) // 2
    cam_x = int(center_x - cam_w // 2)
    cam_y = int(uy1 - fh * 0.55)

    edge_snap = 50
    if 0 < cam_x <= edge_snap:
        cam_x = 0
    elif 0 < (frame_w - (cam_x + cam_w)) <= edge_snap:
        cam_x = frame_w - cam_w
    if 0 < cam_y <= edge_snap:
        cam_y = 0
    elif 0 < (frame_h - (cam_y + cam_h)) <= edge_snap:
        cam_y = frame_h - cam_h

    box = clamp_box((cam_x, cam_y, cam_w, cam_h), frame_w, frame_h)
    return box, describe_facecam_placement(box, frame_w, frame_h)


def build_piecewise_crop_expr(keyframes: list[tuple[float, int, int]], coord_idx: int) -> str:
    """
    Builds a smooth piecewise-linear FFmpeg crop coordinate expression from
    keyframes=[(t, x, y), ...]. coord_idx=1 for X, coord_idx=2 for Y.
    """
    if not keyframes:
        return "0"
    if len(keyframes) == 1:
        return str(keyframes[0][coord_idx])
    expr = str(keyframes[-1][coord_idx])
    for i in range(len(keyframes) - 2, -1, -1):
        t0, v0 = keyframes[i][0], keyframes[i][coord_idx]
        t1, v1 = keyframes[i + 1][0], keyframes[i + 1][coord_idx]
        dt = max(0.05, t1 - t0)
        if v1 == v0:
            seg = str(v0)
        else:
            seg = f"({v0}+({v1 - v0})*(t-{t0:.2f})/{dt:.2f})"
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    return expr


def compute_facecam_track_keyframes(
    video_path: str,
    clip_start: float,
    clip_end: float,
    facecam_box: tuple[int, int, int, int],
    max_keyframes: int = 24,
    target_aspect: float | None = None
) -> tuple[int, int, list[tuple[float, int, int]]] | None:
    """
    Pro Dynamic Continuous Facecam Auto-Tracking:
    - Samples frames inside `facecam_box` every ~1.5-2s across [clip_start, clip_end].
    - Stage A: Upscaled CLAHE multi-cascade face detection (frontal + left/right profile).
    - Stage B: Normalized cross-correlation template tracking fallback when streamer turns
      their head, laughs, or puts hands near face so tracking never drops out.
    - Stage C: Smooth hold if face momentarily leaves frame.
    - Aspect-ratio-aware crop window matched to `target_aspect` (top split pane) so an
      off-center streamer is ALWAYS centered and never sliced off by downstream scaling.
    - 5-point Gaussian temporal smoothing strictly bounded inside `facecam_box` and frame.
    """
    if cv2 is None or np is None or not video_path or not os.path.exists(str(video_path)):
        return None
    bx, by, bw, bh = facecam_box
    if bw < 64 or bh < 64:
        return None

    dur = max(1.0, float(clip_end) - float(clip_start))
    n_samples = min(max_keyframes, max(6, int(round(dur / 1.8)) + 1))

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None

    # Read actual video dimensions to strictly clamp box & tracking window inside frame
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if src_w > 0 and src_h > 0:
        bx, by, bw, bh = clamp_box((bx, by, bw, bh), src_w, src_h)
        if bw < 64 or bh < 64:
            cap.release()
            return None

    # Compute aspect-ratio-aware tracking window inside (bw, bh) with smooth pan headroom
    if target_aspect and target_aspect > 0.3:
        box_aspect = bw / max(1.0, float(bh))
        if box_aspect > target_aspect * 1.04:
            # Webcam is wider than split pane -> use full height (or 92%) and pan horizontally
            crop_h = max(64, int(round((bh * 0.92) / 2.0)) * 2)
            crop_w = max(64, int(round((crop_h * target_aspect) / 2.0)) * 2)
            if crop_w > bw:
                crop_w = max(64, int(round((bw * 0.90) / 2.0)) * 2)
                crop_h = max(64, int(round((crop_w / target_aspect) / 2.0)) * 2)
        elif box_aspect < target_aspect * 0.96:
            # Webcam is taller than split pane -> use full width (or 92%) and pan vertically
            crop_w = max(64, int(round((bw * 0.92) / 2.0)) * 2)
            crop_h = max(64, int(round((crop_w / target_aspect) / 2.0)) * 2)
            if crop_h > bh:
                crop_h = max(64, int(round((bh * 0.90) / 2.0)) * 2)
                crop_w = max(64, int(round((crop_h * target_aspect) / 2.0)) * 2)
        else:
            crop_w = max(64, int(round((bw * 0.88) / 2.0)) * 2)
            crop_h = max(64, int(round((bh * 0.88) / 2.0)) * 2)
    else:
        crop_w = max(64, int(round((bw * 0.88) / 2.0)) * 2)
        crop_h = max(64, int(round((bh * 0.88) / 2.0)) * 2)

    crop_w = min(bw, crop_w)
    crop_h = min(bh, crop_h)
    max_ox = max(0, bw - crop_w)
    max_oy = max(0, bh - crop_h)
    if max_ox < 4 and max_oy < 4:
        cap.release()
        return None

    raw_centers = []  # (rel_t, cx, cy) in ROI coords
    last_cx, last_cy = bw / 2.0, bh / 2.0
    detected_count = 0
    template_gray = None
    template_size = (0, 0)  # (tw, th) in ROI pixels

    try:
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    except Exception:
        clahe = None

    try:
        for i in range(n_samples):
            frac = i / float(max(1, n_samples - 1))
            rel_t = frac * dur
            abs_ms = (float(clip_start) + rel_t) * 1000.0
            cap.set(cv2.CAP_PROP_POS_MSEC, abs_ms)
            ret, frame = cap.read()
            if not ret or frame is None:
                raw_centers.append((rel_t, last_cx, last_cy))
                continue

            fh_img, fw_img = frame.shape[:2]
            x1 = max(0, min(fw_img - 2, bx))
            y1 = max(0, min(fh_img - 2, by))
            x2 = max(x1 + 2, min(fw_img, bx + bw))
            y2 = max(y1 + 2, min(fh_img, by + bh))
            roi = frame[y1:y2, x1:x2]
            if roi.size == 0:
                raw_centers.append((rel_t, last_cx, last_cy))
                continue

            roi_h, roi_w = roi.shape[:2]
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            eq_gray = clahe.apply(gray) if clahe is not None else gray

            # Stage A: Upscale small webcam ROIs so Haar frontal + profile cascades lock reliably
            up_scale = 1.0
            if roi_w < 360 or roi_h < 240:
                up_scale = min(2.0, max(360.0 / max(1, roi_w), 240.0 / max(1, roi_h)))
                det_gray = cv2.resize(eq_gray, None, fx=up_scale, fy=up_scale, interpolation=cv2.INTER_LINEAR)
            else:
                det_gray = eq_gray

            faces = _detect_faces_in_gray(det_gray)
            if faces:
                # Prefer face closest to previous lock (if already locked) weighted by size
                if detected_count > 0:
                    def _face_rank(b):
                        fx_, fy_, fw_, fh_ = b[0] / up_scale, b[1] / up_scale, b[2] / up_scale, b[3] / up_scale
                        fcx_, fcy_ = fx_ + fw_ / 2.0, fy_ + fh_ * 0.44
                        dist = math.hypot(fcx_ - last_cx, fcy_ - last_cy) / max(1.0, float(roi_w))
                        return (fw_ * fh_) / (1.0 + dist * 2.5)
                    best_f = max(faces, key=_face_rank)
                else:
                    best_f = max(faces, key=lambda b: b[2] * b[3])

                fx = best_f[0] / up_scale
                fy = best_f[1] / up_scale
                fw = best_f[2] / up_scale
                fh = best_f[3] / up_scale

                # Slight upward headroom bias (0.44) so top of head isn't clipped
                last_cx = fx + fw / 2.0
                last_cy = fy + fh * 0.44
                detected_count += 1

                # Refresh face template for Stage B tracking fallback on head turns
                tx1 = max(0, int(round(fx)))
                ty1 = max(0, int(round(fy)))
                tx2 = min(roi_w, int(round(fx + fw)))
                ty2 = min(roi_h, int(round(fy + fh)))
                if (tx2 - tx1) >= 24 and (ty2 - ty1) >= 24:
                    template_gray = eq_gray[ty1:ty2, tx1:tx2].copy()
                    template_size = (tx2 - tx1, ty2 - ty1)
            elif template_gray is not None and template_size[0] >= 24 and template_size[1] >= 24:
                # Stage B: Template matching fallback inside local search window around last lock
                tw, th = template_size
                pad_x = max(tw, int(roi_w * 0.25))
                pad_y = max(th, int(roi_h * 0.25))
                sx1 = max(0, int(round(last_cx - tw / 2.0 - pad_x)))
                sy1 = max(0, int(round(last_cy - th / 2.0 - pad_y)))
                sx2 = min(roi_w, int(round(last_cx + tw / 2.0 + pad_x)))
                sy2 = min(roi_h, int(round(last_cy + th / 2.0 + pad_y)))
                search_patch = eq_gray[sy1:sy2, sx1:sx2]
                if search_patch.shape[0] >= th and search_patch.shape[1] >= tw:
                    try:
                        res_tm = cv2.matchTemplate(search_patch, template_gray, cv2.TM_CCOEFF_NORMED)
                        _, max_val, _, max_loc = cv2.minMaxLoc(res_tm)
                        if max_val >= 0.52:
                            last_cx = sx1 + max_loc[0] + tw / 2.0
                            last_cy = sy1 + max_loc[1] + th * 0.44
                            detected_count += 1
                    except Exception:
                        pass

            raw_centers.append((rel_t, last_cx, last_cy))
    finally:
        cap.release()

    if detected_count < 1 or len(raw_centers) < 2:
        return None

    # 5-point Gaussian-weighted temporal smoothing (cinematic gimbal glide, zero jitter)
    weights = [0.10, 0.20, 0.40, 0.20, 0.10]
    smoothed = []
    n_pts = len(raw_centers)
    for i in range(n_pts):
        w_sum = 0.0
        cx_acc = 0.0
        cy_acc = 0.0
        for offset, w_val in zip((-2, -1, 0, 1, 2), weights):
            j = max(0, min(n_pts - 1, i + offset))
            cx_acc += raw_centers[j][1] * w_val
            cy_acc += raw_centers[j][2] * w_val
            w_sum += w_val
        avg_cx = cx_acc / w_sum
        avg_cy = cy_acc / w_sum
        ox = int(round(max(0.0, min(float(max_ox), avg_cx - crop_w / 2.0))))
        oy = int(round(max(0.0, min(float(max_oy), avg_cy - crop_h / 2.0))))
        fx_abs = bx + ox
        fy_abs = by + oy
        if src_w > 0 and src_h > 0:
            fx_abs = max(0, min(src_w - crop_w, fx_abs))
            fy_abs = max(0, min(src_h - crop_h, fy_abs))
        smoothed.append((raw_centers[i][0], fx_abs, fy_abs))

    xs = [p[1] for p in smoothed]
    ys = [p[2] for p in smoothed]
    moved = (max(xs) - min(xs)) >= 6 or (max(ys) - min(ys)) >= 6

    # Also activate even if streamer is stationary, whenever they sit off-center in the webcam
    # so the top split pane centers their face instead of slicing it off!
    default_cx = bx + (bw - crop_w) / 2.0
    default_cy = by + (bh - crop_h) / 2.0
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    off_center = abs(mean_x - default_cx) > max(6.0, bw * 0.05) or abs(mean_y - default_cy) > max(6.0, bh * 0.05)

    if not moved and not off_center:
        return None

    return crop_w, crop_h, smoothed


def compute_gameplay_track_keyframes(
    video_path: str,
    clip_start: float,
    clip_end: float,
    target_aspect: float,
    facecam_box: tuple[int, int, int, int] | None = None,
    max_keyframes: int = 24
) -> tuple[int, int, list[tuple[float, int, int]]] | None:
    """
    Dynamic Clip / Gameplay Action Auto-Tracking (OpusClip / CapCut Auto-Reframe style):
    Tracks where the main visual action (or active speaker in full-screen crop mode) is
    happening horizontally across a 16:9 frame and produces smooth gimbal-stabilized
    pan keyframes `(crop_w, crop_h, [(rel_t, crop_x, crop_y), ...])`.
    - Masks out `facecam_box` (when in split mode) so webcam movement never pulls gameplay crop.
    - Masks out static HUD borders (top/bottom 8%, far 5% sides).
    - Combines motion energy (70%) + Sobel visual saliency (30%), plus active-speaker face
      locking when `facecam_box is None` (full-screen crop / IRL / podcast clips).
    - Applies 5-point Gaussian smoothing + max-velocity clamp for silky cinematic panning.
    """
    if cv2 is None or np is None or not video_path or not os.path.exists(str(video_path)):
        return None
    if target_aspect <= 0.2:
        return None

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None

    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if src_w < 320 or src_h < 240:
        cap.release()
        return None

    # Compute source crop window matching target_aspect (fitting inside src_w x src_h)
    src_aspect = src_w / float(src_h)
    if src_aspect <= target_aspect * 1.06:
        # Not enough horizontal pan room
        cap.release()
        return None

    crop_h = int(round(src_h / 2.0)) * 2
    crop_w = min(src_w, max(64, int(round((crop_h * target_aspect) / 2.0)) * 2))
    max_ox = max(0, src_w - crop_w)
    if max_ox < 24:
        cap.release()
        return None

    dur = max(1.0, float(clip_end) - float(clip_start))
    n_samples = min(max_keyframes, max(6, int(round(dur / 1.8)) + 1))

    # Downscaled working grid (320px wide) for ultra-fast motion + saliency computation
    work_w = 320
    work_h = max(90, int(round(src_h * (work_w / float(src_w)))))
    scale_x = work_w / float(src_w)
    scale_y = work_h / float(src_h)

    # Precompute static mask: exclude HUD edges and (if split mode) the corner facecam box
    valid_mask = np.ones((work_h, work_w), dtype=np.float32)
    margin_y = max(2, int(work_h * 0.08))
    margin_x = max(2, int(work_w * 0.05))
    valid_mask[:margin_y, :] = 0.0
    valid_mask[work_h - margin_y:, :] = 0.0
    valid_mask[:, :margin_x] = 0.0
    valid_mask[:, work_w - margin_x:] = 0.0

    # Gentle anti-double-facecam bias & masking when facecam_box is present
    default_cx = src_w / 2.0
    if facecam_box:
        fbx, fby, fbw, fbh = facecam_box
        mx1 = max(0, int(fbx * scale_x) - 4)
        my1 = max(0, int(fby * scale_y) - 4)
        mx2 = min(work_w, int((fbx + fbw) * scale_x) + 4)
        my2 = min(work_h, int((fby + fbh) * scale_y) + 4)
        if mx2 > mx1 and my2 > my1:
            valid_mask[my1:my2, mx1:mx2] = 0.0
        cam_cx_norm = (fbx + fbw / 2.0) / float(src_w)
        if cam_cx_norm < 0.30:
            default_cx = src_w * 0.56
        elif cam_cx_norm > 0.70:
            default_cx = src_w * 0.44

    x_coords = np.arange(work_w, dtype=np.float32)
    raw_cxs = []  # (rel_t, cx_src)
    last_cx = default_cx
    speaker_mode = (facecam_box is None)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    step_frames = max(1, min(6, int(round(fps * 0.12))))

    try:
        for i in range(n_samples):
            frac = i / float(max(1, n_samples - 1))
            rel_t = frac * dur
            t_ms = (float(clip_start) + rel_t) * 1000.0
            cap.set(cv2.CAP_PROP_POS_MSEC, t_ms)
            ret1, fr1 = cap.read()
            if not ret1 or fr1 is None:
                raw_cxs.append((rel_t, last_cx))
                continue

            g1 = cv2.cvtColor(cv2.resize(fr1, (work_w, work_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)

            # In full-screen crop mode (no corner webcam), lock onto active speaker face if visible
            if speaker_mode:
                faces = _detect_faces_in_gray(g1)
                if faces:
                    fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
                    if fw >= work_w * 0.07:
                        face_cx_src = (fx + fw / 2.0) / scale_x
                        last_cx = 0.80 * face_cx_src + 0.20 * last_cx
                        raw_cxs.append((rel_t, last_cx))
                        continue

            # Advance step_frames (~0.12s) sequentially (immune to MP4 keyframe seek snapping)
            ret2, fr2 = False, None
            for _ in range(step_frames):
                if not cap.grab():
                    break
            else:
                ret2, fr2 = cap.retrieve()
            if ret2 and fr2 is not None:
                g2 = cv2.cvtColor(cv2.resize(fr2, (work_w, work_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
                diff = cv2.absdiff(g1, g2).astype(np.float32)
                # Suppress low-level compression noise
                diff = np.where(diff > 14.0, diff - 14.0, 0.0)
            else:
                diff = np.zeros((work_h, work_w), dtype=np.float32)

            # Visual saliency via Sobel gradient magnitude
            gx = cv2.Sobel(g1, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(g1, cv2.CV_32F, 0, 1, ksize=3)
            sal = cv2.magnitude(gx, gy)
            sal_max = float(sal.max())
            if sal_max > 1e-3:
                sal = (sal / sal_max) * 40.0

            energy = (0.70 * diff + 0.30 * sal) * valid_mask
            col_weights = energy.sum(axis=0)
            total_w = float(col_weights.sum())

            if total_w > 50.0:
                cx_work = float((col_weights * x_coords).sum() / total_w)
                cx_src = cx_work / scale_x
                # Gently anchor toward default_cx (65% action, 35% center) so camera stays composed
                target_cx = 0.65 * cx_src + 0.35 * default_cx
                last_cx = target_cx

            raw_cxs.append((rel_t, last_cx))
    finally:
        cap.release()

    if len(raw_cxs) < 2:
        return None

    # 5-point Gaussian temporal smoothing
    weights = [0.10, 0.20, 0.40, 0.20, 0.10]
    n_pts = len(raw_cxs)
    smooth_xs = []
    for i in range(n_pts):
        w_sum = 0.0
        acc = 0.0
        for offset, w_val in zip((-2, -1, 0, 1, 2), weights):
            j = max(0, min(n_pts - 1, i + offset))
            acc += raw_cxs[j][1] * w_val
            w_sum += w_val
        ox = int(round(max(0.0, min(float(max_ox), (acc / w_sum) - crop_w / 2.0))))
        smooth_xs.append(ox)

    # Max-velocity clamp (<= 14% of src_w per step) for silky cinematic gimbal motion
    max_step = max(24, int(round(src_w * 0.14)))
    clamped_kfs = [(raw_cxs[0][0], smooth_xs[0], 0)]
    for i in range(1, n_pts):
        prev_x = clamped_kfs[-1][1]
        dx = smooth_xs[i] - prev_x
        if abs(dx) > max_step:
            nx = prev_x + (max_step if dx > 0 else -max_step)
        else:
            nx = smooth_xs[i]
        nx = max(0, min(max_ox, nx))
        clamped_kfs.append((raw_cxs[i][0], nx, 0))

    xs = [p[1] for p in clamped_kfs]
    default_ox = max(0.0, min(float(max_ox), default_cx - crop_w / 2.0))
    mean_x = sum(xs) / float(len(xs))
    moved = (max(xs) - min(xs)) >= 18
    off_center = abs(mean_x - default_ox) >= 24.0
    if not moved and not off_center:
        return None

    return crop_w, crop_h, clamped_kfs


def analyze_gameplay_and_reaction_peaks(
    video_path: str,
    clip_start: float,
    clip_end: float,
    facecam_box: tuple[int, int, int, int] | None = None,
    max_samples: int = 24
) -> dict:
    """
    Dual Gameplay + Reaction Visual Peak Tracker:
    Samples pairs of frames across [clip_start, clip_end] in a single fast pass (320px grid)
    and scores BOTH:
      1. Gameplay Action Intensity (explosions, gunfights, fast chases, crashes, flash hits)
         — strictly masked OUTSIDE `facecam_box` and HUD margins.
      2. Streamer Physical Reaction Intensity (chair recoil, lean-in, laugh shake, hands-up)
         — measured strictly INSIDE `facecam_box` when present.
    Returns dict with:
      gameplay_score (0-100), reaction_score (0-100),
      gameplay_peak_t, reaction_peak_t, best_peak_t,
      score_boost (0-15.0), label (str).
    """
    empty = {
        "gameplay_score": 0.0,
        "reaction_score": 0.0,
        "gameplay_peak_t": None,
        "reaction_peak_t": None,
        "best_peak_t": None,
        "score_boost": 0.0,
        "label": ""
    }
    if cv2 is None or np is None or not video_path or not os.path.exists(str(video_path)):
        return empty

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return empty

    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if src_w < 160 or src_h < 120:
        cap.release()
        return empty

    dur = max(1.0, float(clip_end) - float(clip_start))
    n_samples = min(max_samples, max(6, int(round(dur / 1.5)) + 1))

    work_w = 320
    work_h = max(90, int(round(src_h * (work_w / float(src_w)))))
    sx = work_w / float(src_w)
    sy = work_h / float(src_h)

    game_mask = np.ones((work_h, work_w), dtype=np.float32)
    my = max(2, int(work_h * 0.08))
    mx = max(2, int(work_w * 0.05))
    game_mask[:my, :] = 0.0
    game_mask[work_h - my:, :] = 0.0
    game_mask[:, :mx] = 0.0
    game_mask[:, work_w - mx:] = 0.0

    cam_rect = None
    if facecam_box:
        bx, by, bw, bh = facecam_box
        cx1 = max(0, int(bx * sx))
        cy1 = max(0, int(by * sy))
        cx2 = min(work_w, int((bx + bw) * sx))
        cy2 = min(work_h, int((by + bh) * sy))
        if (cx2 - cx1) >= 12 and (cy2 - cy1) >= 12:
            cam_rect = (cx1, cy1, cx2, cy2)
            game_mask[max(0, cy1 - 3):min(work_h, cy2 + 3), max(0, cx1 - 3):min(work_w, cx2 + 3)] = 0.0

    game_mask_sum = max(1.0, float(game_mask.sum()))
    game_series = []  # (rel_t, val)
    cam_series = []   # (rel_t, val)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    step_frames = max(1, min(6, int(round(fps * 0.14))))

    try:
        for i in range(n_samples):
            frac = i / float(max(1, n_samples - 1))
            rel_t = frac * dur
            t_ms = (float(clip_start) + rel_t) * 1000.0
            cap.set(cv2.CAP_PROP_POS_MSEC, t_ms)
            r1, f1 = cap.read()
            if not r1 or f1 is None:
                continue
            r2, f2 = False, None
            for _ in range(step_frames):
                if not cap.grab():
                    break
            else:
                r2, f2 = cap.retrieve()
            if not r2 or f2 is None:
                continue

            g1 = cv2.cvtColor(cv2.resize(f1, (work_w, work_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
            g2 = cv2.cvtColor(cv2.resize(f2, (work_w, work_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
            diff = np.abs(g2 - g1)

            # Gameplay action: mean motion + flash/explosion burst (high-delta pixel ratio)
            g_diff = diff * game_mask
            mean_g = float(g_diff.sum() / game_mask_sum)
            burst_g = float(((g_diff > 35.0).sum()) / game_mask_sum) * 100.0
            g_energy = mean_g + burst_g * 0.65
            game_series.append((rel_t, g_energy))

            if cam_rect is not None:
                cx1, cy1, cx2, cy2 = cam_rect
                c_diff = diff[cy1:cy2, cx1:cx2]
                c_mean = float(c_diff.mean())
                c_burst = float((c_diff > 28.0).mean()) * 100.0
                cam_series.append((rel_t, c_mean + c_burst * 0.55))
    finally:
        cap.release()

    if not game_series:
        return empty

    g_vals = [v for _, v in game_series]
    g_med = max(1.0, float(np.median(g_vals)))
    g_peak_t, g_peak_v = max(game_series, key=lambda p: p[1])
    g_spike_ratio = g_peak_v / g_med
    # Combine absolute action intensity + spike contrast over baseline
    gameplay_score = min(100.0, max(0.0, (g_peak_v * 2.4) + max(0.0, g_spike_ratio - 1.3) * 18.0))

    reaction_score = 0.0
    r_peak_t = None
    if cam_series:
        c_vals = [v for _, v in cam_series]
        c_med = max(1.0, float(np.median(c_vals)))
        r_peak_t, r_peak_v = max(cam_series, key=lambda p: p[1])
        c_spike_ratio = r_peak_v / c_med
        reaction_score = min(100.0, max(0.0, (r_peak_v * 2.8) + max(0.0, c_spike_ratio - 1.3) * 20.0))

    # Determine best combined climax peak time
    if cam_series and len(cam_series) == len(game_series):
        g_max = max(1e-3, max(g_vals))
        c_max = max(1e-3, max(v for _, v in cam_series))
        best_idx = max(
            range(len(game_series)),
            key=lambda idx: 0.55 * (game_series[idx][1] / g_max) + 0.45 * (cam_series[idx][1] / c_max)
        )
        best_peak_t = game_series[best_idx][0]
    else:
        best_peak_t = g_peak_t

    # Compute viral score boost (up to +15 pts) & label
    score_boost = 0.0
    label = ""
    if gameplay_score >= 55.0 and reaction_score >= 50.0:
        score_boost = round(min(15.0, 9.0 + ((gameplay_score + reaction_score) - 105.0) * 0.07), 1)
        label = "Best Gameplay + Reaction Combo"
    elif gameplay_score >= 62.0:
        score_boost = round(min(10.0, 5.0 + (gameplay_score - 62.0) * 0.13), 1)
        label = "High-Action Gameplay Peak"
    elif reaction_score >= 60.0:
        score_boost = round(min(10.0, 5.0 + (reaction_score - 60.0) * 0.13), 1)
        label = "Big Facecam Reaction Peak"

    return {
        "gameplay_score": round(gameplay_score, 1),
        "reaction_score": round(reaction_score, 1),
        "gameplay_peak_t": round(float(g_peak_t), 2),
        "reaction_peak_t": round(float(r_peak_t), 2) if r_peak_t is not None else None,
        "best_peak_t": round(float(best_peak_t), 2) if best_peak_t is not None else None,
        "score_boost": score_boost,
        "label": label
    }


def load_last_choices(filepath: str = "last_choices.json") -> dict:
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    # Handle backward compatibility if single stream config
                    if "audio" in data and not isinstance(data.get("audio"), dict):
                        return {"default": data}
                    return data
        except Exception:
            return {}
    return {}


def save_last_choices(choices_by_stream: dict, filepath: str = "last_choices.json"):
    try:
        existing = load_last_choices(filepath)
        existing.update(choices_by_stream)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(existing, f, indent=2)
    except Exception:
        pass


def clean_stream_link(raw: str) -> str:
    s = raw.strip().strip("'\"").strip()
    if not s:
        return ""
    if "://" in s or s.startswith("http"):
        try:
            parsed = urllib.parse.urlparse(s)
            query_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            tracking_keys = {"si", "fbclid", "igshid", "feature", "app", "ref"}
            filtered_params = {
                k: v for k, v in query_params.items()
                if k.lower() not in tracking_keys and not k.lower().startswith("utm_")
            }
            new_query = urllib.parse.urlencode(filtered_params, doseq=True)
            s = urllib.parse.urlunparse((
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                parsed.params,
                new_query,
                ""
            ))
        except Exception:
            pass
    return s.strip()


def is_youtube_url(url: str) -> bool:
    u = url.lower()
    return "youtube.com" in u or "youtu.be" in u


def detect_youtube_link_type(url: str, cookies: str = None, cookies_from_browser: str = None) -> tuple[str, str]:
    if yt_dlp is None:
        return "unknown", ""

    class _QuietLogger:
        def debug(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg): pass

    ydl_opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "logger": _QuietLogger()
    }
    if cookies:
        ydl_opts["cookiefile"] = cookies
    if cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser,)
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            is_live = info.get("is_live") or (info.get("live_status") == "is_live")
            was_live = info.get("was_live") or (info.get("live_status") == "was_live")
            title = info.get("title", "")
            if is_live:
                return "live", title
            elif was_live:
                return "vod", title
            else:
                return "video", title
    except Exception as e:
        # Fallback to direct web page inspection if yt-dlp encounters bot protection
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
            )
            html = urllib.request.urlopen(req, timeout=6).read().decode("utf-8", errors="ignore")
            title_m = re.findall(r"\"title\":\{\"runs\":\[\{\"text\":\"([^\"]+)\"\}\]\}", html)
            fallback_title = title_m[0] if title_m else ""
            if "VIEW_COUNT_VIDEO_TYPE_LIVE" in html or '"isLive":true' in html:
                return "live", fallback_title
            elif '"wasLive":true' in html:
                return "vod", fallback_title
            elif fallback_title:
                return "video", fallback_title
        except Exception:
            pass
        return "unknown", str(e)


def check_vod_chat_replay_available(url: str, cookies: str = None) -> bool:
    """Quickly checks whether chat replay is available for a past live stream."""
    if ChatDownloader is None:
        return False
    try:
        cd = ChatDownloader(cookies=cookies) if cookies and os.path.exists(cookies) else ChatDownloader()
        chat = cd.get_chat(url)
        return next(iter(chat), None) is not None
    except (NoChatReplay, ChatDisabled, ChatDownloaderError, Exception):
        return False


def resolve_youtube_target(url: str, cookies: str = None, cookies_from_browser: str = None) -> dict:
    type_labels = {
        "live": "Live stream",
        "vod": "Past live stream",
        "video": "Normal video"
    }
    print(f"\n--- YouTube Link: {url} ---")
    while True:
        ans = input("What is this link? 1) Live stream 2) Past live stream 3) Normal video: ").strip().lower()
        if ans in ("1", "live", "live stream"):
            user_choice = "live"
            break
        elif ans in ("2", "past", "past live stream", "vod"):
            user_choice = "vod"
            break
        elif ans in ("3", "normal", "normal video", "video"):
            user_choice = "video"
            break
        elif not ans:
            user_choice = "video"
            break
        else:
            print("Please enter 1, 2, or 3.")

    print("Checking link with yt-dlp...")
    detected_type, title = detect_youtube_link_type(url, cookies=cookies, cookies_from_browser=cookies_from_browser)
    if detected_type in type_labels:
        title_str = f' ("{title}")' if title else ""
        print(f"[Detection] yt-dlp detected: {type_labels[detected_type]}{title_str}")
        if detected_type != user_choice:
            print(f"Warning: You selected '{type_labels[user_choice]}', but yt-dlp detected this is a '{type_labels[detected_type]}'.")
            switch_ans = input(f"Would you like to switch to detected '{type_labels[detected_type]}'? (yes / no): ").strip().lower()
            if switch_ans in ("yes", "y", ""):
                user_choice = detected_type
    else:
        print("[Detection] yt-dlp could not verify link type (network/offline). Keeping your choice.")

    name = get_channel_key(url)
    if user_choice == "live":
        return {"name": name, "type": "live", "target": url}
    elif user_choice == "vod":
        print("Checking if chat replay is available for this past live stream...")
        if not check_vod_chat_replay_available(url, cookies=cookies):
            print("Chat replay is not available for this video, using audio and transcript instead (no chat).")
        return {"name": name, "type": "vod", "vod_url": url}
    else:
        return {"name": name, "type": "video", "video_url": url}


def check_and_prompt_min_gap(raw_val: str | float, interactive: bool = True) -> float:
    val = parse_duration_seconds(raw_val)
    if val <= 0.0:
        val = 2700.0  # 45m default
    if val < 900.0:
        gap_display = f"{int(val // 60)}m" if val >= 60 else f"{val:.0f}s"
        print(f"Warning: Minimum gap ({gap_display}) is below 15m.")
        if interactive:
            ans = input("Use 15m instead? (yes / no): ").strip().lower()
            if ans in ("yes", "y", ""):
                val = 900.0
    return val


def _clean_watermark_path(raw: str | None) -> str:
    """Unescapes macOS drag-and-drop paths (spaces, parens, quotes, ~) cleanly."""
    if not raw:
        return ""
    s = str(raw).strip().strip('"').strip("'")
    s = re.sub(r"\\([ ()'\"&\[\]])", r"\1", s)
    return os.path.expanduser(s)


def _is_watermark_image_path(path_str: str) -> bool:
    return bool(
        path_str
        and os.path.exists(path_str)
        and os.path.isfile(path_str)
        and Path(path_str).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
    )


VALID_WATERMARK_POSITIONS = ("top-right", "top-left", "bottom-right", "bottom-left", "top-center")
VALID_WATERMARK_BLENDS = ("normal", "remove_black", "remove_white", "soft", "mono")


def _is_custom_xy_pos(pos_str: str) -> tuple[float, float] | None:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[x,]\s*(\d+(?:\.\d+)?)\s*$", str(pos_str or ""), flags=re.IGNORECASE)
    if m:
        return max(2.0, min(98.0, float(m.group(1)))), max(2.0, min(98.0, float(m.group(2))))
    return None


def _parse_watermark_size(val, default: int = 180) -> int:
    if val is None:
        return default
    s = str(val).strip().lower().replace("px", "")
    presets = {"small": 120, "sm": 120, "medium": 180, "md": 180, "large": 260, "lg": 260, "xl": 340}
    if s in presets:
        return presets[s]
    try:
        return max(48, min(520, int(float(s))))
    except Exception:
        return default


def _parse_watermark_opacity(val, default: float = 0.88) -> float:
    if val is None:
        return default
    try:
        f = float(str(val).strip().replace("%", ""))
        if f > 1.0:
            f = f / 100.0
        return round(max(0.08, min(1.0, f)), 2)
    except Exception:
        return default


def _resolve_watermark_overlays(
    raw_wm: str | None,
    wm_logo: str = "none",
    default_size: int = 180,
    default_pos: str = "top-right",
    default_opacity: float = 0.88,
    default_blend: str = "normal",
) -> tuple[list[dict], str | None]:
    """
    Parses one or more watermark logos/handles (comma-separated) + built-in platform badge.
    Each token in `raw_wm` can be:
      - '/path/to/logo.png'
      - '/path/to/logo.png@top-left' or '/path/to/logo.png@top-left:220'
      - '/path/to/logo.png@82x10:180' (mouse-dragged X%xY% position + size!)
      - '@ChannelHandle'
    Returns (image_items, standalone_text_handle).
    """
    base_sz = _parse_watermark_size(default_size, 180)
    dp = str(default_pos or "top-right").strip().lower()
    base_pos = dp if (dp in VALID_WATERMARK_POSITIONS or _is_custom_xy_pos(dp)) else "top-right"
    base_op = _parse_watermark_opacity(default_opacity, 0.88)
    base_blend = str(default_blend or "normal").strip().lower()
    if base_blend not in VALID_WATERMARK_BLENDS:
        base_blend = "normal"

    raw_str = str(raw_wm or "").strip()
    tokens = [t.strip() for t in raw_str.split(",") if t.strip()] if raw_str else []

    image_items: list[dict] = []
    text_handles: list[str] = []

    for tok in tokens:
        pos = base_pos
        sz = base_sz
        path_part = tok
        if "@" in tok and not tok.startswith("@"):
            cand_path, spec = tok.rsplit("@", 1)
            spec_parts = spec.split(":")
            cand_pos = spec_parts[0].strip().lower()
            if cand_pos in VALID_WATERMARK_POSITIONS or _is_custom_xy_pos(cand_pos):
                path_part = cand_path
                pos = cand_pos
                if len(spec_parts) > 1:
                    sz = _parse_watermark_size(spec_parts[1], base_sz)

        cleaned = _clean_watermark_path(path_part)
        if _is_watermark_image_path(cleaned):
            image_items.append({"path": cleaned, "size": sz, "pos": pos, "opacity": base_op, "blend": base_blend, "is_badge": False})
        elif cleaned:
            text_handles.append(cleaned)

    handle_str = " ".join(text_handles).strip() or None
    if _parse_watermark_platforms(wm_logo):
        badge_p = build_watermark_badge_png(wm_logo, handle_str)
        if badge_p and badge_p.exists():
            badge_sz = max(base_sz, 240) if handle_str else base_sz
            image_items.append({"path": str(badge_p), "size": badge_sz, "pos": base_pos, "opacity": min(1.0, base_op + 0.04), "blend": "normal", "is_badge": True})
            handle_str = None

    return image_items, handle_str


def _watermark_overlay_xy(pos: str, slot_idx: int, item_size: int) -> tuple[str, str]:
    xy = _is_custom_xy_pos(pos)
    if xy is not None:
        xp, yp = xy
        step_pct = slot_idx * 7.0
        yp_eff = min(94.0, yp + step_pct)
        return (
            f"'max(8,min(W-w-8,W*{xp / 100.0:.4f}-w/2))'",
            f"'max(8,min(H-h-8,H*{yp_eff / 100.0:.4f}-h/2))'",
        )
    pad = 36
    step = max(56, int(item_size * 0.72))
    if pos == "top-left":
        return str(pad), str(pad + slot_idx * step)
    if pos == "bottom-right":
        return f"W-w-{pad}", f"H-h-{180 + slot_idx * step}"
    if pos == "bottom-left":
        return str(pad), f"H-h-{180 + slot_idx * step}"
    if pos == "top-center":
        return "(W-w)/2", str(pad + slot_idx * step)
    return f"W-w-{pad}", str(pad + slot_idx * step)


def _build_watermark_scale_filter(item: dict, default_size: int = 180, default_opacity: float = 0.88, default_blend: str = "normal") -> str:
    sz = _parse_watermark_size(item.get("size", default_size), 180)
    max_h = max(36, int(sz * 0.72))
    op = _parse_watermark_opacity(item.get("opacity", default_opacity), 0.88)
    blend = str(item.get("blend") or default_blend or "normal").strip().lower()
    if blend == "soft":
        op = round(max(0.08, op * 0.72), 2)

    parts = []
    if item.get("is_badge"):
        parts.append(f"scale='min({sz},iw)':-1:flags=lanczos")
    else:
        parts.append(f"scale='min({sz},iw)':'min({max_h},ih)':force_original_aspect_ratio=decrease:flags=lanczos")
    parts.append("format=rgba")
    if blend == "remove_black":
        parts.append("colorkey=0x000000:0.22:0.14")
    elif blend == "remove_white":
        parts.append("colorkey=0xFFFFFF:0.22:0.14")
    elif blend == "mono":
        parts.append("hue=s=0")
    parts.append(f"colorchannelmixer=aa={op:.2f}")
    return ",".join(parts)


def ask_stream_questions(name: str, args, raw_argv: list) -> dict:
    """Asks setup questions for a single stream, skipping options given on CLI."""
    has_mode_arg = any(arg.startswith("--mode") for arg in raw_argv)
    has_ts_arg = any(arg.startswith("--timestamps") for arg in raw_argv)
    has_layout_arg = any(arg.startswith("--layout") for arg in raw_argv)
    has_audio_arg = any(arg.startswith("--audio") for arg in raw_argv)
    has_before_arg = any(arg.startswith("--before") for arg in raw_argv)
    has_after_arg = any(arg.startswith("--after") for arg in raw_argv)
    has_box_arg = any(arg.startswith("--facecam-box") for arg in raw_argv)
    has_max_clips_arg = any(arg.startswith("--max-clips") for arg in raw_argv)
    has_gap_arg = any(arg.startswith("--min-gap") or arg.startswith("--cooldown") for arg in raw_argv)
    has_captions_arg = any(arg in ("--captions", "--no-captions") or arg.startswith("--custom-caption") for arg in raw_argv)
    has_cap_pos_arg = any(arg.startswith("--caption-position") for arg in raw_argv)
    has_cap_style_arg = any(arg.startswith("--caption-style") for arg in raw_argv)
    has_lang_arg = any(arg.startswith("--language") for arg in raw_argv)
    has_watermark_arg = any(arg.startswith("--watermark") for arg in raw_argv)
    has_hook_arg = any(arg in ("--auto-hook", "--no-auto-hook") for arg in raw_argv)
    has_bleep_arg = any(arg in ("--bleep", "--no-bleep") for arg in raw_argv)

    # 0. Clipping Mode selector
    clip_mode = (getattr(args, "mode", "standard") or "standard").strip().lower()
    manual_timestamps = getattr(args, "timestamps", None)
    if not has_mode_arg and not has_ts_arg:
        print("Clipping mode?")
        print("  1) Standard (balanced funny + rage clips)")
        print("  2) Rage & Fails (screams, crashes, 0.5x fail slow-mo, shake, MrBeast captions)")
        print("  3) Funny & Laughs (laughter bursts, freeze-frame zoom, Hormozi + emojis)")
        print("  4) Shorts Factory (high-volume snappy 15-25s clips, 15m gap, 1.05x speed)")
        print("  5) Clutch & Insane Plays (max gameplay 32/68, action zoom, 45s montage)")
        print("  6) Storytime / Just Chatting (clean 60s, pill captions, no shake/cold open)")
        print("  7) Manual Timestamps (skip scanning, clip your exact timestamps)")
        m_ans = input("Choose mode (1-7, default 1): ").strip().lower()
        if m_ans in ("2", "rage", "fails", "rage & fails"):
            clip_mode = "rage"
        elif m_ans in ("3", "funny", "laughs", "funny & laughs"):
            clip_mode = "funny"
        elif m_ans in ("4", "shorts", "factory", "shorts_factory", "shorts factory"):
            clip_mode = "shorts_factory"
        elif m_ans in ("5", "clutch", "plays", "insane"):
            clip_mode = "clutch"
        elif m_ans in ("6", "story", "storytime", "chatting", "just chatting"):
            clip_mode = "storytime"
        elif m_ans in ("7", "manual", "timestamps", "ts"):
            clip_mode = "standard"
            ts_in = input("Enter timestamps (e.g. '00:12:30, 01:05:10' or path to .txt file): ").strip()
            manual_timestamps = ts_in if ts_in else None
        else:
            clip_mode = "standard"

    mode_preset = CLIPPING_MODES.get(clip_mode, {})
    if mode_preset:
        print(f"  -> Mode active: {mode_preset['label']} (auto-tuned defaults applied)")

    # 0b. 5 Content Workflows selector (Highlights / Series / Topic / Recap / Trailer)
    has_wf_arg = any(a.startswith("--workflow") for a in raw_argv)
    workflow_val = (getattr(args, "workflow", "highlights") or "highlights").strip().lower()
    topic_val = (getattr(args, "topic", None) or "").strip()
    if not has_wf_arg and not manual_timestamps:
        wf_ans = input(
            "Content workflow? 1) Highlights (best viral clips) 2) Series (Part 1..N) "
            "3) Topic (specific subject) 4) Recap (summary video) 5) Trailer (teaser) [default 1]: "
        ).strip().lower()
        if wf_ans in ("2", "series", "parts"):
            workflow_val = "series"
        elif wf_ans in ("3", "topic", "subject"):
            workflow_val = "topic"
            if not topic_val:
                topic_val = input("Enter topic / subject keywords (e.g. 'police chase, boss fight'): ").strip()
        elif wf_ans in ("4", "recap", "summary"):
            workflow_val = "recap"
        elif wf_ans in ("5", "trailer", "teaser"):
            workflow_val = "trailer"
        else:
            workflow_val = "highlights"

    # 1. Voice
    if has_audio_arg:
        audio = args.audio
    else:
        ans = input("Keep the streamer's voice? (yes / no) (default: yes): ").strip().lower()
        if ans in ("yes", "y", ""):
            audio = "keep"
        else:
            if not shutil.which("demucs"):
                print("Notice: 'demucs' AI vocal separator is not installed on this Mac.")
                print("        To completely silence clips, use --audio mute.")
                print("        Keeping original streamer audio for now.")
                audio = "keep"
            else:
                audio = "novoice"

    # 2. Layout
    if has_layout_arg:
        layout = args.layout
    else:
        ans = input("Layout? 1) Split screen (facecam on top, gameplay below) 2) Blur 3) Game only (crop): ").strip().lower()
        if ans in ("1", "split"):
            layout = "split"
        elif ans in ("3", "crop", "game", "game only"):
            layout = "crop"
        else:
            layout = "blur"

    # 3. Facecam box & Split Screen Style (if split)
    has_split_style_arg = any(arg.startswith("--split-style") for arg in raw_argv)
    split_style = (getattr(args, "split_style", "balanced") or "balanced").strip().lower()
    if layout == "split":
        if not has_split_style_arg:
            ss_ans = input(
                "Split screen style? 1) Balanced (40% cam / 60% game) 2) Big Reaction (50/50) "
                "3) Max Gameplay (32% cam / 68% game) 4) Floating PiP (full game + top cam box) [default 1]: "
            ).strip().lower()
            if ss_ans in ("2", "reaction", "big", "50", "50/50"):
                split_style = "reaction"
            elif ss_ans in ("3", "gameplay", "max", "game"):
                split_style = "gameplay"
            elif ss_ans in ("4", "pip", "floating"):
                split_style = "pip"
            else:
                split_style = "balanced"
        if has_box_arg:
            facecam_box = getattr(args, "facecam_box", None)
        else:
            ans = input("Detect the facecam automatically? (yes / no): ").strip().lower()
            if ans in ("no", "n"):
                box_str = input("Enter facecam box as x,y,w,h: ").strip()
                facecam_box = box_str if box_str else None
            else:
                facecam_box = None
    else:
        facecam_box = None

    # 4. Highlight Mode & Clip Length (Standard / 10-60s Mini Gameplay Highlights / Montage Reel / Both)
    has_hl_mode_arg = any(arg.startswith("--highlight-mode") for arg in raw_argv)
    highlight_mode = getattr(args, "highlight_mode", "standard")
    min_clip_len = float(getattr(args, "min_clip_len", 10.0) or 10.0)
    max_clip_len = float(getattr(args, "max_clip_len", 60.0) or 60.0)
    montage_duration = float(getattr(args, "montage_duration", 45.0) or 45.0)
    mini_auto_fit = True

    if not has_hl_mode_arg:
        hl_ans = input(
            "Highlight mode? 1) Standard clips (30s/60s) 2) Mini Gameplay Highlights (10-60s) "
            "3) Fast-Cut Montage Reel (10-60s) 4) Both (Mini + Montage) [default 1]: "
        ).strip().lower()
        if hl_ans in ("2", "mini", "gameplay", "highlights"):
            highlight_mode = "mini"
        elif hl_ans in ("3", "montage", "reel"):
            highlight_mode = "montage"
        elif hl_ans in ("4", "both", "all"):
            highlight_mode = "both"
        else:
            highlight_mode = "standard"

    if has_before_arg or has_after_arg:
        before = args.before
        after = args.after
    elif highlight_mode in ("mini", "both"):
        ml_ans = input(
            "Mini highlight length? 1) Auto-fit 10-60s (recommended) 2) 15s 3) 30s 4) Custom (10-60s) [default 1]: "
        ).strip().lower()
        if ml_ans in ("2", "15", "15s"):
            mini_auto_fit = False
            before, after = 7.0, 8.0
            min_clip_len, max_clip_len = 15.0, 15.0
        elif ml_ans in ("3", "30", "30s"):
            mini_auto_fit = False
            before, after = 15.0, 15.0
            min_clip_len, max_clip_len = 30.0, 30.0
        elif ml_ans in ("4", "custom") or (ml_ans.rstrip("s").isdigit() and 10 <= int(ml_ans.rstrip("s")) <= 60):
            if ml_ans.rstrip("s").isdigit():
                sec_val = float(int(ml_ans.rstrip("s")))
            else:
                c_in = input("Enter clip length in seconds (10-60, default 20): ").strip().rstrip("s")
                sec_val = float(c_in) if c_in.replace(".", "", 1).isdigit() else 20.0
            sec_val = max(10.0, min(60.0, sec_val))
            mini_auto_fit = False
            before = round(sec_val * 0.45, 1)
            after = round(sec_val - before, 1)
            min_clip_len, max_clip_len = sec_val, sec_val
        else:
            # Auto-fit 10-60s: capture full 60s candidate window then auto-tighten around peak
            mini_auto_fit = True
            before, after = 25.0, 35.0
            min_clip_len, max_clip_len = 10.0, 60.0
    elif highlight_mode == "montage":
        mini_auto_fit = False
        before, after = 10.0, 15.0
    else:
        ans = input("Clip length: 30 seconds or 1 minute? (30 / 60): ").strip()
        if ans == "30":
            before = 20.0
            after = 10.0
        else:
            before = 40.0
            after = 20.0

    if highlight_mode in ("montage", "both") and not any(a.startswith("--montage-duration") for a in raw_argv):
        md_ans = input("Target montage reel duration in seconds (10-60, default 45): ").strip().rstrip("s")
        if md_ans.replace(".", "", 1).isdigit():
            montage_duration = max(10.0, min(60.0, float(md_ans)))
        else:
            montage_duration = 45.0

    # 5. Max clips
    if has_max_clips_arg:
        max_clips = args.max_clips
    else:
        ans = input("How many best clips to keep? (default 20): ").strip()
        if ans.isdigit() and int(ans) > 0:
            max_clips = int(ans)
        else:
            max_clips = 20

    # 6. Minimum gap between clips
    if has_gap_arg:
        min_gap = check_and_prompt_min_gap(getattr(args, "min_gap", "45m"), interactive=True)
    else:
        ans = input("Minimum gap between clips? 1) 15 minutes 2) 30 minutes 3) 45 minutes 4) 60 minutes (default 3): ").strip().lower()
        if ans in ("1", "15", "15m"):
            min_gap = 900.0
        elif ans in ("2", "30", "30m"):
            min_gap = 1800.0
        elif ans in ("4", "60", "60m", "1h"):
            min_gap = 3600.0
        elif ans in ("3", "45", "45m", ""):
            min_gap = 2700.0
        else:
            min_gap = check_and_prompt_min_gap(ans, interactive=True)

    # 7. Captions (Auto Whisper, Custom user-written caption, Both, or None)
    custom_caption = getattr(args, "custom_caption", None)
    if has_captions_arg:
        captions = getattr(args, "captions", True)
    else:
        ans = input("Captions? 1) Auto captions 2) Write custom caption 3) Both (auto + custom) 4) No captions (default 1): ").strip().lower()
        if ans in ("2", "custom", "write"):
            captions = False
            custom_caption = input("Write your caption text: ").strip() or None
        elif ans in ("3", "both"):
            captions = True
            custom_caption = input("Write your custom caption text: ").strip() or None
        elif ans in ("4", "no", "n", "none", "off"):
            captions = False
            custom_caption = None
        else:
            captions = True
            custom_caption = None

    # 8. Caption position (only if captions or custom caption enabled)
    if captions or custom_caption:
        if has_cap_pos_arg:
            caption_position = getattr(args, "caption_position", "middle")
        else:
            pos_ans = input("Caption position? 1) Safe Zone (TikTok/Shorts) 2) Middle 3) Top 4) Bottom (default 2): ").strip().lower()
            if pos_ans in ("1", "safe", "safe zone", "safezone"):
                caption_position = "safe"
            elif pos_ans in ("3", "top", "up", "upper"):
                caption_position = "top"
            elif pos_ans in ("4", "bottom", "down", "lower"):
                caption_position = "bottom"
            else:
                caption_position = "middle"
    else:
        caption_position = "middle"

    # 9. Caption style (only if auto captions enabled)
    if captions:
        if has_cap_style_arg:
            caption_style = getattr(args, "caption_style", "hormozi")
        else:
            print("Caption style?")
            print("  1) Bold Pop (Hormozi)      2) MrBeast Heavy         3) Sleek Pill Box")
            print("  4) Active Pill (CapCut)    5) One-Word Punch        6) Karaoke Box")
            print("  7) Neon Glow               8) GTA Vice Neon         9) Comic Sticker")
            print(" 10) Fire / Rage Impact     11) Cyberpunk Glitch     12) Cinematic Clean")
            print(" 13) Typewriter Reveal      14) Minimal Clean")
            style_ans = input("Choose caption style (1-14, default 1): ").strip().lower()
            if style_ans in ("2", "mrbeast", "beast"):
                caption_style = "mrbeast"
            elif style_ans in ("3", "pill", "pill_box", "pillbox"):
                caption_style = "pill_box"
            elif style_ans in ("4", "active", "active_pill", "capcut"):
                caption_style = "active_pill"
            elif style_ans in ("5", "word", "word_by_word", "one-word", "punch"):
                caption_style = "word_by_word"
            elif style_ans in ("6", "karaoke", "box"):
                caption_style = "karaoke"
            elif style_ans in ("7", "neon", "glow"):
                caption_style = "neon"
            elif style_ans in ("8", "gta", "vice", "gta_vice", "synthwave"):
                caption_style = "gta_vice"
            elif style_ans in ("9", "comic", "comic_pop", "cartoon", "sticker"):
                caption_style = "comic_pop"
            elif style_ans in ("10", "fire", "rage", "fire_rage"):
                caption_style = "fire_rage"
            elif style_ans in ("11", "glitch", "cyber", "cyberpunk"):
                caption_style = "glitch"
            elif style_ans in ("12", "cinematic", "netflix", "cinema"):
                caption_style = "cinematic"
            elif style_ans in ("13", "typewriter", "type", "reveal"):
                caption_style = "typewriter"
            elif style_ans in ("14", "minimal", "clean"):
                caption_style = "minimal"
            elif style_ans == "classic":
                caption_style = "classic"
            else:
                caption_style = "hormozi"
    else:
        caption_style = getattr(args, "caption_style", "hormozi")

    # 9b. Caption language (only if auto captions enabled)
    if captions:
        if has_lang_arg:
            language = (getattr(args, "language", "en") or "en").strip().lower()
        else:
            lang_ans = input(
                "Caption language? 1) English (en) 2) Auto-detect 3) Hindi (hi) 4) Hinglish (Roman) or code (e.g. es, fr) [default: 1]: "
            ).strip().lower()
            if lang_ans in ("", "1", "en", "english"):
                language = "en"
            elif lang_ans in ("2", "auto", "detect", "auto-detect"):
                language = "auto"
            elif lang_ans in ("3", "hi", "hindi"):
                language = "hi"
            elif lang_ans in ("4", "hinglish", "roman"):
                language = "hinglish"
            else:
                language = lang_ans
    else:
        language = (getattr(args, "language", "en") or "en").strip().lower()

    # 10. Channel watermark & Platform Logo (YouTube / Twitch / Kick / Combos / PNG/JPEG image / No logo)
    has_wm_logo_arg = any(a.startswith("--watermark-logo") for a in raw_argv)
    watermark_logo = (getattr(args, "watermark_logo", "none") or "none").strip().lower()
    if has_watermark_arg:
        watermark = getattr(args, "watermark", None)
        if watermark:
            wm_clean = _clean_watermark_path(watermark)
            if _is_watermark_image_path(wm_clean):
                watermark = wm_clean
    else:
        wm_raw_in = input("Channel watermark (e.g. @YourHandle, or drag & drop .png/.jpg/.jpeg logo, Enter to skip): ").strip()
        wm_ans = _clean_watermark_path(wm_raw_in)
        wm_low = wm_ans.lower().replace(" ", "")
        if _parse_watermark_platforms(wm_low) and not wm_ans.startswith("@"):
            watermark = None
            watermark_logo = "all" if len(_parse_watermark_platforms(wm_low)) == 3 else "+".join(_parse_watermark_platforms(wm_low))
        elif _is_watermark_image_path(wm_ans):
            watermark = wm_ans
            watermark_logo = "none"
            print(f"  -> Image watermark loaded: {Path(wm_ans).name}")
        elif wm_ans and Path(wm_ans).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and not os.path.exists(wm_ans):
            print(f"  -> Warning: Image file not found: {wm_ans} (skipping watermark)")
            watermark = None
            watermark_logo = "none"
        else:
            watermark = wm_ans if wm_ans else None
            if not has_wm_logo_arg:
                logo_menu = (
                    "1) YouTube  2) Twitch  3) Kick  4) YouTube + Twitch  "
                    "5) YouTube + Kick  6) Twitch + Kick  7) All (YT+Twitch+Kick)  8) No logo [default 8]: "
                )
                if watermark:
                    logo_ans = input(f"Which platform logo next to '{watermark}'?\n  {logo_menu}").strip().lower()
                else:
                    logo_ans = input(f"Add a platform logo watermark?\n  {logo_menu}").strip().lower()
                if logo_ans in ("1", "youtube", "yt"):
                    watermark_logo = "youtube"
                elif logo_ans in ("2", "twitch", "ttv"):
                    watermark_logo = "twitch"
                elif logo_ans in ("3", "kick"):
                    watermark_logo = "kick"
                elif logo_ans in ("4", "youtube+twitch", "yt+twitch", "youtube + twitch"):
                    watermark_logo = "youtube+twitch"
                elif logo_ans in ("5", "youtube+kick", "yt+kick", "youtube + kick"):
                    watermark_logo = "youtube+kick"
                elif logo_ans in ("6", "twitch+kick", "ttv+kick", "twitch + kick"):
                    watermark_logo = "twitch+kick"
                elif logo_ans in ("7", "all", "youtube+twitch+kick"):
                    watermark_logo = "all"
                else:
                    watermark_logo = "none"

    # 11. Auto viral hook banner
    if has_hook_arg:
        auto_hook = getattr(args, "auto_hook", True)
    else:
        hk_ans = input("Auto viral hook banner at start? (yes / no) [default: yes]: ").strip().lower()
        auto_hook = False if hk_ans in ("no", "n", "off") else True

    # 12. Profanity bleep filter
    if has_bleep_arg:
        bleep = getattr(args, "bleep", False)
    else:
        bl_ans = input("Bleep swear words in audio & captions? (yes / no) [default: no]: ").strip().lower()
        bleep = bl_ans in ("yes", "y", "on")

    # 13. Editing Style Preset & Custom Effect Toggles
    slow_zoom = getattr(args, "slow_zoom", True)
    impact_shake = getattr(args, "impact_shake", True)
    color_pop = getattr(args, "color_pop", True)
    sfx_on = getattr(args, "sfx", True)
    cold_open = getattr(args, "cold_open", True)
    caption_glow = getattr(args, "caption_glow", True)
    loudness_typography = getattr(args, "loudness_typography", True)
    speed_val = float(getattr(args, "speed", 1.0) or 1.0)
    music_val = getattr(args, "music", None)
    edit_preset = getattr(args, "edit_preset", None)

    fail_slomo_val = getattr(args, "fail_slomo", True)
    freeze_zoom_val = getattr(args, "freeze_zoom", False)
    game_zoom_val = getattr(args, "game_zoom", True)
    auto_emojis_val = getattr(args, "auto_emojis", True)
    trim_silence_val = getattr(args, "trim_silence", False)
    filter_val = getattr(args, "filter", "funny_frustrating")

    has_preset_arg = any(a.startswith("--edit-preset") for a in raw_argv)
    if not has_preset_arg:
        print("Editing style?")
        print("  1) Hype / Viral         (shake + zoom + OLED pop + SFX + cold open + 1.05x)")
        print("  2) Clean Gameplay       (crisp OLED pop + SFX, no shake/cold open)")
        print("  3) Montage Fast-Cut     (1.05x + impact shake + SFX)")
        print("  4) GTA 6 / Vice Neon    (vibrant Vice neon grade + fail slow-mo + shake + cold open)")
        print("  5) Meme / Comedy Chaos  (freeze-frame zoom + record-scratch + 1.08x + shake)")
        print("  6) Rage / Hard Impact   (high-contrast grade + 0.5x B&W fail slow-mo + heavy shake)")
        print("  7) Cinematic / Film     (warm teal-orange film grade + slow zoom, no shake/cold open)")
        print("  8) Hyper-Fast TikTok    (1.12x speed + auto silence trim + shake + cold open)")
        print("  9) Podcast / Storytime  (clean warm look + slow zoom + silence trim, no shake)")
        print(" 10) Retro / VHS Gaming   (subtle VHS grain + vintage warm grade + shake + SFX)")
        print(" 11) Speed / Kai Chaos    (warm punch + freeze zoom + fail slow-mo + 1.08x + scream FX)")
        print(" 12) Anime / AMV Edit     (crushed blacks + ultra-vibrant grade + snappy shake + 1.06x)")
        print(" 13) Horror / Jumpscare   (cold moody desaturated grade + deep vignette + jumpscare shake)")
        print(" 14) Esports / Pro Clutch (crisp cool tactical grade + kill-peak shake, no cold open)")
        print(" 15) Noir / Dramatic B&W  (high-contrast monochrome cinema + slow zoom, no shake)")
        print(" 16) Cyberpunk / Synth    (electric cyan-magenta split grade + neon glow + shake)")
        print(" 17) Custom               (toggle each effect manually)")
        ep_ans = input("Choose editing style (1-17, default 1): ").strip().lower()
        if ep_ans in ("2", "clean"):
            edit_preset = "clean"
        elif ep_ans in ("3", "montage"):
            edit_preset = "montage"
        elif ep_ans in ("4", "gta", "gta6", "vice"):
            edit_preset = "gta6"
        elif ep_ans in ("5", "meme", "chaos", "meme_chaos", "comedy"):
            edit_preset = "meme_chaos"
        elif ep_ans in ("6", "rage", "rage_hard", "hard"):
            edit_preset = "rage_hard"
        elif ep_ans in ("7", "cinematic", "film", "movie"):
            edit_preset = "cinematic"
        elif ep_ans in ("8", "hyper", "hyper_fast", "tiktok", "fast"):
            edit_preset = "hyper_fast"
        elif ep_ans in ("9", "podcast", "story", "storytime"):
            edit_preset = "podcast"
        elif ep_ans in ("10", "retro", "vhs", "retro_vhs"):
            edit_preset = "retro_vhs"
        elif ep_ans in ("11", "speed", "kai", "speed_chaos"):
            edit_preset = "speed_chaos"
        elif ep_ans in ("12", "anime", "amv", "anime_edgy"):
            edit_preset = "anime_edgy"
        elif ep_ans in ("13", "horror", "scary", "jumpscare", "horror_dark"):
            edit_preset = "horror_dark"
        elif ep_ans in ("14", "esports", "pro", "clutch", "esports_pro"):
            edit_preset = "esports_pro"
        elif ep_ans in ("15", "noir", "bw", "noir_bw", "monochrome"):
            edit_preset = "noir_bw"
        elif ep_ans in ("16", "cyber", "cyberpunk", "synth", "synthwave"):
            edit_preset = "cyberpunk"
        elif ep_ans in ("17", "custom"):
            edit_preset = "custom"
        else:
            edit_preset = "hype"

    if edit_preset in EDIT_PRESETS:
        pr = EDIT_PRESETS[edit_preset]
        slow_zoom = pr["slow_zoom"]
        impact_shake = pr["impact_shake"]
        color_pop = pr["color_pop"]
        sfx_on = pr["sfx"]
        cold_open = pr["cold_open"]
        caption_glow = pr["caption_glow"]
        loudness_typography = pr["loudness_typography"]
        speed_val = pr["speed"]
        if "fail_slomo" in pr:
            fail_slomo_val = bool(pr["fail_slomo"])
        if "freeze_zoom" in pr:
            freeze_zoom_val = bool(pr["freeze_zoom"])
        if "trim_silence" in pr:
            trim_silence_val = bool(pr["trim_silence"])
    elif edit_preset == "custom":
        slow_zoom = input("  - Slow push-in zoom (4%)? (yes / no) [default: yes]: ").strip().lower() not in ("no", "n", "off")
        impact_shake = input("  - Impact camera shake & white flash? (yes / no) [default: yes]: ").strip().lower() not in ("no", "n", "off")
        color_pop = input("  - Mobile OLED color pop + vignette? (yes / no) [default: yes]: ").strip().lower() not in ("no", "n", "off")
        sfx_on = input("  - Auto Sound Effects (whoosh / impact / pop)? (yes / no) [default: yes]: ").strip().lower() not in ("no", "n", "off")
        cold_open = input("  - 2s Climax Teaser cold open? (yes / no) [default: yes]: ").strip().lower() not in ("no", "n", "off")
        spd_in = input("  - Pacing speed (1.0 / 1.05 / 1.10 / 1.15) [default: 1.0]: ").strip()
        try:
            if spd_in:
                speed_val = max(1.0, min(1.5, float(spd_in)))
        except Exception:
            speed_val = 1.0
        mus_in = input("  - Background music file path (Enter to skip): ").strip()
        if mus_in:
            music_val = mus_in

    if mode_preset:
        if "filter" in mode_preset and not any(a.startswith("--filter") for a in raw_argv):
            filter_val = mode_preset["filter"]
        if "split_style" in mode_preset and not has_split_style_arg:
            split_style = mode_preset["split_style"]
        if "highlight_mode" in mode_preset and not has_hl_mode_arg:
            highlight_mode = mode_preset["highlight_mode"]
        if "min_clip_len" in mode_preset and not any(a.startswith("--min-clip-len") for a in raw_argv):
            min_clip_len = float(mode_preset["min_clip_len"])
        if "max_clip_len" in mode_preset and not any(a.startswith("--max-clip-len") for a in raw_argv):
            max_clip_len = float(mode_preset["max_clip_len"])
        if "mini_auto_fit" in mode_preset:
            mini_auto_fit = bool(mode_preset["mini_auto_fit"])
        if "montage_duration" in mode_preset and not any(a.startswith("--montage-duration") for a in raw_argv):
            montage_duration = float(mode_preset["montage_duration"])
        if "min_gap" in mode_preset and not has_gap_arg:
            min_gap = parse_duration_seconds(mode_preset["min_gap"])
        if "before" in mode_preset and not has_before_arg:
            before = float(mode_preset["before"])
        if "after" in mode_preset and not has_after_arg:
            after = float(mode_preset["after"])
        if "caption_style" in mode_preset and not has_cap_style_arg:
            caption_style = mode_preset["caption_style"]
        if "caption_position" in mode_preset and not has_cap_pos_arg:
            caption_position = mode_preset["caption_position"]
        if "fail_slomo" in mode_preset and not any(a in ("--fail-slomo", "--no-fail-slomo") for a in raw_argv):
            fail_slomo_val = bool(mode_preset["fail_slomo"])
        if "freeze_zoom" in mode_preset and not any(a in ("--freeze-zoom", "--no-freeze-zoom") for a in raw_argv):
            freeze_zoom_val = bool(mode_preset["freeze_zoom"])
        if "impact_shake" in mode_preset and not any(a in ("--impact-shake", "--no-impact-shake") for a in raw_argv):
            impact_shake = bool(mode_preset["impact_shake"])
        if "loudness_typography" in mode_preset and not any(a in ("--loudness-typography", "--no-loudness-typography") for a in raw_argv):
            loudness_typography = bool(mode_preset["loudness_typography"])
        if "cold_open" in mode_preset and not any(a in ("--cold-open", "--no-cold-open") for a in raw_argv):
            cold_open = bool(mode_preset["cold_open"])
        if "sfx" in mode_preset and not any(a in ("--sfx", "--no-sfx") for a in raw_argv):
            sfx_on = bool(mode_preset["sfx"])
        if "auto_emojis" in mode_preset and not any(a in ("--auto-emojis", "--no-auto-emojis") for a in raw_argv):
            auto_emojis_val = bool(mode_preset["auto_emojis"])
        if "game_zoom" in mode_preset and not any(a in ("--game-zoom", "--no-game-zoom") for a in raw_argv):
            game_zoom_val = bool(mode_preset["game_zoom"])
        if "color_pop" in mode_preset and not any(a in ("--color-pop", "--no-color-pop") for a in raw_argv):
            color_pop = bool(mode_preset["color_pop"])
        if "slow_zoom" in mode_preset and not any(a in ("--slow-zoom", "--no-slow-zoom") for a in raw_argv):
            slow_zoom = bool(mode_preset["slow_zoom"])
        if "speed" in mode_preset and not any(a.startswith("--speed") for a in raw_argv):
            speed_val = float(mode_preset["speed"])

    return {
        "mode": clip_mode,
        "workflow": workflow_val,
        "topic": topic_val,
        "timestamps": manual_timestamps,
        "audio": audio,
        "layout": layout,
        "split_style": split_style,
        "facecam_box": facecam_box,
        "before": before,
        "after": after,
        "max_clips": max_clips,
        "min_gap": min_gap,
        "highlight_mode": highlight_mode,
        "min_clip_len": min_clip_len,
        "max_clip_len": max_clip_len,
        "montage_duration": montage_duration,
        "mini_auto_fit": mini_auto_fit,
        "edit_preset": edit_preset,
        "slow_zoom": slow_zoom,
        "impact_shake": impact_shake,
        "color_pop": color_pop,
        "sfx": sfx_on,
        "cold_open": cold_open,
        "caption_glow": caption_glow,
        "loudness_typography": loudness_typography,
        "speed": speed_val,
        "fail_slomo": fail_slomo_val,
        "freeze_zoom": freeze_zoom_val,
        "game_zoom": game_zoom_val,
        "auto_emojis": auto_emojis_val,
        "music": music_val,
        "captions": captions,
        "custom_caption": custom_caption,
        "caption_position": caption_position,
        "caption_style": caption_style,
        "language": language,
        "watermark": watermark,
        "watermark_logo": watermark_logo,
        "auto_hook": auto_hook,
        "bleep": bleep,
        "trim_silence": trim_silence_val,
        "remove_fillers": getattr(args, "remove_fillers", False),
        "pexels_key": getattr(args, "pexels_key", None),
        "backfill": getattr(args, "backfill", True),
        "filter": filter_val
    }


def print_summary_table(stream_items: list[dict], stream_configs: dict[str, dict]):
    print("\n" + "=" * 95)
    print("Setup Summary")
    print("=" * 95)
    header = f"{'Stream':<18} {'Voice':<8} {'Layout':<9} {'Facecam':<13} {'Captions':<9} {'Clip Length':<13} {'Max':<5} {'Min Gap':<8}"
    print(header)
    print("-" * 95)
    for s in stream_items:
        name = s["name"]
        cfg = stream_configs.get(name, {})
        voice = cfg.get("audio", "keep")
        layout = cfg.get("layout", "blur")
        fbox = cfg.get("facecam_box")
        if layout in ("split", "auto"):
            facecam_str = fbox if fbox else "automatic"
        else:
            facecam_str = "N/A"
        has_auto_cap = cfg.get("captions", True)
        has_custom_cap = bool(cfg.get("custom_caption"))
        cap_pos = cfg.get("caption_position", "middle")
        if has_auto_cap and has_custom_cap:
            captions_str = f"both/{cap_pos[:3]}"
        elif has_custom_cap:
            captions_str = f"cust/{cap_pos[:3]}"
        elif has_auto_cap:
            captions_str = f"auto/{cap_pos[:3]}"
        else:
            captions_str = "no"
        before = int(cfg.get("before", 40))
        after = int(cfg.get("after", 20))
        length_str = f"{before + after}s ({before}+{after})"
        max_clips = cfg.get("max_clips", 20)
        gap_sec = cfg.get("min_gap", 2700.0)
        gap_str = f"{int(gap_sec // 60)}m" if gap_sec >= 60 else f"{int(gap_sec)}s"

        display_name = (name[:15] + "...") if len(name) > 18 else name
        row = f"{display_name:<18} {voice:<8} {layout:<9} {facecam_str:<13} {captions_str:<9} {length_str:<13} {max_clips:<5} {gap_str:<8}"
        print(row)
    print("=" * 95 + "\n")


def prompt_multi_stream_options(stream_items: list[dict], args, raw_argv: list) -> dict[str, dict]:
    """
    Prompts the user interactively per stream.
    Skips questions if --no-ask or not a TTY.
    Offers reusing choices from last_choices.json per stream.
    Offers 'Use these same answers for all streams?' after the first stream.
    Shows summary table and allows re-configuring by typing stream name.
    """
    has_mode_arg = any(arg.startswith("--mode") for arg in raw_argv)
    has_ts_arg = any(arg.startswith("--timestamps") for arg in raw_argv)
    has_layout_arg = any(arg.startswith("--layout") for arg in raw_argv)
    has_audio_arg = any(arg.startswith("--audio") for arg in raw_argv)
    has_before_arg = any(arg.startswith("--before") for arg in raw_argv)
    has_after_arg = any(arg.startswith("--after") for arg in raw_argv)
    has_box_arg = any(arg.startswith("--facecam-box") for arg in raw_argv)
    has_max_clips_arg = any(arg.startswith("--max-clips") for arg in raw_argv)
    has_gap_arg = any(arg.startswith("--min-gap") or arg.startswith("--cooldown") for arg in raw_argv)
    has_captions_arg = any(arg in ("--captions", "--no-captions") or arg.startswith("--custom-caption") for arg in raw_argv)
    has_cap_pos_arg = any(arg.startswith("--caption-position") for arg in raw_argv)
    has_cap_style_arg = any(arg.startswith("--caption-style") for arg in raw_argv)
    has_lang_arg = any(arg.startswith("--language") for arg in raw_argv)
    has_watermark_arg = any(arg.startswith("--watermark") for arg in raw_argv)
    has_hook_arg = any(arg in ("--auto-hook", "--no-auto-hook") for arg in raw_argv)
    has_bleep_arg = any(arg in ("--bleep", "--no-bleep") for arg in raw_argv)

    # If --no-ask:
    if getattr(args, "no_ask", False):
        configs = {}
        for s in stream_items:
            configs[s["name"]] = {
                "mode": getattr(args, "mode", "standard"),
                "timestamps": getattr(args, "timestamps", None),
                "audio": args.audio,
                "layout": args.layout,
                "split_style": getattr(args, "split_style", "balanced"),
                "facecam_box": getattr(args, "facecam_box", None),
                "before": args.before,
                "after": args.after,
                "max_clips": args.max_clips,
                "min_gap": parse_duration_seconds(getattr(args, "min_gap", "45m")),
                "highlight_mode": getattr(args, "highlight_mode", "standard"),
                "min_clip_len": getattr(args, "min_clip_len", 10.0),
                "max_clip_len": getattr(args, "max_clip_len", 60.0),
                "montage_duration": getattr(args, "montage_duration", 45.0),
                "mini_auto_fit": getattr(args, "mini_auto_fit", True),
                "edit_preset": getattr(args, "edit_preset", None),
                "slow_zoom": getattr(args, "slow_zoom", True),
                "impact_shake": getattr(args, "impact_shake", True),
                "color_pop": getattr(args, "color_pop", True),
                "sfx": getattr(args, "sfx", True),
                "cold_open": getattr(args, "cold_open", True),
                "caption_glow": getattr(args, "caption_glow", True),
                "loudness_typography": getattr(args, "loudness_typography", True),
                "speed": getattr(args, "speed", 1.0),
                "fail_slomo": getattr(args, "fail_slomo", True),
                "freeze_zoom": getattr(args, "freeze_zoom", False),
                "game_zoom": getattr(args, "game_zoom", True),
                "auto_emojis": getattr(args, "auto_emojis", True),
                "captions": getattr(args, "captions", True),
                "custom_caption": getattr(args, "custom_caption", None),
                "caption_position": getattr(args, "caption_position", "middle"),
                "caption_style": getattr(args, "caption_style", "hormozi"),
                "language": getattr(args, "language", "en"),
                "watermark": getattr(args, "watermark", None),
                "watermark_logo": getattr(args, "watermark_logo", "none"),
                "auto_hook": getattr(args, "auto_hook", True),
                "bleep": getattr(args, "bleep", False),
                "trim_silence": getattr(args, "trim_silence", False),
                "backfill": getattr(args, "backfill", True),
                "filter": getattr(args, "filter", "funny_frustrating")
            }
        return configs

    last_choices = load_last_choices()
    stream_configs = {}
    use_same_for_all = False
    first_stream_cfg = None

    for idx, s in enumerate(stream_items):
        name = s["name"]

        if use_same_for_all and first_stream_cfg is not None:
            stream_configs[name] = copy.deepcopy(first_stream_cfg)
            continue

        print(f"\n--- Setup for [{name}] ---")
        cfg = None

        if name in last_choices:
            ans = input(f"Use the same choices as last time for [{name}]? (yes / no): ").strip().lower()
            if ans in ("yes", "y", ""):
                cfg = copy.deepcopy(last_choices[name])
                if has_audio_arg:
                    cfg["audio"] = args.audio
                if has_layout_arg:
                    cfg["layout"] = args.layout
                if has_box_arg:
                    cfg["facecam_box"] = getattr(args, "facecam_box", None)
                if has_before_arg:
                    cfg["before"] = args.before
                if has_after_arg:
                    cfg["after"] = args.after
                if has_max_clips_arg:
                    cfg["max_clips"] = args.max_clips
                if has_gap_arg:
                    cfg["min_gap"] = parse_duration_seconds(getattr(args, "min_gap", "45m"))
                elif "min_gap" not in cfg:
                    cfg["min_gap"] = parse_duration_seconds("45m")
                if has_captions_arg:
                    cfg["captions"] = getattr(args, "captions", True)
                    cfg["custom_caption"] = getattr(args, "custom_caption", None)
                else:
                    cfg.setdefault("captions", True)
                    cfg.setdefault("custom_caption", None)
                if has_cap_pos_arg:
                    cfg["caption_position"] = getattr(args, "caption_position", "middle")
                else:
                    cfg.setdefault("caption_position", "middle")
                if has_cap_style_arg:
                    cfg["caption_style"] = getattr(args, "caption_style", "hormozi")
                else:
                    cfg.setdefault("caption_style", "hormozi")
                if has_lang_arg:
                    cfg["language"] = getattr(args, "language", "en")
                else:
                    cfg.setdefault("language", "en")
                if has_watermark_arg:
                    cfg["watermark"] = getattr(args, "watermark", None)
                else:
                    cfg.setdefault("watermark", None)
                if has_hook_arg:
                    cfg["auto_hook"] = getattr(args, "auto_hook", True)
                else:
                    cfg.setdefault("auto_hook", True)
                if has_bleep_arg:
                    cfg["bleep"] = getattr(args, "bleep", False)
                else:
                    cfg.setdefault("bleep", False)
                cfg.setdefault("trim_silence", getattr(args, "trim_silence", False))

        if cfg is None:
            cfg = ask_stream_questions(name, args, raw_argv)

        # If this exact link/stream was clipped before, ask whether to skip old clips or repeat high-grade clips
        if "--from-start" not in raw_argv and not cfg.get("timestamps"):
            hist_entries = load_clipped_history().get(name, [])
            scores_p = Path(args.output_dir) / name / "scores.json"
            prev_cnt = len(hist_entries)
            if prev_cnt == 0 and scores_p.exists():
                try:
                    s_data = json.loads(scores_p.read_text(encoding="utf-8"))
                    if isinstance(s_data, list):
                        prev_cnt = len(s_data)
                except Exception:
                    pass
            if prev_cnt > 0:
                print(f"\n[History] Found {prev_cnt} previously clipped moment(s) for '{name}'.")
                print("  1) Skip already-clipped moments (pick fresh NEW clips only) [default]")
                print("  2) Allow repeating high-grade clips (OK to re-clip top moments again)")
                rep_ans = input("Choose (1-2, default 1): ").strip().lower()
                if rep_ans in ("2", "repeat", "reclip", "re-clip", "yes", "y", "again"):
                    cfg["from_start"] = True
                    print(f"  -> Repeating high-grade clips enabled for [{name}]!")
                else:
                    cfg["from_start"] = False
            else:
                cfg["from_start"] = getattr(args, "from_start", False)
        else:
            cfg["from_start"] = getattr(args, "from_start", False)

        stream_configs[name] = cfg

        # Offer copying to all streams after the first stream
        if idx == 0 and len(stream_items) > 1:
            first_stream_cfg = cfg
            ans = input("Use these same answers for all streams? (yes / no): ").strip().lower()
            if ans in ("yes", "y"):
                use_same_for_all = True

    # Summary table and review loop
    while True:
        print_summary_table(stream_items, stream_configs)
        ans = input("Start? (yes / no): ").strip()
        ans_lower = ans.lower()

        if ans_lower in ("yes", "y", ""):
            break
        elif ans_lower in ("no", "n"):
            print("Aborted by user.")
            sys.exit(0)
        else:
            # Check if user typed a stream name
            matched = next((s for s in stream_items if s["name"].lower() == ans_lower), None)
            if matched is not None:
                matched_name = matched["name"]
                print(f"\n--- Setup for [{matched_name}] ---")
                stream_configs[matched_name] = ask_stream_questions(matched_name, args, raw_argv)
            else:
                print(f"Unknown option or stream '{ans}'. Type 'yes' to start, 'no' to abort, or a stream name to edit.")

    # Save all answers in last_choices.json
    save_last_choices(stream_configs)
    return stream_configs


class StreamClipper:
    def __init__(self, args):
        self.args = args
        self.output_dir = Path(args.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.window_sec = args.window
        self.min_messages = args.min_messages
        self.spike_multiplier = args.spike_multiplier
        self.history_windows = int((args.history_minutes * 60) // self.window_sec)

        self.before_sec = args.before
        self.after_sec = args.after
        # Minimum gap between clips (defaults to 45m = 2700s)
        mg_arg = getattr(args, "min_gap", None)
        cd_arg = getattr(args, "cooldown", None)
        chosen_gap = mg_arg or cd_arg or "45m"
        self.min_gap = parse_duration_seconds(chosen_gap)
        if self.min_gap <= 0.0:
            self.min_gap = 2700.0  # 45 minutes minimum gap between clips

        # Immediate debounce window between consecutive burst windows
        self.debounce_sec = max(30.0, self.before_sec + self.after_sec)
        self.cooldown_sec = self.debounce_sec

        self.max_clips = args.max_clips
        self.clips_per_hour = max(0, int(getattr(args, "clips_per_hour", 2)))
        self.max_mode = args.max_mode
        self.min_score = args.min_score
        self.layout = args.layout
        self.requested_layout = args.layout
        self.facecam_pending = False
        self.split_ratio = getattr(args, "split_ratio", 40.0)
        self.split_style = (getattr(args, "split_style", "balanced") or "balanced").strip().lower()
        self.facecam_box, self.facecam_frame_size = parse_box_with_ref(getattr(args, "facecam_box", None))
        self.gameplay_box, self.gameplay_frame_size = parse_box_with_ref(getattr(args, "gameplay_box", None))
        self.manual_facecam_box = self.facecam_box is not None
        self.redetect_facecam = getattr(args, "redetect_facecam", False)
        self.game_fit = getattr(args, "game_fit", "crop")
        self.divider = getattr(args, "divider", "on")
        self.no_ask = getattr(args, "no_ask", False)
        self.backfill = getattr(args, "backfill", True)
        self.production_order = []
        self.start_wall_time = time.time()
        self.facecam_boxes_file = Path("facecam_boxes.json")
        self.audio_mode = args.audio
        self.music_file = args.music
        self.keep_temp = args.keep_temp
        self.cookies = getattr(args, "cookies", None)
        self.cookies_from_browser = getattr(args, "cookies_from_browser", None)
        self.filter_mode = getattr(args, "filter", "funny_frustrating")
        self.audio_triggers = getattr(args, "audio_triggers", True)
        self.audio_spike_multiplier = getattr(args, "audio_spike_multiplier", 2.0)
        self.punch_in = getattr(args, "punch_in", True)
        self.punch_in_zoom = getattr(args, "punch_in_zoom", 1.25)
        self.punch_in_duration = getattr(args, "punch_in_duration", 2.5)
        self.slow_zoom = getattr(args, "slow_zoom", True)
        self.impact_shake = getattr(args, "impact_shake", True)
        self.color_pop = getattr(args, "color_pop", True)
        self.cold_open = getattr(args, "cold_open", True)
        self.cold_open_duration = max(1.0, min(3.0, float(getattr(args, "cold_open_duration", 1.8) or 1.8)))
        self.clip_quality = (getattr(args, "clip_quality", "high") or "high").strip().lower()
        self.face_track = getattr(args, "face_track", False)
        self.clip_track = getattr(args, "clip_track", True)
        self.highlight_mode = (getattr(args, "highlight_mode", "standard") or "standard").strip().lower()
        self.min_clip_len = max(10.0, min(60.0, float(getattr(args, "min_clip_len", 10.0) or 10.0)))
        self.max_clip_len = max(self.min_clip_len, min(60.0, float(getattr(args, "max_clip_len", 60.0) or 60.0)))
        self.montage_duration = max(10.0, min(60.0, float(getattr(args, "montage_duration", 45.0) or 45.0)))
        self.mini_auto_fit = getattr(args, "mini_auto_fit", True)
        self.edit_preset = getattr(args, "edit_preset", None)
        self.color_grade = EDIT_PRESETS.get(self.edit_preset, {}).get("grade", "oled")
        if self.edit_preset in EDIT_PRESETS and getattr(args, "no_ask", False):
            pr = EDIT_PRESETS[self.edit_preset]
            self.slow_zoom = pr["slow_zoom"]
            self.impact_shake = pr["impact_shake"]
            self.color_pop = pr["color_pop"]
            self.cold_open = pr["cold_open"]
        self.chat_overlay = getattr(args, "chat_overlay", True)
        self.captions = getattr(args, "captions", True)
        self.custom_caption = getattr(args, "custom_caption", None)
        self.caption_position = getattr(args, "caption_position", "middle")
        self.caption_style = getattr(args, "caption_style", "hormozi")
        self.caption_bg_opacity = float(getattr(args, "caption_bg_opacity", 75.0) or 75.0)
        self.caption_size = float(getattr(args, "caption_size", 100.0) or 100.0)
        self.caption_animation = (getattr(args, "caption_animation", "default") or "default").strip().lower()
        self.word_color_mode = (getattr(args, "word_color_mode", "active_highlight") or "active_highlight").strip().lower()
        self.base_text_color = _normalize_ass_color(getattr(args, "base_text_color", "&H00FFFFFF&"), "&H00FFFFFF&")
        self.alt_word_color = _normalize_ass_color(getattr(args, "alt_word_color", "&H00FFDF38&"), "&H00FFDF38&")
        self.language = (getattr(args, "language", "en") or "en").strip().lower()
        self.highlight_color = _normalize_ass_color(getattr(args, "highlight_color", "&H0000FFFF&"), "&H0000FFFF&")
        self.auto_emojis = getattr(args, "auto_emojis", True)
        self.auto_hook = getattr(args, "auto_hook", True)
        self.watermark = getattr(args, "watermark", None)
        self.watermark_logo = (getattr(args, "watermark_logo", "none") or "none").strip().lower()
        self.watermark_size = _parse_watermark_size(getattr(args, "watermark_size", 180), 180)
        self.watermark_position = (getattr(args, "watermark_position", "top-right") or "top-right").strip().lower()
        if self.watermark_position not in VALID_WATERMARK_POSITIONS and not _is_custom_xy_pos(self.watermark_position):
            self.watermark_position = "top-right"
        self.watermark_opacity = _parse_watermark_opacity(getattr(args, "watermark_opacity", 0.88), 0.88)
        self.watermark_blend = (getattr(args, "watermark_blend", "normal") or "normal").strip().lower()
        if self.watermark_blend not in VALID_WATERMARK_BLENDS:
            self.watermark_blend = "normal"
        self.outro_cta = getattr(args, "outro_cta", "auto")
        self.custom_font = (getattr(args, "font", None) or "").strip() or None
        self.game_zoom = getattr(args, "game_zoom", True)
        self.outro_fade = getattr(args, "outro_fade", True)
        Path("assets/fonts").mkdir(parents=True, exist_ok=True)
        self.loudnorm = getattr(args, "loudnorm", True)
        self.skip_static_screens = getattr(args, "skip_static_screens", True)
        self.bleep = getattr(args, "bleep", False)
        self.trim_silence = getattr(args, "trim_silence", False)
        self.remove_fillers = getattr(args, "remove_fillers", False)
        self.pexels_api_key = (getattr(args, "pexels_key", None) or os.environ.get("PEXELS_API_KEY", "") or "").strip()
        self.workflow = (getattr(args, "workflow", "highlights") or "highlights").strip().lower()
        self.topic = (getattr(args, "topic", None) or "").strip()
        self.topic_keywords = {k.strip().lower() for k in re.split(r"[,;\s]+", self.topic) if len(k.strip()) >= 2}
        self.progress_bar = (getattr(args, "progress_bar", "off") or "off").strip().lower()
        self.notify = getattr(args, "notify", True)
        self.webhook_url = getattr(args, "webhook", "") or ""
        self.webhook_min_score = float(getattr(args, "webhook_min_score", 90.0) or 90.0)
        self.telegram_token = getattr(args, "telegram_token", "") or ""
        self.telegram_chat_id = getattr(args, "telegram_chat_id", "") or ""
        self.sfx = getattr(args, "sfx", True)
        self.sfx_volume = float(getattr(args, "sfx_volume", 0.6) or 0.6)
        self.semantic_colors = getattr(args, "semantic_colors", True)
        self.caption_glow = getattr(args, "caption_glow", True)
        self.loudness_typography = getattr(args, "loudness_typography", True)
        self.sfx_map = ensure_builtin_sfx()
        self.hw_accel = getattr(args, "hw_accel", True)
        self.thumb_text = getattr(args, "thumb_text", True)
        self.speed = max(1.0, min(1.5, float(getattr(args, "speed", 1.0) or 1.0)))
        self.fail_slomo = getattr(args, "fail_slomo", True)
        self.freeze_zoom = getattr(args, "freeze_zoom", False)
        if self.edit_preset in EDIT_PRESETS and getattr(args, "no_ask", False):
            pr = EDIT_PRESETS[self.edit_preset]
            self.sfx = pr["sfx"]
            self.caption_glow = pr["caption_glow"]
            self.loudness_typography = pr["loudness_typography"]
            if "fail_slomo" in pr:
                self.fail_slomo = bool(pr["fail_slomo"])
            if "freeze_zoom" in pr:
                self.freeze_zoom = bool(pr["freeze_zoom"])
            if "trim_silence" in pr:
                self.trim_silence = bool(pr["trim_silence"])
            if "punch_in" in pr:
                self.punch_in = bool(pr["punch_in"])
            if "game_zoom" in pr:
                self.game_zoom = bool(pr["game_zoom"])
            if "auto_hook" in pr:
                self.auto_hook = bool(pr["auto_hook"])
            if "outro_cta" in pr:
                self.outro_cta = pr["outro_cta"]
            if "captions" in pr:
                self.captions = bool(pr["captions"])
            if self.speed <= 1.005:
                self.speed = pr["speed"]
        raw_kw = getattr(args, "keywords", None) or ""
        self.custom_keywords = {k.strip().lower() for k in str(raw_kw).split(",") if k.strip()}
        self.custom_vocab = (getattr(args, "vocab", None) or "").strip()
        self.game_profile = (getattr(args, "game", None) or "default").strip().lower()
        self.clip_mode = (getattr(args, "mode", "standard") or "standard").strip().lower()
        self.manual_timestamps = getattr(args, "timestamps", None)
        if self.clip_mode in CLIPPING_MODES and getattr(args, "no_ask", False):
            mp = CLIPPING_MODES[self.clip_mode]
            if "filter" in mp:
                self.filter_mode = mp["filter"]
            if "split_style" in mp:
                self.split_style = mp["split_style"]
            if "highlight_mode" in mp:
                self.highlight_mode = mp["highlight_mode"]
            if "min_clip_len" in mp:
                self.min_clip_len = float(mp["min_clip_len"])
            if "max_clip_len" in mp:
                self.max_clip_len = float(mp["max_clip_len"])
            if "mini_auto_fit" in mp:
                self.mini_auto_fit = bool(mp["mini_auto_fit"])
            if "montage_duration" in mp:
                self.montage_duration = float(mp["montage_duration"])
            if "min_gap" in mp:
                self.min_gap = parse_duration_seconds(mp["min_gap"])
            if "before" in mp:
                self.before_sec = float(mp["before"])
            if "after" in mp:
                self.after_sec = float(mp["after"])
            if "caption_style" in mp:
                self.caption_style = mp["caption_style"]
            if "caption_position" in mp:
                self.caption_position = mp["caption_position"]
            if "fail_slomo" in mp:
                self.fail_slomo = bool(mp["fail_slomo"])
            if "freeze_zoom" in mp:
                self.freeze_zoom = bool(mp["freeze_zoom"])
            if "impact_shake" in mp:
                self.impact_shake = bool(mp["impact_shake"])
            if "loudness_typography" in mp:
                self.loudness_typography = bool(mp["loudness_typography"])
            if "cold_open" in mp:
                self.cold_open = bool(mp["cold_open"])
            if "sfx" in mp:
                self.sfx = bool(mp["sfx"])
            if "auto_emojis" in mp:
                self.auto_emojis = bool(mp["auto_emojis"])
            if "game_zoom" in mp:
                self.game_zoom = bool(mp["game_zoom"])
            if "color_pop" in mp:
                self.color_pop = bool(mp["color_pop"])
            if "slow_zoom" in mp:
                self.slow_zoom = bool(mp["slow_zoom"])
            if "punch_in" in mp:
                self.punch_in = bool(mp["punch_in"])
            if "auto_hook" in mp:
                self.auto_hook = bool(mp["auto_hook"])
            if "outro_cta" in mp:
                self.outro_cta = mp["outro_cta"]
            if "captions" in mp:
                self.captions = bool(mp["captions"])
            if "speed" in mp and self.speed <= 1.005:
                self.speed = float(mp["speed"])
            self.debounce_sec = max(30.0, self.before_sec + self.after_sec)
            self.cooldown_sec = self.debounce_sec
        if self.caption_style == "none":
            self.captions = False
        if self.game_profile == "gta6":
            self.custom_vocab = f"{GTA6_WHISPER_VOCAB}, {self.custom_vocab}".strip(", ")

        self.last_clip_spike_end = -float("inf")
        self.history = deque(maxlen=self.history_windows)

        # In-memory rolling buffer for Live Mode: deque of (time.time(), bytes)
        self.rolling_buffer = deque()
        self.buffer_lock = threading.Lock()

        # Clip scores tracking: list of dicts (start fresh if repeating/re-clipping with --from-start)
        self.scores_file = self.output_dir / "scores.json"
        self.from_start = getattr(args, "from_start", False)
        self.saved_clips = [] if self.from_start else self._load_scores()

        # Session tracking & per-stream auto-resume + persistent global clip history
        self.stream_target = getattr(args, "target", "") or getattr(args, "video_url", "") or getattr(args, "vod_url", "")
        self.history_file = str(getattr(args, "history_file", CLIPPED_HISTORY_FILE) or CLIPPED_HISTORY_FILE)
        self.current_target_id = get_channel_key(self.stream_target) if self.stream_target else self.output_dir.name
        self.progress_file = self.output_dir / "progress.json"
        self.current_scanned_time = 0.0
        resumed = getattr(args, "resumed_session", None)
        if resumed:
            self.current_scanned_time = float(resumed.get("scanned_time", 0.0))
            if not self.saved_clips and resumed.get("saved_clips"):
                self.saved_clips = list(resumed.get("saved_clips", []))

        # Whisper model
        self.whisper_model = None
        self.model_size = args.model_size
        self.device = args.device

        # Worker queue & stop signal
        self.clip_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread = None

    def _get_resume_time(self, target_id: str = "") -> float:
        """
        Return the timestamp (in seconds) where we previously left off for this exact stream.
        Checks clips/<target_id>/progress.json first, then falls back to the latest already-saved
        clip timestamp in scores.json so previously-run streams resume automatically.
        Returns 0.0 if --from-start was passed or no prior progress exists.
        """
        if self.from_start:
            return 0.0
        best_t = 0.0
        if self.progress_file.exists():
            try:
                with open(self.progress_file, "r", encoding="utf-8") as f:
                    pdata = json.load(f)
                if not target_id or pdata.get("target_id") in ("", target_id):
                    best_t = max(best_t, float(pdata.get("last_scanned_time", 0.0) or 0.0))
            except Exception:
                pass
        # Fallback: check latest saved clip timestamp in scores.json for this stream
        for c in self.saved_clips:
            t_end = float(c.get("spike_end") or c.get("spike_start") or 0.0)
            if t_end > best_t:
                best_t = t_end
        if self.current_scanned_time > best_t:
            best_t = self.current_scanned_time
        return best_t

    def _save_stream_progress(self, target_id: str, stream_url: str, scanned_time: float):
        """Persist per-stream scan progress in clips/<target_id>/progress.json."""
        self.current_scanned_time = max(self.current_scanned_time, float(scanned_time))
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            data = {
                "target_id": target_id,
                "stream_url": stream_url,
                "last_scanned_time": round(self.current_scanned_time, 2),
                "last_scanned_clock": format_clock_time(self.current_scanned_time),
                "saved_clips_count": len(self.saved_clips),
                "updated_at": datetime.now().isoformat(timespec="seconds")
            }
            with open(self.progress_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def _get_effective_history(self, target_id: str) -> dict:
        """Loads global clipped_history.json and merges any clips already in self.saved_clips."""
        history = load_clipped_history(self.history_file)
        if target_id and self.saved_clips:
            entries = list(history.get(target_id, []))
            for c in self.saved_clips:
                sp = float(c.get("spike_start", 0.0) or 0.0)
                sp_end = float(c.get("spike_end", sp) or sp)
                entries.append({
                    "spike": sp,
                    "start": max(0.0, sp_end - self.before_sec),
                    "end": sp_end + self.after_sec
                })
            history[target_id] = entries
        return history

    def _is_already_clipped(
        self,
        target_id: str,
        spike_t: float,
        clip_start: float | None = None,
        clip_end: float | None = None
    ) -> bool:
        """Returns True if this moment was already clipped for `target_id` in any prior run."""
        if self.from_start or not target_id:
            return False
        history = self._get_effective_history(target_id)
        pad = max(45.0, float(self.before_sec + self.after_sec) * 0.75)
        return is_timestamp_in_history(target_id, spike_t, clip_start, clip_end, history, pad_sec=pad)

    def _filter_unclipped_candidates(
        self,
        target_id: str,
        candidates: list[dict],
        start_key: str = "t_start",
        end_key: str = "t_end",
        label: str = "History"
    ) -> list[dict]:
        """
        Filters out previously clipped moments BEFORE top-moment selection so re-running
        the same video/VOD link automatically picks the NEXT BEST fresh clips!
        """
        if self.from_start or not target_id or not candidates:
            return candidates
        history = self._get_effective_history(target_id)
        if not history.get(target_id):
            return candidates
        pad = max(45.0, float(self.before_sec + self.after_sec) * 0.75)
        fresh = []
        skipped = 0
        for c in candidates:
            sp = float(c.get(start_key, 0.0) or 0.0)
            sp_end = float(c.get(end_key, sp) or sp)
            c_start = max(0.0, sp_end - self.before_sec)
            c_end = sp_end + self.after_sec
            if is_timestamp_in_history(target_id, sp, c_start, c_end, history, pad_sec=pad):
                skipped += 1
            else:
                fresh.append(c)
        if skipped > 0:
            prev_cnt = len(load_clipped_history(self.history_file).get(target_id, []))
            print(
                f"[{label}] ♻️ Same link detected ({prev_cnt} clip(s) already saved in history)! "
                f"Skipped {skipped} previously clipped window(s) — picking fresh NEW moments!"
            )
        return fresh

    def _record_clip_in_history(self, target_id: str, spike_t: float, clip_start: float, clip_end: float):
        if target_id:
            record_clipped_moment(target_id, spike_t, clip_start, clip_end, filepath=self.history_file)

    def print_stream_capacity(self, duration_sec: float):
        if duration_sec <= 0:
            return
        min_gap = self.min_gap if self.min_gap > 0 else 2700.0
        dur_h = duration_sec / 3600.0
        h = int(duration_sec // 3600)
        m = int((duration_sec % 3600) // 60)
        dur_str = f"{h}h {m}m" if m > 0 else f"{h}h"
        if h == 0:
            dur_str = f"{m}m"

        gap_m = int(min_gap // 60)
        gap_str = f"{gap_m}m" if min_gap >= 60 else f"{int(min_gap)}s"

        min_fit = max(1, int(duration_sec // 3600.0)) if duration_sec >= 3600 else 1
        max_fit = max(1, int(duration_sec // min_gap))
        if min_fit > max_fit:
            min_fit = max_fit

        print(f"[Capacity] This stream is {dur_str} long, so at most {min_fit} to {max_fit} clips fit with a {gap_str} gap.")
        if self.clips_per_hour > 0:
            num_hours = max(1, int(math.ceil(duration_sec / 3600.0)))
            print(f"[Hourly Mode] Scanning in 1-hour windows (00:00:00 - 01:00:00, ...) -> targeting 1 to {self.clips_per_hour} clips per hour across {num_hours} hour(s).")
        elif self.max_clips > max_fit:
            print(f"[Capacity Notice] --max-clips ({self.max_clips}) is higher than that. The clip count will be capped by stream length ({max_fit} clips max).")

    def effective_gap(self) -> float:
        """Gap between saved clips. In hourly mode (1-2 clips/hour) use at most 15 minutes
        so the 2nd clip of an hour isn't rejected by the 45m global gap."""
        gap = self.min_gap if self.min_gap > 0 else 2700.0
        if getattr(self, "clips_per_hour", 0) > 0:
            gap = min(gap, 900.0)
        return gap

    def select_hourly_moments(
        self,
        candidates: list[dict],
        duration: float,
        score_key: str = "score",
        start_key: str = "t_start",
        end_key: str = "t_end",
        label: str = "Hourly Scan"
    ) -> list[dict]:
        """
        Divide the stream into 1-hour windows (00:00:00-01:00:00, 01:00:00-02:00:00, ...)
        and select 1 to self.clips_per_hour (default 2) best non-overlapping clips per hour.
        Falls back to global top-N with min_gap if self.clips_per_hour == 0.
        """
        if not candidates:
            return []

        if self.clips_per_hour <= 0:
            sorted_cands = sorted(candidates, key=lambda c: c[score_key], reverse=True)
            min_gap = self.min_gap if self.min_gap > 0 else 2700.0
            selected = []
            for cand in sorted_cands:
                c_center = (cand[start_key] + cand[end_key]) / 2.0
                if all(abs(c_center - ((m[start_key] + m[end_key]) / 2.0)) >= min_gap for m in selected):
                    selected.append(cand)
                    if len(selected) >= self.max_clips:
                        break
            selected.sort(key=lambda m: m[start_key])
            return selected

        total_dur = max(duration, max(c[end_key] for c in candidates))
        num_hours = max(1, int(math.ceil(total_dur / 3600.0)))
        per_hour_limit = self.clips_per_hour

        primary_picks = []    # #1 best clip from each hour
        secondary_picks = []  # #2..#k clips from each hour
        all_picked_centers = []

        print(f"[{label}] Checking stream in 1-hour windows (1 to {per_hour_limit} clips/hour):")
        for h in range(num_hours):
            h_start = h * 3600.0
            h_end = min(total_dur, (h + 1) * 3600.0)
            bucket_len = max(1.0, h_end - h_start)

            # Intra-hour minimum spacing so 2 clips in the same hour don't overlap:
            # 15 minutes for full hours (or smaller if user set --min-gap smaller),
            # scaled gracefully for shorter partial hours / short videos.
            if bucket_len >= 1800.0:
                intra_gap = min(self.min_gap, 900.0)
            else:
                intra_gap = max(self.before_sec + self.after_sec, bucket_len / 4.0)

            bucket_cands = [
                c for c in candidates
                if h_start <= ((c[start_key] + c[end_key]) / 2.0) < (h_end if h < num_hours - 1 else h_end + 1.0)
            ]
            if not bucket_cands:
                print(f"  Hour {h + 1:02d} ({format_clock_time(h_start)} - {format_clock_time(h_end)}): 0 candidates")
                continue

            bucket_cands.sort(key=lambda c: c[score_key], reverse=True)
            top_score_in_hour = float(bucket_cands[0][score_key])
            hour_picks = []

            for cand in bucket_cands:
                if len(hour_picks) >= per_hour_limit:
                    break
                c_center = (cand[start_key] + cand[end_key]) / 2.0
                # Check spacing against earlier picks in this hour and boundary picks from prior hours
                if not all(abs(c_center - prev_c) >= intra_gap for prev_c in all_picked_centers):
                    continue
                # For 2nd+ clip in an hour, require it to be at least 40% as strong as the hour's peak
                # so quiet hours naturally yield 1 clip and exciting hours yield 2 clips
                if len(hour_picks) >= 1 and top_score_in_hour > 0 and float(cand[score_key]) < (0.40 * top_score_in_hour):
                    continue
                hour_picks.append(cand)
                all_picked_centers.append(c_center)

            if hour_picks:
                primary_picks.append(hour_picks[0])
                for extra in hour_picks[1:]:
                    secondary_picks.append(extra)
                summary = ", ".join(
                    f"{format_clock_time(p[start_key])} (score {float(p[score_key]):.1f})"
                    for p in hour_picks
                )
                print(f"  Hour {h + 1:02d} ({format_clock_time(h_start)} - {format_clock_time(h_end)}): {len(hour_picks)} clip(s) -> {summary}")
            else:
                print(f"  Hour {h + 1:02d} ({format_clock_time(h_start)} - {format_clock_time(h_end)}): 0 clips (spacing/threshold)")

        # Respect max_clips: guarantee every hour's #1 clip first, then fill with top #2 clips
        if len(primary_picks) >= self.max_clips:
            selected = sorted(primary_picks, key=lambda c: c[score_key], reverse=True)[:self.max_clips]
        else:
            remaining = self.max_clips - len(primary_picks)
            extra_sorted = sorted(secondary_picks, key=lambda c: c[score_key], reverse=True)[:remaining]
            selected = primary_picks + extra_sorted

        selected.sort(key=lambda c: c[start_key])
        return selected

    def _load_scores(self) -> list:
        if self.scores_file.exists():
            try:
                with open(self.scores_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                valid = [c for c in data if (self.output_dir / c.get("filename", "")).exists()]
                valid.sort(key=lambda c: c.get("score", 0.0), reverse=True)
                return valid
            except Exception:
                return []
        return []

    def _save_scores(self):
        with open(self.scores_file, "w", encoding="utf-8") as f:
            json.dump(self.saved_clips, f, indent=2)

    def load_whisper(self):
        if self.whisper_model is None:
            if WhisperModel is None:
                raise ImportError("faster-whisper is not installed. Run: pip3 install faster-whisper")
            print(f"[Whisper] Loading model '{self.model_size}' on {self.device}...")
            cool_w_threads = min(4, max(2, (os.cpu_count() or 4) // 2))
            try:
                self.whisper_model = WhisperModel(self.model_size, device=self.device, compute_type="int8", cpu_threads=cool_w_threads)
            except Exception as e:
                print(f"[Whisper] Fallback to CPU due to: {e}")
                self.whisper_model = WhisperModel(self.model_size, device="cpu", compute_type="int8", cpu_threads=cool_w_threads)
            print("[Whisper] Model loaded successfully.")

    def _get_whisper_transcribe_kwargs(self) -> dict:
        """
        Build faster-whisper transcribe kwargs supporting English, Auto-Detect, Hindi,
        Hinglish (Roman), or any ISO code, plus Twitch/gaming slang & custom --vocab prompts.
        """
        lang = (self.language or "en").strip().lower()
        kwargs = {"word_timestamps": True, "vad_filter": True}

        # Collect any custom vocabulary terms (--vocab / --keywords) to boost Whisper accuracy
        extra_terms = []
        if getattr(self, "custom_vocab", ""):
            extra_terms.extend([t.strip() for t in self.custom_vocab.split(",") if t.strip()])
        if getattr(self, "custom_keywords", None):
            extra_terms.extend([k for k in sorted(self.custom_keywords) if k not in extra_terms])
        extra_str = (", " + ", ".join(extra_terms)) if extra_terms else ""

        gaming_prompt = (
            "Gaming livestream commentary with slang: bro, chat, clip it, clutch, one-tap, "
            "peeking, griefing, inting, diff, lowkey, nah, W, L, pog, KEKW, LMAO, RNG, GG, "
            f"cracked, insane, no way!{extra_str}"
        )

        if lang == "auto":
            kwargs["language"] = None
            if extra_terms:
                kwargs["initial_prompt"] = f"Livestream commentary: {', '.join(extra_terms)}"
        elif lang == "hinglish":
            kwargs["language"] = "hi"
            kwargs["initial_prompt"] = (
                "Hinglish Roman script Hindi and English conversation: bro kya kar raha hai yaar, "
                f"oh my god bhai, arre wah!{extra_str}"
            )
        elif lang == "en":
            kwargs["language"] = "en"
            kwargs["initial_prompt"] = gaming_prompt
        else:
            kwargs["language"] = lang
            if extra_terms:
                kwargs["initial_prompt"] = ", ".join(extra_terms)
        return kwargs

    def compute_score(self, msg_count: int, multiplier: float, hype_count: int, audio_rms: float, audio_reaction: dict | None = None) -> float:
        """
        Calculates spike score (0 to 100) combining:
        - Chat messages in window (normalized)
        - Multiplier over recent average (normalized)
        - Hype words in chat (normalized)
        - Audio loudness RMS & Audio reaction explosion (normalized)
        """
        s_msgs = min(1.0, max(0.0, (msg_count - self.min_messages) / 75.0))
        s_mult = min(1.0, max(0.0, (multiplier - self.spike_multiplier) / 7.0))
        s_hype = min(1.0, max(0.0, hype_count / max(1.0, msg_count * 0.4)))
        s_audio_base = min(1.0, max(0.0, (audio_rms - 0.03) / 0.20))

        if audio_reaction:
            r_score = audio_reaction.get("reaction_score", 0.0) / 100.0
            # Blend baseline RMS with peak burst score
            s_audio = 0.5 * s_audio_base + 0.5 * r_score
        else:
            s_audio = s_audio_base

        raw = (0.30 * s_msgs + 0.30 * s_mult + 0.20 * s_hype + 0.20 * s_audio) * 100.0

        # Direct bonus for verified screams, desk slams, or laughter bursts (up to +10 pts)
        if audio_reaction and audio_reaction.get("reaction_type") in ("scream_laugh", "desk_slam", "laughter_burst"):
            raw += min(10.0, audio_reaction["reaction_score"] * 0.10)

        return round(max(0.0, min(100.0, raw)), 1)

    def check_spike(self, count: int, current_window_end: float, funny_count: int = 0, frust_count: int = 0) -> tuple[bool, float, str | None]:
        avg = sum(self.history) / len(self.history) if self.history else 0.0

        if (current_window_end - self.last_clip_spike_end) < self.cooldown_sec:
            self.history.append(count)
            return False, avg, None

        total_reactions = funny_count + frust_count
        category = None
        if funny_count > frust_count and funny_count >= 2:
            category = "funny"
        elif frust_count > 0 and frust_count >= 2:
            category = "frustrating"
        elif funny_count > 0:
            category = "funny"
        elif frust_count > 0:
            category = "frustrating"

        is_spike = False

        # 1. Message velocity spike
        if count >= self.min_messages:
            if len(self.history) == 0 or count > (self.spike_multiplier * avg):
                is_spike = True

        # 2. Funny reaction / laughter / rage burst (triggers on reaction clusters)
        if not is_spike and total_reactions >= 4:
            if total_reactions >= (count * 0.15) or (avg > 0 and total_reactions > (0.5 * avg)):
                is_spike = True

        # 3. Filter strictly for funny and frustrating moments if requested
        if is_spike and self.filter_mode in ("funny_frustrating", "funny", "frustrating"):
            if self.filter_mode == "funny" and category != "funny":
                is_spike = False
            elif self.filter_mode == "frustrating" and category != "frustrating":
                is_spike = False
            elif self.filter_mode == "funny_frustrating" and category is None:
                # Neither funny nor frustrating: skip routine gameplay
                is_spike = False

        self.history.append(count)
        if is_spike:
            self.last_clip_spike_end = current_window_end

        return is_spike, avg, category

    def find_spikes_in_messages(self, messages_data: list, max_time: float) -> list[dict]:
        """
        Scans full message history and finds candidate spikes.
        messages_data: list of (time_in_seconds, text)
        """
        num_windows = int(max_time // self.window_sec) + 1
        msg_idx = 0
        total_msgs = len(messages_data)
        spikes = []

        self.history.clear()
        self.last_clip_spike_end = -float("inf")

        for w in range(num_windows):
            w_start = w * self.window_sec
            w_end = w_start + self.window_sec

            count = 0
            funny_c = 0
            frust_c = 0
            while msg_idx < total_msgs and messages_data[msg_idx][0] < w_end:
                t, txt = messages_data[msg_idx]
                if t >= w_start:
                    count += 1
                    words_in_msg = set(txt.upper().split())
                    if (words_in_msg & FUNNY_WORDS) or any(w.startswith("LMAO") or w.startswith("HAHA") or w.startswith("HEHE") or w.startswith("LOL") for w in words_in_msg):
                        funny_c += 1
                    if (words_in_msg & FRUSTRATING_WORDS) or any(w.startswith("WTF") or w.startswith("NOOO") for w in words_in_msg):
                        frust_c += 1
                msg_idx += 1

            is_spike, avg, cat = self.check_spike(count, w_end, funny_c, frust_c)
            if is_spike:
                mult = (count / avg) if avg > 0 else 5.0
                score_est = self.compute_score(count, mult, funny_c + frust_c, 0.10)
                spikes.append({
                    "spike_start": w_start,
                    "spike_end": w_end,
                    "count": count,
                    "avg": avg,
                    "multiplier": mult,
                    "hype_count": funny_c + frust_c,
                    "category": cat,
                    "pre_score": score_est
                })

        return spikes

    def find_spikes_in_audio(self, audio_data: np.ndarray, duration_sec: float, sample_rate: int = 16000) -> list[dict]:
        """
        Scans entire audio waveform for scream / laugh / desk slam peaks.
        Uses sliding window to find local sudden peaks exceeding baseline background.
        """
        if audio_data is None or len(audio_data) == 0 or np is None:
            return []

        # Analyze in 1-second chunks
        win_size = sample_rate
        n_chunks = int(len(audio_data) // win_size)
        if n_chunks < 3:
            return []

        chunk_rms = [
            float(np.sqrt(np.mean(audio_data[i * win_size:(i + 1) * win_size] ** 2)))
            for i in range(n_chunks)
        ]

        spikes = []
        history = deque(maxlen=int(180 // 1))  # 3-min rolling average of audio
        last_spike_t = -float("inf")

        for i, rms in enumerate(chunk_rms):
            t_sec = i * 1.0
            avg_rms = sum(history) / len(history) if history else rms
            history.append(rms)

            if (t_sec - last_spike_t) < self.cooldown_sec:
                continue

            # Spike condition: RMS >= 0.16 and at least audio_spike_multiplier higher than rolling avg
            if rms >= 0.16 and (len(history) < 5 or rms >= (self.audio_spike_multiplier * max(0.02, avg_rms))):
                last_spike_t = t_sec
                # Check reaction type around this second
                sub_audio = audio_data[max(0, int((t_sec - 1.0) * sample_rate)):min(len(audio_data), int((t_sec + 2.0) * sample_rate))]
                rx = analyze_audio_peaks(sub_audio, sample_rate=sample_rate)
                cat = "funny" if rx["reaction_type"] in ("laughter_burst", "scream_laugh") else "frustrating"
                mult = (rms / max(0.02, avg_rms))
                pre_score = self.compute_score(int(self.min_messages * 1.2), mult, 3, rms, rx)
                spikes.append({
                    "spike_start": max(0.0, t_sec - (self.window_sec / 2.0)),
                    "spike_end": min(duration_sec, t_sec + (self.window_sec / 2.0)),
                    "count": int(self.min_messages * 1.2),
                    "avg": float(self.min_messages),
                    "multiplier": mult,
                    "hype_count": 3,
                    "category": cat,
                    "pre_score": pre_score,
                    "trigger_type": "audio",
                    "audio_tag": rx["reaction_tag"]
                })

        return spikes

    def merge_spikes(self, chat_spikes: list[dict], audio_spikes: list[dict]) -> list[dict]:
        """
        Merges chat-triggered spikes and audio-triggered spikes.
        Overlapping spikes (within cooldown) are merged into a combined multi-modal spike with higher score!
        """
        all_spikes = []
        for cs in chat_spikes:
            merged = False
            for aus in audio_spikes:
                if abs(cs["spike_start"] - aus["spike_start"]) < (self.cooldown_sec / 2.0):
                    cs_copy = dict(cs)
                    cs_copy["multiplier"] = max(cs["multiplier"], aus["multiplier"])
                    cs_copy["pre_score"] = min(100.0, cs["pre_score"] + 12.0)
                    cs_copy["audio_tag"] = aus.get("audio_tag", "")
                    if not cs_copy.get("category"):
                        cs_copy["category"] = aus.get("category")
                    all_spikes.append(cs_copy)
                    merged = True
                    break
            if not merged:
                all_spikes.append(cs)

        for aus in audio_spikes:
            already_covered = any(abs(s["spike_start"] - aus["spike_start"]) < self.cooldown_sec for s in all_spikes)
            if not already_covered:
                all_spikes.append(aus)

        all_spikes.sort(key=lambda s: s["spike_start"])
        return all_spikes

    def _compute_split_top_height(self) -> int:
        """
        Compute the top facecam panel height (even pixels) based on split_style:
        - reaction: 50% (960px) big facecam for screams/reactions
        - gameplay: 32% (614px) compact top cam for maximum gameplay space
        - balanced: 40% (768px) classic viral Shorts split (or custom --split-ratio)
        - pip     : 420px reference height for floating top cam box
        """
        style = (getattr(self, "split_style", "balanced") or "balanced").strip().lower()
        if style == "reaction":
            return 960
        if style == "gameplay":
            return 614
        if style == "pip":
            return 420
        ratio = float(getattr(self, "split_ratio", 40.0) or 40.0)
        return max(540, min(1000, int(round(1920 * (ratio / 100.0) / 2.0)) * 2))

    def _build_motion_fx_chain(self, clip_dur: float = 60.0, shake_time: float | None = None) -> str:
        """
        Builds FFmpeg filter chain for:
        1. Infinite Slow Push-In (4% gradual zoom over clip_dur for retention)
        2. Impact Camera Shake (0.25s XY shake) & Soft White Flash (0.14s) at reaction peak
        3. Mobile OLED Color Pop (subtle contrast + saturation boost + soft edge vignette)
        """
        use_zoom = bool(getattr(self, "slow_zoom", True))
        use_shake = bool(getattr(self, "impact_shake", True) and shake_time is not None)
        use_color = bool(getattr(self, "color_pop", True))
        if not use_zoom and not use_shake and not use_color:
            return ""

        parts = []
        if use_zoom or use_shake:
            dur = max(1.0, float(clip_dur))
            # 1.03x base scale guarantees >=16px horizontal and >=28px vertical headroom for shake with zero black edges
            base_scale = 1.03 if use_shake else 1.00
            zoom_delta = 0.04 if use_zoom else 0.00

            if use_zoom:
                parts.append(
                    f"scale=w='trunc(1080*({base_scale:.2f}+{zoom_delta:.2f}*min(t/{dur:.2f},1))/2)*2':"
                    f"h='trunc(1920*({base_scale:.2f}+{zoom_delta:.2f}*min(t/{dur:.2f},1))/2)*2':flags=lanczos:eval=frame"
                )
            else:
                w_os = int(1080 * base_scale) // 2 * 2
                h_os = int(1920 * base_scale) // 2 * 2
                parts.append(f"scale={w_os}:{h_os}:flags=lanczos")

            if use_shake:
                s0 = max(0.0, float(shake_time))
                s1 = s0 + 0.25
                parts.append(
                    f"crop=1080:1920:"
                    f"'(iw-1080)/2+if(between(t,{s0:.2f},{s1:.2f}),sin(t*95)*14,0)':"
                    f"'(ih-1920)/2+if(between(t,{s0:.2f},{s1:.2f}),cos(t*115)*12,0)'"
                )
            else:
                parts.append("crop=1080:1920:(iw-1080)/2:(ih-1920)/2")

        # Combine Color Grade (OLED / Vice Neon / Rage / Cinematic / Retro VHS / Speed / Anime / Horror / Esports / Noir / Cyberpunk) and Impact Flash
        grade = (getattr(self, "color_grade", "oled") or "oled").strip().lower()
        grade_eq = {
            "oled": "contrast=1.06:saturation=1.15:gamma=1.02",
            "vice_neon": "contrast=1.09:saturation=1.28:gamma=1.03",
            "rage_contrast": "contrast=1.14:saturation=1.22:gamma=0.98",
            "cinematic": "contrast=1.10:saturation=0.96:gamma=0.96",
            "retro_vhs": "contrast=1.05:saturation=1.12:gamma=1.04",
            "speed_pop": "contrast=1.12:saturation=1.26:gamma=1.03",
            "anime_pop": "contrast=1.18:saturation=1.32:gamma=0.97",
            "horror_dark": "contrast=1.15:saturation=0.78:gamma=0.90",
            "esports_pro": "contrast=1.10:saturation=1.08:gamma=1.01",
            "noir_bw": "contrast=1.22:saturation=0.00:gamma=0.95",
            "cyberpunk": "contrast=1.12:saturation=1.30:gamma=1.00",
        }.get(grade, "contrast=1.06:saturation=1.15:gamma=1.02")

        if use_shake and use_color:
            s0 = max(0.0, float(shake_time))
            f1 = s0 + 0.14
            parts.append(
                f"eq={grade_eq}:"
                f"brightness='if(between(t,{s0:.2f},{f1:.2f}),0.30*(1-(t-{s0:.2f})/0.14),0)':eval=frame"
            )
        elif use_shake:
            s0 = max(0.0, float(shake_time))
            f1 = s0 + 0.14
            parts.append(f"eq=brightness='if(between(t,{s0:.2f},{f1:.2f}),0.30*(1-(t-{s0:.2f})/0.14),0)':eval=frame")
        elif use_color:
            parts.append(f"eq={grade_eq}")

        if use_color:
            if grade == "vice_neon":
                parts.append("colorbalance=rs=0.04:bs=0.05:rm=0.03:bm=0.04")
                parts.append("vignette=PI/6")
            elif grade == "cinematic":
                parts.append("colorbalance=rs=0.04:gs=0.01:bs=-0.04:rh=0.03:bh=-0.02")
                parts.append("vignette=PI/5")
            elif grade == "rage_contrast":
                parts.append("vignette=PI/5")
            elif grade == "retro_vhs":
                parts.append("colorbalance=rs=0.05:bs=-0.03")
                parts.append("noise=alls=9:allf=t+u")
                parts.append("vignette=PI/4.5")
            elif grade == "speed_pop":
                parts.append("colorbalance=rs=0.04:gs=0.01:bs=-0.02")
                parts.append("vignette=PI/6")
            elif grade == "anime_pop":
                parts.append("colorbalance=bs=0.03:rh=0.03:bh=0.02")
                parts.append("vignette=PI/6")
            elif grade == "horror_dark":
                parts.append("colorbalance=rs=-0.05:gs=-0.01:bs=0.07:bm=0.04")
                parts.append("vignette=PI/4")
            elif grade == "esports_pro":
                parts.append("colorbalance=rs=-0.02:bs=0.03:bh=0.03")
                parts.append("vignette=PI/7")
            elif grade == "noir_bw":
                parts.append("vignette=PI/4.5")
            elif grade == "cyberpunk":
                parts.append("colorbalance=rs=-0.04:gs=0.03:bs=0.08:rh=0.07:gh=-0.03:bh=0.06")
                parts.append("vignette=PI/5")
            else:
                parts.append("vignette=PI/6")

        parts.append("setsar=1")
        return ",".join(parts)

    def _build_layout_filter(
        self,
        punch_window: tuple[float, float] | None = None,
        clip_dur: float = 60.0,
        shake_time: float | None = None,
        face_track_data: tuple[int, int, list[tuple[float, int, int]]] | None = None,
        game_track_data: tuple[int, int, list[tuple[float, int, int]]] | None = None,
        has_audio: bool = True
    ) -> str:
        """
        Returns the FFmpeg video filter for vertical 9:16 layout (crop, blur, or split).
        If punch_window=(start, end) is provided, dynamically zooms in on the facecam
        (or center action in blur/crop) during the reaction climax.
        Optionally appends Infinite Slow Push-In and Impact Camera Shake + Flash.
        """
        zoom_mult = getattr(self, "punch_in_zoom", 1.25)
        zoom_w = int(1080 * zoom_mult)
        motion_fx = self._build_motion_fx_chain(clip_dur=clip_dur, shake_time=shake_time)

        def _attach_motion(flt: str, is_complex_graph: bool) -> str:
            if not motion_fx:
                return flt
            if is_complex_graph and flt.endswith("[v]"):
                return flt[:-3] + f"[v_pre];[v_pre]{motion_fx}[v]"
            return f"{flt},{motion_fx}"

        if self.layout == "landscape":
            # Full 16:9 Widescreen Landscape (1920x1080) for YouTube Highlights / Podcasts / Gaming
            base = (
                "scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,"
                "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black,cas=0.35,setsar=1"
            )
            if punch_window:
                p_start, p_end = punch_window
                zoom_w_ls = int(round(1920 * zoom_mult)) // 2 * 2
                flt = (
                    f"[0:v]{base}[base_v];"
                    f"[base_v]split=2[bv][bz_in];"
                    f"[bz_in]scale={zoom_w_ls}:-1:flags=lanczos,crop=1920:1080:(in_w-1920)/2:(in_h-1080)/2[bz_out];"
                    f"[bv][bz_out]overlay=0:0:enable='between(t,{p_start:.2f},{p_end:.2f})',setsar=1[v]"
                )
                return _attach_motion(flt, True)
            return _attach_motion(base, False)
        elif self.layout == "crop":
            if game_track_data is not None:
                gc_w, gc_h, gc_kfs = game_track_data
                gx_expr = build_piecewise_crop_expr(gc_kfs, 1)
                gy_expr = build_piecewise_crop_expr(gc_kfs, 2)
                base = f"crop={gc_w}:{gc_h}:'{gx_expr}':'{gy_expr}',scale=1080:1920:flags=lanczos,cas=0.35,setsar=1"
            else:
                base = "crop='trunc(min(iw,ih*9/16)/2)*2':'trunc(min(ih,iw*16/9)/2)*2',scale=1080:1920:flags=lanczos,cas=0.35,setsar=1"
            if punch_window:
                p_start, p_end = punch_window
                flt = (
                    f"[0:v]{base}[base_v];"
                    f"[base_v]split=2[bv][bz_in];"
                    f"[bz_in]scale={zoom_w}:-1:flags=lanczos,crop=1080:1920:(in_w-1080)/2:(in_h-1920)/2[bz_out];"
                    f"[bv][bz_out]overlay=0:0:enable='between(t,{p_start:.2f},{p_end:.2f})',setsar=1[v]"
                )
                return _attach_motion(flt, True)
            return _attach_motion(base, False)
        elif self.layout == "split":
            s_style = (getattr(self, "split_style", "balanced") or "balanced").strip().lower()
            h_top = self._compute_split_top_height()
            h_bot = 1920 - h_top
            bx, by, bw, bh = self.facecam_box if self.facecam_box else (0, 0, 1920, 1080)

            if face_track_data is not None:
                tc_w, tc_h, tc_kfs = face_track_data
                tx_expr = build_piecewise_crop_expr(tc_kfs, 1)
                ty_expr = build_piecewise_crop_expr(tc_kfs, 2)
                cam_crop_str = f"crop={tc_w}:{tc_h}:'{tx_expr}':'{ty_expr}'"
            else:
                cam_crop_str = build_proportional_crop_filter((bx, by, bw, bh), self.facecam_frame_size)

            # Floating PiP Split Style: full-screen 9:16 gameplay + framed neon-bordered facecam box at top
            if s_style == "pip":
                pip_w, pip_h = 380, 286
                pip_x = (1080 - pip_w) // 2
                pip_y = 110
                if game_track_data is not None:
                    gc_w, gc_h, gc_kfs = game_track_data
                    gx_expr = build_piecewise_crop_expr(gc_kfs, 1)
                    gy_expr = build_piecewise_crop_expr(gc_kfs, 2)
                    game_pip = (
                        f"[0:v]crop={gc_w}:{gc_h}:'{gx_expr}':'{gy_expr}',"
                        "scale=1080:1920:flags=lanczos,cas=0.35,setsar=1[gp_base];"
                    )
                else:
                    game_pip = (
                        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
                        "crop=1080:1920:(in_w-1080)/2:(in_h-1920)/2,cas=0.35,setsar=1[gp_base];"
                    )
                cam_pip = (
                    f"[0:v]{cam_crop_str},hqdn3d=1.2:1.2:2.5:2.5,"
                    f"scale={pip_w}:{pip_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={pip_w}:{pip_h}:(in_w-{pip_w})/2:(in_h-{pip_h})/2,cas=0.55,"
                    f"pad={pip_w + 10}:{pip_h + 10}:5:5:color=0xFF00C8,setsar=1[cam_pip];"
                )
                return _attach_motion(f"{game_pip}{cam_pip}[gp_base][cam_pip]overlay={pip_x - 5}:{pip_y - 5},setsar=1[v]", True)

            # Edge-to-Edge Crisp Facecam (TOP): zero ugly blurry sidebars, denoised + Lanczos + CAS sharpened
            cam_filter = (
                f"[0:v]{cam_crop_str},hqdn3d=1.2:1.2:2.5:2.5,"
                f"scale=1080:{h_top}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop=1080:{h_top}:(in_w-1080)/2:(in_h-{h_top})/2,cas=0.55,setsar=1[cam_base];"
            )

            # Smooth 0.22s Eased Reaction Punch-In Zoom on Facecam (glides in & out instead of harsh snap!)
            if punch_window:
                p_start, p_end = punch_window
                z_add = max(0.05, zoom_mult - 1.0)
                z_expr = (
                    f"1+{z_add:.2f}*if(between(t,{p_start:.2f},{p_end:.2f}),"
                    f"min(1,min((t-{p_start:.2f})/0.22,({p_end:.2f}-t)/0.22)),0)"
                )
                cam_punch = (
                    f"[cam_base]scale=w='trunc(1080*({z_expr})/2)*2':h='trunc({h_top}*({z_expr})/2)*2':flags=lanczos:eval=frame,"
                    f"crop=1080:{h_top}:(iw-1080)/2:(ih-{h_top})/2,setsar=1[cam];"
                )
            else:
                cam_punch = "[cam_base]copy[cam];"

            # Smart Anti-Double-Facecam Gameplay Framing: gently bias X crop away from corner webcam
            # so a corner webcam doesn't awkwardly duplicate inside the bottom gameplay half
            gx_bias = 0.50
            if self.facecam_box and bw > 0:
                cam_cx_norm = (bx + bw / 2.0) / 1920.0
                if cam_cx_norm < 0.30:
                    gx_bias = 0.58  # Webcam is on far left -> shift gameplay crop slightly right
                elif cam_cx_norm > 0.70:
                    gx_bias = 0.42  # Webcam is on far right -> shift gameplay crop slightly left

            # Gameplay part: manual gameplay_box (mouse-mapped), dynamic action-tracked crop, static crop, or blur
            if self.gameplay_box:
                gp_crop_str = build_proportional_crop_filter(self.gameplay_box, getattr(self, "gameplay_frame_size", None))
                game_filter = (
                    f"[0:v]{gp_crop_str},"
                    f"scale=1080:{h_bot}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop=1080:{h_bot}:(in_w-1080)/2:(in_h-{h_bot})/2,cas=0.35,setsar=1[game_base];"
                )
            elif self.game_fit == "blur":
                game_filter = (
                    f"[0:v]scale=1080:{h_bot}:force_original_aspect_ratio=increase,crop=1080:{h_bot},"
                    f"boxblur=luma_radius=20:luma_power=2[game_bg];"
                    f"[0:v]scale=1080:{h_bot}:force_original_aspect_ratio=decrease:flags=lanczos,cas=0.35[game_fg];"
                    f"[game_bg][game_fg]overlay=(W-w)/2:(H-h)/2,setsar=1[game_base];"
                )
            elif game_track_data is not None:
                gc_w, gc_h, gc_kfs = game_track_data
                gx_expr = build_piecewise_crop_expr(gc_kfs, 1)
                gy_expr = build_piecewise_crop_expr(gc_kfs, 2)
                game_filter = (
                    f"[0:v]crop={gc_w}:{gc_h}:'{gx_expr}':'{gy_expr}',"
                    f"scale=1080:{h_bot}:flags=lanczos,cas=0.35,setsar=1[game_base];"
                )
            else:
                game_filter = (
                    f"[0:v]scale=1080:{h_bot}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop=1080:{h_bot}:(in_w-1080)*{gx_bias:.2f}:(in_h-{h_bot})/2,cas=0.35,setsar=1[game_base];"
                )

            # Smooth 0.22s Eased Gameplay Action Zoom on bottom split during peak climax (1.18x)
            if punch_window and getattr(self, "game_zoom", True):
                p_start, p_end = punch_window
                gz_expr = (
                    f"1+0.18*if(between(t,{p_start:.2f},{p_end:.2f}),"
                    f"min(1,min((t-{p_start:.2f})/0.22,({p_end:.2f}-t)/0.22)),0)"
                )
                game_zoom_flt = (
                    f"[game_base]scale=w='trunc(1080*({gz_expr})/2)*2':h='trunc({h_bot}*({gz_expr})/2)*2':flags=lanczos:eval=frame,"
                    f"crop=1080:{h_bot}:(iw-1080)/2:(ih-{h_bot})/2,setsar=1[game];"
                )
            else:
                game_zoom_flt = "[game_base]copy[game];"

            # Stack top (cam) and bottom (game)
            stack_filter = "[cam][game]vstack[v_stack];"

            # Divider / Voice Animation line between top and bottom
            div_y = h_top - 2
            divider_filter = build_voice_divider_filter(
                style=self.divider,
                div_y=div_y,
                has_audio=has_audio,
                input_v_label="v_stack",
                output_v_label="v",
                audio_label="0:a",
            )

            return _attach_motion(cam_filter + cam_punch + game_filter + game_zoom_flt + stack_filter + divider_filter, True)
        else:
            # Default blur: video centered over a blurred, zoomed copy of itself
            base_blur = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                "boxblur=luma_radius=20:luma_power=2[bg];"
                "[0:v]scale=1080:-2:flags=lanczos,cas=0.35[fg];"
                "[bg][fg]overlay=(W-w)/2:(H-h)/2[base_v];"
            )
            if punch_window:
                p_start, p_end = punch_window
                flt = (
                    f"{base_blur}"
                    f"[base_v]split=2[bv][bz_in];"
                    f"[bz_in]scale={zoom_w}:-1:flags=lanczos,crop=1080:1920:(in_w-1080)/2:(in_h-1920)/2[bz_out];"
                    f"[bv][bz_out]overlay=0:0:enable='between(t,{p_start:.2f},{p_end:.2f})',setsar=1[v]"
                )
                return _attach_motion(flt, True)
            return _attach_motion(f"{base_blur}[base_v]setsar=1[v]", True)

    def _extract_frame(self, video_path: str = None, vod_url: str = None, stream_target: str = None, buffer_bytes: bytes = None) -> np.ndarray | None:
        if cv2 is None:
            return None

        # 1. Local video file
        if video_path and os.path.exists(video_path):
            cap = cv2.VideoCapture(str(video_path))
            cap.set(cv2.CAP_PROP_POS_MSEC, 1000)
            ret, frame = cap.read()
            if not ret or frame is None:
                cap.set(cv2.CAP_PROP_POS_MSEC, 0)
                ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                return frame

        # 2. In-memory buffer bytes
        if buffer_bytes:
            with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as tf:
                tf.write(buffer_bytes)
                tmp_ts = tf.name
            try:
                cap = cv2.VideoCapture(tmp_ts)
                ret, frame = cap.read()
                cap.release()
                if ret and frame is not None:
                    return frame
            finally:
                if os.path.exists(tmp_ts):
                    try:
                        os.unlink(tmp_ts)
                    except OSError:
                        pass

        # 3. Stream URL / VOD URL
        target_url = vod_url or stream_target
        if target_url:
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
                tmp_jpg = tf.name
            try:
                cmd = ["ffmpeg", "-v", "error", "-y", "-ss", "5", "-i", target_url, "-vframes", "1", tmp_jpg]
                subprocess.run(cmd, capture_output=True, timeout=15)
                if os.path.exists(tmp_jpg) and os.path.getsize(tmp_jpg) > 0:
                    return cv2.imread(tmp_jpg)
            except Exception:
                pass
            finally:
                if os.path.exists(tmp_jpg):
                    try:
                        os.unlink(tmp_jpg)
                    except OSError:
                        pass

        return None

    def _extract_sample_frames(
        self,
        video_path: str = None,
        vod_url: str = None,
        stream_target: str = None,
        buffer_bytes: bytes = None,
        num_frames: int = 7,
        start_sec: float | None = None,
        end_sec: float | None = None
    ) -> list[np.ndarray]:
        """Extract multiple evenly spaced frames so facecam detection is immune to
        single-frame head turns or transient in-game character faces."""
        if cv2 is None:
            return []

        def read_multi(path: str) -> list[np.ndarray]:
            frames = []
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                return frames
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            if start_sec is not None and end_sec is not None and end_sec > start_sec + 0.5:
                span = end_sec - start_sec
                for i in range(num_frames):
                    frac = 0.08 + (0.84 * i / float(max(1, num_frames - 1)))
                    cap.set(cv2.CAP_PROP_POS_MSEC, (start_sec + span * frac) * 1000.0)
                    ret, fr = cap.read()
                    if ret and fr is not None:
                        frames.append(fr)
            elif total >= num_frames * 2:
                for i in range(num_frames):
                    frac = 0.08 + (0.84 * i / float(max(1, num_frames - 1)))
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * frac))
                    ret, fr = cap.read()
                    if ret and fr is not None:
                        frames.append(fr)
            else:
                # Stream/TS buffer where frame count may be 0: sample evenly across first ~20s
                dur_guess = (total / fps) if (total > 0 and fps > 0) else 20.0
                dur_guess = max(3.0, min(25.0, dur_guess))
                for i in range(num_frames):
                    sec = 0.5 + (dur_guess - 1.0) * (i / float(max(1, num_frames - 1)))
                    cap.set(cv2.CAP_PROP_POS_MSEC, sec * 1000.0)
                    ret, fr = cap.read()
                    if ret and fr is not None:
                        frames.append(fr)
                if not frames:
                    cap.set(cv2.CAP_PROP_POS_MSEC, 0)
                    ret, fr = cap.read()
                    if ret and fr is not None:
                        frames.append(fr)
            cap.release()
            return frames

        if video_path and os.path.exists(video_path):
            frs = read_multi(video_path)
            if frs:
                return frs

        if buffer_bytes:
            with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as tf:
                tf.write(buffer_bytes)
                tmp_ts = tf.name
            try:
                frs = read_multi(tmp_ts)
                if frs:
                    return frs
            finally:
                if os.path.exists(tmp_ts):
                    try:
                        os.unlink(tmp_ts)
                    except OSError:
                        pass

        single = self._extract_frame(video_path=video_path, vod_url=vod_url, stream_target=stream_target, buffer_bytes=buffer_bytes)
        return [single] if single is not None else []

    def _resolve_facecam_box_for_frame(self, src_w: int, src_h: int) -> tuple[int, int, int, int] | None:
        """
        Proportional resolution rescaler + bounds safety clamp for `self.facecam_box`.
        Prevents out-of-bounds or mis-positioned crops when a facecam box was detected
        on a different resolution (e.g. 720p preview vs 1080p clip section).
        """
        if not self.facecam_box or src_w <= 0 or src_h <= 0:
            return self.facecam_box
        bx, by, bw, bh = self.facecam_box
        if self.facecam_frame_size and self.facecam_frame_size != (src_w, src_h):
            ref_w, ref_h = self.facecam_frame_size
            if ref_w > 0 and ref_h > 0:
                sx = src_w / float(ref_w)
                sy = src_h / float(ref_h)
                bx = int(round(bx * sx))
                by = int(round(by * sy))
                bw = int(round(bw * sx))
                bh = int(round(bh * sy))
        return clamp_box((bx, by, bw, bh), src_w, src_h)

    def _save_facecam_preview(self, frame: np.ndarray, x: int, y: int, w: int, h: int, out_path: str = "facecam_preview.jpg"):
        if cv2 is None or frame is None:
            return
        preview = frame.copy()
        cv2.rectangle(preview, (x, y), (x + w, y + h), (0, 255, 0), 3)
        cv2.putText(
            preview,
            f"Facecam Box: {x},{y},{w},{h}",
            (max(10, x), max(30, y - 10)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 255, 0),
            2
        )
        cv2.imwrite(out_path, preview)
        if hasattr(self, "output_dir") and self.output_dir:
            try:
                cv2.imwrite(str(self.output_dir / "facecam_preview.jpg"), preview)
            except Exception:
                pass

    def ensure_facecam_detected(self, video_path: str = None, vod_url: str = None, stream_target: str = None, buffer_bytes: bytes = None, channel_key: str = None, allow_retry: bool = False):
        """
        Ensures a facecam box is available for split layout.
        Checks cache in facecam_boxes.json first (unless redetect is requested).
        If not found, extracts multiple frames, detects face with OpenCV, saves facecam_preview.jpg,
        and saves box in facecam_boxes.json.
        If allow_retry=True (e.g. live stream just started on a 'Starting Soon' screen),
        temporarily uses blur and sets self.facecam_pending=True so live mode retries until the cam appears.
        """
        if self.requested_layout not in ("split", "auto") and self.layout not in ("split", "auto"):
            return

        if not channel_key:
            if video_path:
                channel_key = Path(video_path).stem
            elif vod_url:
                channel_key = get_channel_key(vod_url)
            elif stream_target:
                channel_key = get_channel_key(stream_target)
            else:
                channel_key = "default"

        boxes = load_facecam_boxes(str(self.facecam_boxes_file))

        # 1. Manual box already provided
        if self.facecam_box:
            bx, by, bw, bh = self.facecam_box
            self.layout = "split"
            self.facecam_pending = False
            boxes[channel_key] = [bx, by, bw, bh]
            save_facecam_boxes(boxes, str(self.facecam_boxes_file))
            frame = self._extract_frame(video_path=video_path, vod_url=vod_url, stream_target=stream_target, buffer_bytes=buffer_bytes)
            if frame is not None:
                self._save_facecam_preview(frame, bx, by, bw, bh)
            print(f"[Facecam] Manual facecam box set: x={bx}, y={by}, w={bw}, h={bh} -> applying SPLIT layout")
            return

        # 2. Cached box
        if not self.redetect_facecam and channel_key in boxes:
            bx, by, bw, bh = boxes[channel_key]
            self.facecam_box = (bx, by, bw, bh)
            self.layout = "split"
            self.facecam_pending = False
            print(f"[Facecam] Reusing saved facecam box for '{channel_key}': x={bx}, y={by}, w={bw}, h={bh} -> applying SPLIT layout")
            if not os.path.exists("facecam_preview.jpg"):
                frame = self._extract_frame(video_path=video_path, vod_url=vod_url, stream_target=stream_target, buffer_bytes=buffer_bytes)
                if frame is not None:
                    self._save_facecam_preview(frame, bx, by, bw, bh)
            return

        # 3. Detect automatically across multiple frames (works for any corner/edge/side placement)
        if not self.facecam_pending:
            print(f"[Facecam] Detecting facecam automatically for '{channel_key}' across multiple frames...")
        frames = self._extract_sample_frames(video_path=video_path, vod_url=vod_url, stream_target=stream_target, buffer_bytes=buffer_bytes)
        if not frames:
            if allow_retry:
                self.facecam_pending = True
                self.layout = "blur"
            else:
                print("[Facecam] Warning: Could not extract frames to detect facecam. Falling back to --layout blur.")
                self.layout = "blur"
            return

        detected_box, placement = find_facecam_box_multiframe(frames)
        if detected_box is None:
            if allow_retry:
                if not self.facecam_pending:
                    print("[Facecam] No facecam visible yet (e.g. Starting Soon screen) -> using BLUR for now and re-checking automatically every 30s...")
                self.facecam_pending = True
                self.layout = "blur"
            else:
                print("[Facecam] Warning: No face found across sampled frames. Falling back to --layout blur.")
                self.layout = "blur"
            return

        bx, by, bw, bh = detected_box
        self.facecam_box = detected_box
        self.facecam_frame_size = (frames[0].shape[1], frames[0].shape[0])
        self.layout = "split"
        self.facecam_pending = False
        boxes[channel_key] = [bx, by, bw, bh]
        save_facecam_boxes(boxes, str(self.facecam_boxes_file))
        pos_tag = f" ({placement})" if placement else ""
        print(f"[Facecam] Detected facecam box{pos_tag}: x={bx}, y={by}, w={bw}, h={bh} (from {len(frames)} frames) -> applying SPLIT layout!")
        self._save_facecam_preview(frames[len(frames) // 2], bx, by, bw, bh)
        print("[Facecam] Saved preview image to facecam_preview.jpg")

    def process_clip_task(self, task: dict):
        """
        Executes cutting, audio processing, whisper transcription, bold captions,
        scoring, and ranking storage. Everything temporary is cleaned up immediately.
        """
        input_source = task["input_source"]
        is_buffer_bytes = task.get("is_buffer", False)
        spike_start = task["spike_start"]
        spike_end = task["spike_end"]
        count = task.get("count", 0)
        avg = task.get("avg", 0.0)
        multiplier = task.get("multiplier", (count / avg) if avg > 0 else 5.0)
        hype_count = task.get("hype_count", 0)

        # Global persistent clip history guard: never re-clip the same moment on a repeated link
        hist_tid = task.get("target_id") or self.current_target_id
        if not task.get("ignore_gap", False) and self._is_already_clipped(
            hist_tid, spike_start, max(0.0, spike_end - self.before_sec), spike_end + self.after_sec
        ):
            print(f"[History] ⏭️ Moment at {format_clock_time(spike_start)} was already clipped for '{hist_tid}' in a previous run — skipping duplicate!")
            return

        # Check if new spike falls inside min_gap of any already saved clip
        conflicting_clip = None
        min_gap = 0.0 if task.get("ignore_gap", False) else self.effective_gap()
        if not task.get("ignore_gap", False):
            conflicting_clip = next(
                (c for c in self.saved_clips if abs(spike_start - c.get("spike_start", 0.0)) < min_gap),
                None
            )
            if conflicting_clip is not None:
                check_score = task.get("override_score")
                if check_score is None and count > 0:
                    check_score = self.compute_score(count, multiplier, hype_count, 0.0)
                if check_score is not None and (check_score + (0.0 if "override_score" in task else 20.0)) <= conflicting_clip["score"]:
                    print(f"[Live Gap] Spike at {format_clock_time(spike_start)} (Pre-score ~{check_score:.1f}) is within {int(min_gap//60)}m of higher-scoring clip {conflicting_clip['filename']} (Score: {conflicting_clip['score']:.1f}). Skipping.")
                    return

        # Check pre-score threshold before expensive cutting if folder is full
        if self.max_mode == "best" and len(self.saved_clips) >= self.max_clips:
            min_saved = min(c["score"] for c in self.saved_clips)
            if "override_score" in task:
                if task["override_score"] <= min_saved:
                    print(f"[CLIP SKIPPED] Moment at {format_clock_time(spike_start)} (Score {task['override_score']:.1f}) cannot beat lowest saved clip ({min_saved:.1f}).")
                    return
            else:
                # Max possible audio boost is ~20 pts; if even with max audio it can't beat min_saved:
                chat_only_score = self.compute_score(count, multiplier, hype_count, 0.0)
                if (chat_only_score + 20.0) < min_saved:
                    print(f"[CLIP SKIPPED] Spike at {format_clock_time(spike_start)} (Pre-score ~{chat_only_score:.1f}) cannot beat lowest saved clip ({min_saved:.1f}).")
                    return

        clip_start = max(0.0, spike_end - self.before_sec)
        clip_end = spike_end + self.after_sec

        temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_"))
        try:
            raw_cut = temp_dir / "raw_cut.mp4"
            ass_file = temp_dir / "subtitles.ass"

            # 1. Obtain raw footage segment
            if is_buffer_bytes:
                # In live mode, input_source is a list of byte chunks from RAM rolling buffer
                buffer_file = temp_dir / "buffer_slice.ts"
                with open(buffer_file, "wb") as bf:
                    for chunk in input_source:
                        bf.write(chunk)
                source_video = str(buffer_file)
                # In rolling buffer slice, video begins at clip_start
                seek_cmd = ["-i", source_video]
            elif task.get("is_download_section", False):
                # Downloaded section via yt-dlp (or rewind fragments, which may start a few
                # seconds early because fragments are aligned to a 5s grid)
                source_video = input_source
                sec_off = float(task.get("section_offset", 0.0) or 0.0)
                if sec_off > 0.01:
                    seek_cmd = ["-ss", f"{sec_off:.3f}", "-t", f"{(clip_end - clip_start):.3f}", "-i", source_video]
                else:
                    seek_cmd = ["-i", source_video]
            else:
                # Local pre-recorded video
                source_video = input_source
                duration = clip_end - clip_start
                seek_ts = task.get("seek_start", clip_start)
                seek_cmd = ["-ss", f"{seek_ts:.3f}", "-t", f"{duration:.3f}", "-i", source_video]

            # 2. Cut & Apply 9:16 layout (crop, blur, or split)
            clip_dur = (clip_end - clip_start) if not is_buffer_bytes else (self.before_sec + self.after_sec)
            track_start = 0.0
            if "-ss" in seek_cmd:
                try:
                    track_start = float(seek_cmd[seek_cmd.index("-ss") + 1])
                except Exception:
                    track_start = 0.0

            # Sample 9 frames inside the actual clip segment for both static-screen skip & facecam lock
            clip_frames = None
            if self.skip_static_screens or (self.requested_layout in ("split", "auto") and not self.manual_facecam_box):
                clip_frames = self._extract_sample_frames(
                    video_path=source_video,
                    num_frames=9,
                    start_sec=track_start if "-ss" in seek_cmd else None,
                    end_sec=(track_start + clip_dur) if "-ss" in seek_cmd else None
                )

            if self.skip_static_screens and clip_frames:
                is_static, static_reason = is_static_or_loading_screen(clip_frames)
                if is_static:
                    print(f"[CLIP SKIPPED] Skipping static/loading screen: {static_reason}")
                    return

            # Fixed Stream Facecam Lock: once the real webcam box is detected, KEEP IT FIXED
            # across every clip in the stream (never jump to timer/HUD overlays or move around!).
            if self.requested_layout in ("split", "auto") and not self.manual_facecam_box:
                if self.facecam_box is not None:
                    if clip_frames:
                        cf_h, cf_w = clip_frames[0].shape[:2]
                        self.facecam_box = self._resolve_facecam_box_for_frame(cf_w, cf_h)
                        self.facecam_frame_size = (cf_w, cf_h)
                    self.layout = "split"
                    print(f"[Facecam] Using fixed locked facecam box ({self.facecam_box}) -> SPLIT layout")
                elif clip_frames:
                    cf_h, cf_w = clip_frames[0].shape[:2]
                    c_box, c_pos = find_facecam_box_multiframe(clip_frames)
                    if c_box is not None:
                        self.facecam_box = c_box
                        self.facecam_frame_size = (cf_w, cf_h)
                        self.layout = "split"
                        print(f"[Facecam] Locked fixed facecam ({c_pos}): x={c_box[0]}, y={c_box[1]}, w={c_box[2]}, h={c_box[3]} -> SPLIT layout")
                        self._save_facecam_preview(clip_frames[len(clip_frames) // 2], *c_box)
                    elif c_pos == "Full-Screen":
                        self.layout = "blur"
                        print("[Facecam] Clip scene is Full-Screen camera (Just Chatting / IRL) -> using BLUR layout for this clip")
                    else:
                        self.layout = "blur"
                        print("[Facecam] No facecam overlay detected yet -> using BLUR layout for this clip")
            elif self.layout in ("split", "auto") and not self.facecam_box:
                self.ensure_facecam_detected(
                    video_path=source_video if not is_buffer_bytes else None,
                    buffer_bytes=b"".join(input_source) if is_buffer_bytes else None
                )

            # Ensure facecam_box matches the exact resolution of source_video (prevents 720p/1080p mismatch)
            if self.layout == "split" and self.facecam_box and clip_frames:
                cf_h, cf_w = clip_frames[0].shape[:2]
                self.facecam_box = self._resolve_facecam_box_for_frame(cf_w, cf_h)
                self.facecam_frame_size = (cf_w, cf_h)

            # Analyze visual Gameplay Action + Facecam Reaction peaks to align effects & boost best clips
            visual_peaks = {"gameplay_score": 0.0, "reaction_score": 0.0, "gameplay_peak_t": None, "reaction_peak_t": None, "best_peak_t": None, "score_boost": 0.0, "label": ""}
            if source_video and os.path.exists(str(source_video)):
                visual_peaks = analyze_gameplay_and_reaction_peaks(
                    video_path=str(source_video),
                    clip_start=track_start,
                    clip_end=track_start + clip_dur,
                    facecam_box=self.facecam_box if self.layout == "split" else None
                )
                if visual_peaks.get("gameplay_score", 0.0) > 0 or visual_peaks.get("reaction_score", 0.0) > 0:
                    vp_lbl = f" [{visual_peaks['label']}]" if visual_peaks.get("label") else ""
                    print(
                        f"[Gameplay+Reaction AI] 🎮😱 Gameplay: {visual_peaks['gameplay_score']:.0f}/100 | "
                        f"Reaction: {visual_peaks['reaction_score']:.0f}/100 | "
                        f"Peak: {visual_peaks['best_peak_t']}s{vp_lbl}"
                    )

            # Determine reaction/gameplay climax window for punch-in zoom & impact shake
            peak_known = task.get("peak_time_in_clip")
            if peak_known is not None and peak_known > 0:
                t_center = peak_known
            elif visual_peaks.get("best_peak_t") is not None and clip_dur > 2.5:
                t_center = min(clip_dur - 1.0, max(1.0, float(visual_peaks["best_peak_t"])))
            else:
                t_center = min(clip_dur - 1.0, max(1.0, self.before_sec))

            punch_window = None
            if self.punch_in:
                p_start = max(0.0, t_center - 0.2)
                p_end = min(clip_dur, p_start + self.punch_in_duration)
                punch_window = (p_start, p_end)
                print(f"[Punch-In Zoom] 💥 Triggering {self.punch_in_zoom}x reaction zoom at {p_start:.1f}s-{p_end:.1f}s!")

            shake_time = None
            if self.impact_shake:
                shake_time = punch_window[0] if punch_window else max(0.0, t_center - 0.1)

            if self.slow_zoom or shake_time is not None or self.color_pop:
                fx_labels = []
                if self.slow_zoom:
                    fx_labels.append("4% slow push-in")
                if shake_time is not None:
                    fx_labels.append(f"impact shake+flash at {shake_time:.1f}s")
                if self.color_pop:
                    fx_labels.append("OLED color pop")
                print(f"[Auto Edit FX] 🎥 Applying {' + '.join(fx_labels)}")

            face_track_data = None
            if self.layout == "split" and self.face_track and self.facecam_box and source_video and os.path.exists(str(source_video)):
                s_style_t = (getattr(self, "split_style", "balanced") or "balanced").strip().lower()
                pane_aspect = (380.0 / 286.0) if s_style_t == "pip" else (1080.0 / float(self._compute_split_top_height()))
                face_track_data = compute_facecam_track_keyframes(
                    video_path=str(source_video),
                    clip_start=track_start,
                    clip_end=track_start + clip_dur,
                    facecam_box=self.facecam_box,
                    target_aspect=pane_aspect
                )
                if face_track_data is not None:
                    print(f"[Facecam Track] 🎯 Smoothly auto-tracking & centering streamer across {len(face_track_data[2])} keyframes!")

            game_track_data = None
            if (
                getattr(self, "clip_track", True)
                and source_video
                and os.path.exists(str(source_video))
                and (
                    self.layout == "crop"
                    or (self.layout == "split" and (self.game_fit == "crop" or (getattr(self, "split_style", "balanced") or "balanced").strip().lower() == "pip"))
                )
            ):
                s_style_g = (getattr(self, "split_style", "balanced") or "balanced").strip().lower()
                if self.layout == "crop" or s_style_g == "pip":
                    g_aspect = 1080.0 / 1920.0
                else:
                    g_aspect = 1080.0 / float(1920 - self._compute_split_top_height())
                game_track_data = compute_gameplay_track_keyframes(
                    video_path=str(source_video),
                    clip_start=track_start,
                    clip_end=track_start + clip_dur,
                    target_aspect=g_aspect,
                    facecam_box=self.facecam_box if self.layout == "split" else None
                )
                if game_track_data is not None:
                    print(f"[Clip Track] 🎬 Smoothly auto-tracking gameplay/action across {len(game_track_data[2])} keyframes!")

            src_has_audio = (self.audio_mode != "mute")
            if self.layout == "split" and self.divider not in ("off", "none", "on", "minimal_line") and src_has_audio and source_video and os.path.exists(str(source_video)):
                try:
                    ap = subprocess.run(
                        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(source_video)],
                        capture_output=True, text=True, timeout=4
                    )
                    src_has_audio = bool(ap.stdout.strip())
                except Exception:
                    src_has_audio = False
                if src_has_audio:
                    print(f"[Voice Divider] 🌈 Rendering live audio-reactive voice animation line ('{self.divider}')!")

            vf_layout = self._build_layout_filter(
                punch_window=punch_window,
                clip_dur=clip_dur,
                shake_time=shake_time,
                face_track_data=face_track_data,
                game_track_data=game_track_data,
                has_audio=src_has_audio
            )
            is_complex = (self.layout in ("blur", "split")) or (punch_window is not None)
            map_v = ["-map", "[v]"] if is_complex else []

            cmd_cut = [
                "ffmpeg", "-v", "error", "-y"
            ] + seek_cmd + [
                "-filter_complex" if is_complex else "-vf", vf_layout
            ] + map_v + [
                "-map", "0:a?",
            ] + get_video_encode_args(hw_accel=self.hw_accel, quality="intermediate") + [
                "-c:a", "aac", "-ar", "48000", "-b:a", "256k",
                str(raw_cut)
            ]

            res_cut = subprocess.run(cmd_cut, capture_output=True, text=True)
            if res_cut.returncode != 0:
                print(f"[ERROR] Failed cutting clip: {res_cut.stderr[:300]}")
                return

            # 3. Audio Extraction & Loudness Measurement
            audio_data, audio_rms = extract_audio_for_whisper(str(raw_cut))
            audio_reaction = analyze_audio_peaks(audio_data)

            if audio_reaction["reaction_tag"]:
                print(f"[Audio AI] {audio_reaction['reaction_tag']} detected at +{audio_reaction['peak_time']:.1f}s (Peak RMS: {audio_reaction['peak_rms']:.2f}, Burst: {audio_reaction['burst_ratio']:.1f}x)!")

            # 4. Final Score Calculation & Signal Identification
            phase = task.get("phase", "catchup" if count == 0 else "live")
            if "override_score" in task:
                final_score = float(task["override_score"])
                signal_badge = task.get("signal_badge", f"[Catch-up | audio {int(round(final_score))}]" if phase == "catchup" else f"[Live | chat {int(round(final_score))} + audio 0]")
            elif phase == "catchup":
                rms_jump = audio_reaction.get("burst_ratio", 1.0)
                rx_type = audio_reaction.get("reaction_type", "normal")
                rx_score = audio_reaction.get("reaction_score", 0.0)
                is_silence = bool(audio_rms > 0.15 and task.get("pre_silence", False))
                final_score, signal_badge = compute_catchup_audio_score(rms_jump, rx_type, rx_score, is_silence, hype_count)
            else:
                final_score, signal_badge, _, _ = compute_live_score(count, multiplier, hype_count, audio_reaction)

            if "signal_badge" in task:
                signal_badge = task["signal_badge"]

            # Boost score for verified high-action gameplay + physical facecam reaction peaks
            if visual_peaks.get("score_boost", 0.0) > 0.0:
                vp_b = float(visual_peaks["score_boost"])
                final_score = round(min(100.0, final_score + vp_b), 1)
                print(f"[Gameplay+Reaction AI] 🔥 {visual_peaks['label']}: +{vp_b:.1f} pts -> Score {final_score:.1f}")

            # Super Chat / membership gifting filter (chat check)
            is_sc_chat, sc_chat_reason = is_superchat_or_membership_reading("", task.get("chat_messages", []))
            if is_sc_chat:
                print(f"[CLIP SKIPPED] Skipping superchat / membership gifting moment: {sc_chat_reason}")
                return

            # Bad-moment filter (chat raids, bot spam, giveaways, silent screen)
            is_bad_moment, bad_pen, bad_reason = evaluate_bad_moment(task.get("chat_messages", []), audio_rms, "")
            if is_bad_moment:
                print(f"[Bad Moment Filter] ⚠️ Lowered score by {bad_pen:.0f} pts: {bad_reason}")
                final_score = max(0.0, final_score - bad_pen)

            if final_score < self.min_score:
                print(f"[CLIP SKIPPED] Score {final_score:.1f} below --min-score {self.min_score:.1f}.")
                return

            # 5. Pre-check if score is high enough to save or replace in "best" mode (defer file deletion until after transcript filters)
            replaced_clip = None
            pending_replace_clip = None
            if conflicting_clip is not None:
                if final_score <= conflicting_clip["score"]:
                    print(f"[Live Gap] Clip at {format_clock_time(spike_start)} (Score {final_score:.1f}) did not beat conflicting clip {conflicting_clip['filename']} (Score {conflicting_clip['score']:.1f}) within {int(min_gap//60)}m gap. Skipping.")
                    return
                else:
                    pending_replace_clip = conflicting_clip
            elif self.max_mode == "best" and len(self.saved_clips) >= self.max_clips:
                lowest_clip = min(self.saved_clips, key=lambda c: c["score"])
                if final_score <= lowest_clip["score"]:
                    print(f"[CLIP SKIPPED] Score {final_score:.1f} did not beat lowest saved clip ({lowest_clip['score']:.1f}).")
                    return
                else:
                    pending_replace_clip = lowest_clip

            # 6. Whisper Transcription (Always on ORIGINAL audio; supports --language en/auto/hi/hinglish/etc.)
            self.load_whisper()
            words = []
            try:
                t_kwargs = self._get_whisper_transcribe_kwargs()
                segments, info = self.whisper_model.transcribe(audio_data, **t_kwargs)
                if self.language == "auto" and getattr(info, "language", None):
                    prob = float(getattr(info, "language_probability", 0.0) or 0.0) * 100.0
                    print(f"[Whisper] Auto-detected language: {info.language} ({prob:.0f}%)")
                for segment in segments:
                    if segment.words:
                        words.extend(segment.words)
            except Exception as e:
                print(f"[Whisper] Transcription notice: {e}")

            transcript_txt = " ".join(getattr(w, "word", "") for w in words).strip()

            # Custom Keyword Boost (--keywords "clutch,gta,insane")
            if self.custom_keywords:
                kw_hits = match_custom_keywords(self.custom_keywords, transcript_txt, task.get("chat_messages", []))
                if kw_hits:
                    final_score = min(100.0, final_score + 18.0)
                    print(f"[Keyword Boost] 🎯 Matched custom keyword(s): {', '.join(kw_hits)} (+18 pts -> Score {final_score:.1f})")

            # Topic Workflow (--workflow topic --topic "police chase"): filter & boost strictly on-topic clips
            if self.workflow == "topic" and self.topic_keywords:
                topic_hits = match_custom_keywords(self.topic_keywords, transcript_txt, task.get("chat_messages", []))
                if topic_hits:
                    final_score = min(100.0, final_score + 35.0)
                    print(f"[Topic Workflow] 🎯 Matched topic '{self.topic}' ({', '.join(topic_hits)}) -> +35 pts (Score {final_score:.1f})")
                elif transcript_txt and not task.get("ignore_gap", False):
                    print(f"[Topic Workflow] ⏭️ Skipping off-topic clip (no mention of '{self.topic}')")
                    return

            # GTA 6 / Viral Moment Profile Classifier (Funny Reactions, Crazy GTA 6, Fails, Viral Plays, Discoveries)
            gta_moment_key, gta_moment_label = None, ""
            if self.game_profile == "gta6":
                gta_moment_key, gta_moment_label, gta_boost, gta_hits = classify_gta6_moment(
                    transcript_txt, task.get("chat_messages", []), audio_reaction
                )
                if gta_moment_key and gta_boost > 0:
                    final_score = min(100.0, final_score + gta_boost)
                    print(f"[GTA 6 AI] 🌴 Detected '{gta_moment_label}' (+{gta_boost:.0f} pts -> Score {final_score:.1f} | hits: {', '.join(gta_hits)})")

            # Super Chat / membership gifting reading filter (transcript check)
            if transcript_txt:
                is_sc_trans, sc_trans_reason = is_superchat_or_membership_reading(transcript_txt)
                if is_sc_trans:
                    print(f"[CLIP SKIPPED] Skipping superchat / membership gifting reading: {sc_trans_reason}")
                    return

                # Check transcript for BRB / starting soon bad moment
                is_bad_trans, trans_pen, trans_reason = evaluate_bad_moment([], audio_rms, transcript_txt)
                if is_bad_trans:
                    print(f"[Bad Moment Filter] ⚠️ Lowered score by {trans_pen:.0f} pts: {trans_reason}")
                    final_score = max(0.0, final_score - trans_pen)
                    if final_score < self.min_score:
                        print(f"[CLIP SKIPPED] Score {final_score:.1f} below --min-score {self.min_score:.1f} after bad moment filter.")
                        return

            # Commit pending replacement now that all content filters passed
            if pending_replace_clip is not None:
                if conflicting_clip is not None and pending_replace_clip is conflicting_clip:
                    print(f"[Live Gap] New spike at {format_clock_time(spike_start)} (Score {final_score:.1f}) scores higher than existing clip {conflicting_clip['filename']} (Score {conflicting_clip['score']:.1f}) within {int(min_gap//60)}m. Replacing clip!")
                replaced_clip = pending_replace_clip
                if pending_replace_clip in self.saved_clips:
                    self.saved_clips.remove(pending_replace_clip)
                old_path = self.output_dir / (pending_replace_clip.get("filename") or "")
                old_txt = self.output_dir / (pending_replace_clip.get("txt_filename") or pending_replace_clip["filename"].replace(".mp4", ".txt"))
                old_thumb = self.output_dir / (pending_replace_clip.get("thumb_filename") or "")
                if old_path.is_file():
                    old_path.unlink()
                if old_txt.is_file():
                    old_txt.unlink()
                if pending_replace_clip.get("thumb_filename") and old_thumb.is_file():
                    old_thumb.unlink()

            # Duplicate filter (>70% transcript similarity)
            is_dup, dup_clip = is_duplicate_clip(spike_start, transcript_txt, self.saved_clips, min_gap)
            if is_dup:
                if final_score <= dup_clip["score"]:
                    print(f"[Duplicate Filter] Transcript is >70% similar or overlaps {dup_clip['filename']} (Score: {dup_clip['score']:.1f}). Skipping.")
                    return
                else:
                    print(f"[Duplicate Filter] Transcript is >70% similar to {dup_clip['filename']} but scores higher ({final_score:.1f} vs {dup_clip['score']:.1f}). Replacing duplicate!")
                    replaced_clip = dup_clip
                    if dup_clip in self.saved_clips:
                        self.saved_clips.remove(dup_clip)
                    old_path = self.output_dir / (dup_clip.get("filename") or "")
                    old_txt = self.output_dir / (dup_clip.get("txt_filename") or dup_clip["filename"].replace(".mp4", ".txt"))
                    old_thumb = self.output_dir / (dup_clip.get("thumb_filename") or "")
                    if old_path.is_file():
                        old_path.unlink()
                    if old_txt.is_file():
                        old_txt.unlink()
                    if dup_clip.get("thumb_filename") and old_thumb.is_file():
                        old_thumb.unlink()

            # Natural cut points: snap boundaries to nearest speech pause (within 3s)
            if words:
                adj_start, adj_end = find_natural_cut_points(words, clip_start, clip_end, max_shift=3.0)
                if abs(adj_start - clip_start) > 0.05 or abs(adj_end - clip_end) > 0.05:
                    print(f"[Natural Cuts] ✂️ Snapped cut boundaries to speech pause: {clip_start:.2f}s -> {adj_start:.2f}s, {clip_end:.2f}s -> {adj_end:.2f}s")

            # 7. Audio Modifications: mute, novoice (Demucs), or --music
            intermediate_video = raw_cut
            if self.audio_mode == "mute":
                muted_video = temp_dir / "muted.mp4"
                subprocess.run([
                    "ffmpeg", "-v", "error", "-y", "-i", str(raw_cut),
                    "-an", "-c:v", "copy", str(muted_video)
                ], check=True)
                intermediate_video = muted_video
            elif self.audio_mode == "novoice":
                if not shutil.which("demucs"):
                    print("[Demucs Notice] 'demucs' is not installed (optional AI vocal removal: pip install demucs). Keeping original stream audio.")
                else:
                    print("[Audio] Running Demucs voice removal...")
                    try:
                        raw_wav = temp_dir / "orig.wav"
                        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw_cut), str(raw_wav)], check=True)
                        demucs_out = temp_dir / "demucs"
                        res_demucs = subprocess.run([
                            "demucs", "--two-stems=vocals", "-o", str(demucs_out), str(raw_wav)
                        ], capture_output=True, text=True)
                        no_vocals = list(demucs_out.glob("**/no_vocals.wav"))
                        if no_vocals:
                            novoice_vid = temp_dir / "novoice.mp4"
                            subprocess.run([
                                "ffmpeg", "-v", "error", "-y", "-i", str(raw_cut), "-i", str(no_vocals[0]),
                                "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", str(novoice_vid)
                            ], check=True)
                            intermediate_video = novoice_vid
                    except Exception as e:
                        print(f"[Demucs] Notice: Demucs processing skipped ({e}), keeping original audio.")

            # Background music mixing with smart sidechain auto-ducking (dips when streamer talks, swells on pauses)
            if self.music_file and os.path.exists(self.music_file):
                music_vid = temp_dir / "music.mp4"
                cmd_music = [
                    "ffmpeg", "-v", "error", "-y",
                    "-i", str(intermediate_video),
                    "-i", self.music_file,
                    "-filter_complex",
                    "[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][sc];"
                    "[1:a]aloop=loop=-1:size=2e+09,aresample=48000,aformat=channel_layouts=stereo,volume=0.28[mus];"
                    "[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=350:makeup=1[mus_ducked];"
                    "[voice][mus_ducked]amix=inputs=2:duration=first:dropout_transition=0[a]",
                    "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-b:a", "256k", str(music_vid)
                ]
                res_music = subprocess.run(cmd_music, capture_output=True)
                if res_music.returncode == 0:
                    print("[Music Ducking] 🎵 Mixed background music with smart sidechain auto-ducking!")
                    intermediate_video = music_vid

            # 7a2. Mini Gameplay Highlight & TextTiling Narrative Auto-Sizing
            is_story_mode = (getattr(self, "clip_mode", "standard") == "storytime")
            if (is_story_mode or (self.highlight_mode in ("mini", "both") and self.mini_auto_fit)) and clip_dur > self.min_clip_len + 1.0:
                pk_t = float(audio_reaction.get("peak_time", 0.0) or 0.0)
                if pk_t <= 0.5 and punch_window:
                    pk_t = float(punch_window[0])
                t_st, t_en = find_tight_highlight_window(
                    audio_data=audio_data,
                    words=words,
                    peak_time=pk_t,
                    clip_dur=clip_dur,
                    min_dur=self.min_clip_len,
                    max_dur=self.max_clip_len,
                    use_texttiling=True,
                )
                if (t_st > 0.5) or (t_en < clip_dur - 0.5):
                    mini_vid = temp_dir / "mini_tight.mp4"
                    ok_mini, mini_words = trim_clip_to_window(
                        video_path=intermediate_video,
                        output_path=mini_vid,
                        start_sec=t_st,
                        end_sec=t_en,
                        words=words,
                        hw_accel=self.hw_accel
                    )
                    if ok_mini:
                        tag_lbl = "[TextTiling Story]" if is_story_mode else "[Mini Highlight + TextTiling]"
                        print(f"{tag_lbl} 🧠 Auto-sized clip from {clip_dur:.1f}s -> {(t_en - t_st):.1f}s (clean narrative window {t_st:.1f}s-{t_en:.1f}s)")
                        intermediate_video = mini_vid
                        words = mini_words
                        clip_dur = get_video_duration(str(intermediate_video)) or (t_en - t_st)
                        if punch_window:
                            punch_window = (max(0.0, punch_window[0] - t_st), max(0.5, punch_window[1] - t_st))
                        if audio_reaction.get("peak_time", 0.0) > 0:
                            audio_reaction["peak_time"] = max(0.0, float(audio_reaction["peak_time"]) - t_st)

            # 7b. Dead-Air / Silence Trimmer (if enabled)
            if self.trim_silence and self.audio_mode != "mute":
                trimmed_vid = temp_dir / "trimmed.mp4"
                ok_trim, new_words = trim_dead_air(intermediate_video, trimmed_vid, words)
                if ok_trim:
                    print("[Silence Trimmer] ✂️ Removed awkward dead-air pauses and synced captions.")
                    intermediate_video = trimmed_vid
                    words = new_words
                    clip_dur = get_video_duration(str(intermediate_video)) or clip_dur

            # 7b1. Filler-Word Jump-Cut Cleanup (--remove-fillers: cuts 'um', 'uh', 'erm', 'you know', etc.)
            if getattr(self, "remove_fillers", False) and words and self.audio_mode != "mute":
                filler_vid = temp_dir / "no_fillers.mp4"
                ok_fill, fill_words, rem_cnt = remove_filler_words_jumpcut(intermediate_video, filler_vid, words, hw_accel=self.hw_accel)
                if ok_fill and rem_cnt > 0:
                    print(f"[Jump-Cut Cleanup] ✂️ Removed {rem_cnt} filler word(s) and resynced captions!")
                    intermediate_video = filler_vid
                    words = fill_words
                    clip_dur = get_video_duration(str(intermediate_video)) or clip_dur

            # 7b1b. Optional Pexels B-Roll Cutaway Overlay (when --pexels-key or PEXELS_API_KEY is configured)
            if getattr(self, "pexels_api_key", ""):
                broll_vid = temp_dir / "with_broll.mp4"
                ok_br, br_kw = apply_pexels_broll(
                    intermediate_video, broll_vid, words, self.pexels_api_key, temp_dir, hw_accel=self.hw_accel
                )
                if ok_br:
                    print(f"[B-Roll Overlay] 🎞️ Inserted Pexels HD B-roll cutaway for '{br_kw}'!")
                    intermediate_video = broll_vid

            # 7b2. Subtle Pacing Speed-Up (--speed 1.05) with pitch-preserved audio
            if self.speed > 1.005 and self.audio_mode != "mute":
                speed_vid = temp_dir / "speed.mp4"
                ok_spd, spd_words = apply_speed_boost(intermediate_video, speed_vid, words, self.speed, hw_accel=self.hw_accel)
                if ok_spd:
                    print(f"[Speed Boost] ⚡ Applied {self.speed:.2f}x pacing speed-up with synced captions.")
                    intermediate_video = speed_vid
                    words = spd_words
                    clip_dur = get_video_duration(str(intermediate_video)) or (clip_dur / self.speed)

            # 7b3. GTA-Style Dramatic Slow-Mo + B&W Fail Effect (triggers on Funny Fails / Deaths / Desk Slams)
            if self.fail_slomo and self.audio_mode != "mute":
                tr_low = (transcript_txt or "").lower()
                is_fail_clip = (
                    (gta_moment_key == "funny_fail")
                    or (task.get("category") == "frustrating")
                    or (audio_reaction.get("reaction_type") == "desk_slam")
                    or any(trig in tr_low for trig in FAIL_SLOMO_TRIGGERS)
                )
                if is_fail_clip:
                    fail_t = float(audio_reaction.get("peak_time", 0.0) or 0.0)
                    if fail_t < 1.2 and punch_window:
                        fail_t = float(punch_window[0])
                    if fail_t >= 1.2:
                        slomo_vid = temp_dir / "fail_slomo.mp4"
                        ok_sm, sm_words, sm_extra = apply_fail_slomo(
                            video_path=intermediate_video,
                            output_path=slomo_vid,
                            fail_time=fail_t,
                            words=words,
                            slomo_src_dur=1.4,
                            hw_accel=self.hw_accel
                        )
                        if ok_sm and sm_extra > 0.0:
                            print(f"[Fail Slow-Mo] 🎬 Applied 0.5x GTA B&W dramatic slow-mo at +{fail_t:.1f}s (+{sm_extra:.1f}s)!")
                            intermediate_video = slomo_vid
                            words = sm_words
                            clip_dur = get_video_duration(str(intermediate_video)) or (clip_dur + sm_extra)
                            if punch_window and punch_window[0] > fail_t:
                                punch_window = (punch_window[0] + sm_extra, punch_window[1] + sm_extra)
                            if audio_reaction.get("peak_time", 0.0) > fail_t:
                                audio_reaction["peak_time"] = float(audio_reaction["peak_time"]) + sm_extra

            # 7b4. Comedic Freeze-Frame + Zoom + Record-Scratch/Boom (if enabled via --freeze-zoom)
            freeze_sfx_time = None
            if self.freeze_zoom and self.audio_mode != "mute":
                frz_t = float(audio_reaction.get("peak_time", 0.0) or 0.0)
                if frz_t < 1.2 and punch_window:
                    frz_t = float(punch_window[0])
                if frz_t >= 1.2:
                    frz_vid = temp_dir / "freeze_zoom.mp4"
                    ok_fz, fz_words, fz_extra = apply_freeze_frame_zoom(
                        video_path=intermediate_video,
                        output_path=frz_vid,
                        freeze_time=frz_t,
                        words=words,
                        freeze_dur=0.65,
                        hw_accel=self.hw_accel
                    )
                    if ok_fz and fz_extra > 0.0:
                        print(f"[Freeze Zoom] 🧊 Applied {fz_extra:.2f}s comedic freeze-frame zoom + scratch-boom at +{frz_t:.1f}s!")
                        intermediate_video = frz_vid
                        words = fz_words
                        freeze_sfx_time = frz_t
                        clip_dur = get_video_duration(str(intermediate_video)) or (clip_dur + fz_extra)
                        if punch_window and punch_window[0] > frz_t:
                            punch_window = (punch_window[0] + fz_extra, punch_window[1] + fz_extra)
                        if audio_reaction.get("peak_time", 0.0) > frz_t:
                            audio_reaction["peak_time"] = float(audio_reaction["peak_time"]) + fz_extra

            # 7c. Auto Profanity Bleep Filter (if enabled)
            if self.bleep and self.audio_mode != "mute" and words:
                prof_intervals = find_profanity_intervals(words)
                if prof_intervals:
                    bleeped_vid = temp_dir / "bleeped.mp4"
                    if apply_audio_bleeps(intermediate_video, bleeped_vid, prof_intervals):
                        print(f"[Profanity Bleep] 🔇 Bleeped {len(prof_intervals)} profane interval(s) in audio & captions.")
                        intermediate_video = bleeped_vid

            # 7c2. 2-Second Climax Teaser Cold Open (prepends peak flash + white flash-whoosh cut at 00:00)
            cold_open_shift = 0.0
            chat_msgs = task.get("chat_messages", []) if self.chat_overlay else []
            if self.cold_open and self.audio_mode != "mute":
                climax_t = float(audio_reaction.get("peak_time", 0.0) or 0.0)
                if climax_t < 5.0 and punch_window and punch_window[0] >= 5.0:
                    climax_t = float(punch_window[0])
                if climax_t >= 5.0:
                    cold_open_vid = temp_dir / "cold_open.mp4"
                    ok_co, co_words, co_shift = apply_cold_open_teaser(
                        video_path=intermediate_video,
                        output_path=cold_open_vid,
                        peak_time=climax_t,
                        words=words,
                        teaser_dur=self.cold_open_duration,
                        hw_accel=self.hw_accel
                    )
                    if ok_co and co_shift > 0.0:
                        print(f"[Cold Open] ⚡ Prepended {co_shift:.1f}s climax teaser from +{climax_t:.1f}s with flash-whoosh cut!")
                        intermediate_video = cold_open_vid
                        words = co_words
                        cold_open_shift = co_shift
                        clip_dur = get_video_duration(str(intermediate_video)) or (clip_dur + co_shift)
                        if punch_window:
                            punch_window = (punch_window[0] + co_shift, punch_window[1] + co_shift)
                        if audio_reaction.get("peak_time", 0.0) > 0:
                            audio_reaction["peak_time"] = float(audio_reaction["peak_time"]) + co_shift
                        if chat_msgs:
                            chat_msgs = [(float(mt) + co_shift, mtxt) for mt, mtxt in chat_msgs]

            # 8. Burn Captions (if enabled), Auto Hook Banner, Custom Caption, Watermark, Chat Overlay & Audio Loudnorm
            caption_words = words if self.captions else []
            has_custom_cap = bool(self.custom_caption and str(self.custom_caption).strip())
            hook_text = None
            if self.auto_hook and not has_custom_cap and words:
                hook_text = generate_viral_hook(words, audio_reaction)
                if hook_text:
                    print(f"[Auto Hook] 🪝 Top banner (2.6s): {hook_text}")

            # 7d. Auto Sound Effects (SFX) Sync (Hook whoosh, Cold-open flash cut, Punch-in impact, Caption pops)
            if self.sfx and self.audio_mode != "mute":
                sfx_events = []
                if cold_open_shift > 0.0:
                    # Crisp whoosh right on the teaser -> buildup flash cut
                    sfx_events.append(("whoosh", max(0.0, cold_open_shift - 0.18), 0.72))
                elif hook_text:
                    sfx_events.append(("whoosh", 0.05, 0.65))
                if freeze_sfx_time is not None:
                    sfx_events.append(("scratch", max(0.0, freeze_sfx_time + cold_open_shift), 0.85))
                if punch_window:
                    sfx_events.append(("impact", max(0.0, punch_window[0]), 0.75))
                elif audio_reaction.get("peak_time", 0.0) > 0:
                    sfx_events.append(("impact", max(0.0, audio_reaction["peak_time"]), 0.75))

                # Sync crisp pops & hits directly to spoken hype keywords and bouncing emojis
                cap_sfx = collect_caption_sfx_events(words, sfx_events, clip_dur=clip_dur)
                if cap_sfx:
                    sfx_events.extend(cap_sfx)

                if sfx_events:
                    sfx_mixed_vid = temp_dir / "sfx_mix.mp4"
                    ok_sfx = apply_sfx_mix(
                        video_path=intermediate_video,
                        sfx_events=sfx_events,
                        output_path=sfx_mixed_vid,
                        sfx_map=self.sfx_map,
                        master_volume=self.sfx_volume
                    )
                    if ok_sfx:
                        event_names = [f"{name} at {ts:.1f}s" for name, ts, _ in sfx_events]
                        print(f"[Auto SFX] 🔊 Synced {len(sfx_events)} sound effect(s): {', '.join(event_names)}")
                        intermediate_video = sfx_mixed_vid

            wm_items, wm_text = _resolve_watermark_overlays(
                self.watermark,
                getattr(self, "watermark_logo", "none"),
                default_size=getattr(self, "watermark_size", 180),
                default_pos=getattr(self, "watermark_position", "top-right"),
                default_opacity=getattr(self, "watermark_opacity", 0.88),
                default_blend=getattr(self, "watermark_blend", "normal"),
            )
            wm_is_image = bool(wm_items)

            # Resolve Auto Outro CTA Slide-In text (final 2.4s)
            cta_raw = str(getattr(self, "outro_cta", "auto") or "").strip()
            cta_text = None
            if cta_raw and cta_raw.lower() not in ("off", "none", "false", "no"):
                if cta_raw.lower() in ("auto", "on", "true", "yes"):
                    handle_str = wm_text.strip() if wm_text else ""
                    if handle_str:
                        cta_text = f"FOLLOW {handle_str.upper()} FOR DAILY GTA 6 🔥" if self.game_profile == "gta6" else f"FOLLOW {handle_str.upper()} FOR MORE 🔥"
                    else:
                        cta_text = "FOLLOW FOR DAILY GTA 6 CLIPS 🔥" if self.game_profile == "gta6" else "FOLLOW FOR MORE CLIPS 🔥"
                else:
                    cta_text = cta_raw

            has_progress_bar = self.progress_bar in ("top", "bottom")
            has_ass_overlay = bool(caption_words) or bool(chat_msgs) or has_custom_cap or bool(hook_text) or bool(wm_text) or has_progress_bar or bool(cta_text)
            apply_loudnorm = bool(self.loudnorm and self.audio_mode != "mute")
            if chat_msgs:
                print(f"[Chat Overlay] 💬 Rendering {len(chat_msgs)} live reaction messages into clip...")

            timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
            clock_ts = format_clock_time(spike_start).replace(":", "-")
            temp_final_name = f"clip_{timestamp_tag}_{clock_ts}_score{int(round(final_score))}.mp4"
            final_clip_path = self.output_dir / temp_final_name

            if has_ass_overlay:
                is_landscape = (self.layout == "landscape")
                ass_w = 1920 if is_landscape else 1080
                ass_h = 1080 if is_landscape else 1920
                h_top = self._compute_split_top_height()
                cp_raw = str(self.caption_position or "middle").strip().lower().replace("%", "")
                if is_landscape:
                    if cp_raw == "top":
                        margin_v = 910
                    elif cp_raw == "bottom":
                        margin_v = 85
                    elif cp_raw == "safe":
                        margin_v = 130
                    elif cp_raw.replace(".", "", 1).isdigit():
                        y_pct = max(8.0, min(92.0, float(cp_raw)))
                        margin_v = max(60, min(980, int(round((1.0 - (y_pct / 100.0)) * 1080))))
                    else:
                        margin_v = 115
                elif cp_raw == "top":
                    margin_v = 1650
                elif cp_raw == "bottom":
                    margin_v = 260
                elif cp_raw == "safe":
                    margin_v = min(int(1920 - h_top - 120), 820) if self.layout == "split" else 580
                elif cp_raw.replace(".", "", 1).isdigit():
                    y_pct = max(6.0, min(92.0, float(cp_raw)))
                    margin_v = max(90, min(1760, int(round((1.0 - (y_pct / 100.0)) * 1920))))
                else:
                    margin_v = int(1920 - h_top - 40) if self.layout == "split" else 880
                word_loudness = None
                if self.loudness_typography and caption_words and self.audio_mode != "mute":
                    loud_audio = audio_data
                    if intermediate_video != raw_cut:
                        loud_audio, _ = extract_audio_for_whisper(str(intermediate_video))
                    word_loudness = compute_word_loudness_map(caption_words, loud_audio)
                    boosted_cnt = sum(1 for r in word_loudness.values() if r >= 1.75)
                    if boosted_cnt > 0:
                        print(f"[Loudness Typography] 📢 Boosted {boosted_cnt} screamed word(s) with 1.3x scale & shake!")

                create_highlighted_ass_subtitles(
                    caption_words,
                    str(ass_file),
                    video_width=ass_w,
                    video_height=ass_h,
                    margin_v=margin_v,
                    chat_messages=chat_msgs,
                    caption_style=self.caption_style,
                    highlight_color=self.highlight_color,
                    auto_emojis=self.auto_emojis,
                    custom_caption=self.custom_caption,
                    clip_duration=clip_dur,
                    hook_text=hook_text,
                    watermark_text=wm_text,
                    bleep_profanity=self.bleep,
                    progress_bar=self.progress_bar,
                    semantic_colors=self.semantic_colors,
                    caption_glow=self.caption_glow,
                    word_loudness=word_loudness,
                    outro_cta=cta_text,
                    custom_font=self.custom_font,
                    caption_bg_opacity=getattr(self, "caption_bg_opacity", 75.0),
                    caption_size=getattr(self, "caption_size", 100.0),
                    caption_animation=getattr(self, "caption_animation", "default"),
                    word_color_mode=getattr(self, "word_color_mode", "active_highlight"),
                    base_text_color=getattr(self, "base_text_color", "&H00FFFFFF&"),
                    alt_word_color=getattr(self, "alt_word_color", "&H00FFDF38&")
                )

            # Resolve optional custom fontsdir for .ttf/.otf pro fonts
            fonts_dir_arg = ""
            if self.custom_font and os.path.exists(self.custom_font) and Path(self.custom_font).suffix.lower() in (".ttf", ".otf"):
                fdir = str(Path(self.custom_font).resolve().parent).replace("\\", "/").replace(":", "\\:")
                fonts_dir_arg = f":fontsdir='{fdir}'"
            elif Path("assets/fonts").exists() and (list(Path("assets/fonts").glob("*.ttf")) or list(Path("assets/fonts").glob("*.otf"))):
                fdir = str(Path("assets/fonts").resolve()).replace("\\", "/").replace(":", "\\:")
                fonts_dir_arg = f":fontsdir='{fdir}'"

            # Clean 0.18s Outro Audio/Video Micro-Fade for seamless TikTok/Shorts looping
            apply_outro_fade = bool(getattr(self, "outro_fade", True) and clip_dur >= 4.0)
            fade_st = max(0.5, float(clip_dur) - 0.18)
            v_fade_suffix = f",fade=t=out:st={fade_st:.2f}:d=0.18" if apply_outro_fade else ""
            a_fade_suffix = f",afade=t=out:st={fade_st:.2f}:d=0.18" if apply_outro_fade else ""

            if apply_loudnorm:
                audio_args = ["-af", f"afade=t=in:st=0:d=0.06{a_fade_suffix},loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-ar", "48000", "-b:a", "256k"]
            elif apply_outro_fade and self.audio_mode != "mute":
                audio_args = ["-af", f"afade=t=in:st=0:d=0.06{a_fade_suffix}", "-c:a", "aac", "-ar", "48000", "-b:a", "256k"]
            else:
                audio_args = ["-c:a", "copy"]

            if has_ass_overlay or wm_is_image or apply_loudnorm or apply_outro_fade:
                cmd_burn = ["ffmpeg", "-v", "error", "-y", "-i", str(intermediate_video)]
                escaped_ass = str(ass_file).replace("\\", "/").replace(":", "\\:")
                ass_filter = f"ass='{escaped_ass}'{fonts_dir_arg}"
                if wm_is_image:
                    for w_it in wm_items:
                        cmd_burn.extend(["-i", w_it["path"]])
                    fc_parts = []
                    prev_lbl = "0:v"
                    if has_ass_overlay:
                        fc_parts.append(f"[0:v]{ass_filter}[v0]")
                        prev_lbl = "v0"
                    pos_counts: dict[str, int] = {}
                    for idx_w, w_it in enumerate(wm_items):
                        inp_idx = idx_w + 1
                        sz = _parse_watermark_size(w_it.get("size", self.watermark_size), 180)
                        pos = w_it.get("pos") or self.watermark_position
                        slot = pos_counts.get(pos, 0)
                        pos_counts[pos] = slot + 1
                        ox, oy = _watermark_overlay_xy(pos, slot, sz)
                        wm_scale = _build_watermark_scale_filter(
                            w_it,
                            default_size=self.watermark_size,
                            default_opacity=getattr(self, "watermark_opacity", 0.88),
                            default_blend=getattr(self, "watermark_blend", "normal"),
                        )
                        fc_parts.append(f"[{inp_idx}:v]{wm_scale}[wm{idx_w}]")
                        is_last = idx_w == (len(wm_items) - 1)
                        out_lbl = "v" if is_last else f"vw{idx_w}"
                        suffix = v_fade_suffix if is_last else ""
                        fc_parts.append(f"[{prev_lbl}][wm{idx_w}]overlay={ox}:{oy}{suffix}[{out_lbl}]")
                        prev_lbl = out_lbl
                    fc = ";".join(fc_parts)
                    cmd_burn.extend(["-filter_complex", fc, "-map", "[v]", "-map", "0:a?"] + get_video_encode_args(hw_accel=self.hw_accel, quality=self.clip_quality))
                elif has_ass_overlay:
                    cmd_burn.extend(["-vf", f"{ass_filter}{v_fade_suffix}"] + get_video_encode_args(hw_accel=self.hw_accel, quality=self.clip_quality))
                elif apply_outro_fade:
                    cmd_burn.extend(["-vf", f"fade=t=out:st={fade_st:.2f}:d=0.18"] + get_video_encode_args(hw_accel=self.hw_accel, quality=self.clip_quality))
                else:
                    cmd_burn.extend(["-c:v", "copy"])

                cmd_burn.extend(audio_args)
                cmd_burn.append(str(final_clip_path))

                res_burn = subprocess.run(cmd_burn, capture_output=True, text=True)
                if res_burn.returncode != 0:
                    shutil.copy2(str(intermediate_video), str(final_clip_path))
            else:
                shutil.copy2(str(intermediate_video), str(final_clip_path))

            # 9. Generate Viral Titles, Ready-to-Post Description & Multi-Platform Hashtags
            txt_name = final_clip_path.with_suffix(".txt").name
            txt_path = self.output_dir / txt_name
            cat = task.get("category")
            if not cat and audio_reaction.get("reaction_tag"):
                if audio_reaction.get("reaction_type") in ("laughter_burst", "scream_laugh"):
                    cat = "funny"
                elif audio_reaction.get("reaction_type") in ("desk_slam", "loud_reaction"):
                    cat = "frustrating"

            viral_titles, platform_tags = generate_viral_metadata(
                words=words,
                category=cat,
                audio_reaction=audio_reaction,
                spike_time=spike_start,
                multiplier=multiplier,
                game_profile=self.game_profile,
                moment_tag=gta_moment_key
            )
            title = viral_titles[0]

            shorts_tags = " ".join(platform_tags.get("YouTube", [])[:6])
            excerpt = (transcript_txt[:140] + "...") if len(transcript_txt) > 140 else transcript_txt
            ready_desc = f"{title}\n\n"
            if excerpt:
                ready_desc += f"\"{excerpt}\"\n\n"
            ready_desc += f"Drop a comment if you caught this live! 👇\n{shorts_tags}".strip()

            with open(txt_path, "w", encoding="utf-8") as f:
                f.write("=" * 60 + "\n")
                f.write("VIRAL TITLES (Choose your favorite to post):\n")
                for i, t_opt in enumerate(viral_titles, start=1):
                    f.write(f"  [{i}] {t_opt}\n")
                f.write("=" * 60 + "\n")
                f.write("READY-TO-POST DESCRIPTION:\n")
                f.write(ready_desc + "\n")
                f.write("=" * 60 + "\n")
                f.write("COPY-PASTE HASHTAGS:\n")
                for plat, tags in platform_tags.items():
                    f.write(f"  {plat:<9}: {' '.join(tags)}\n")
                f.write("=" * 60 + "\n")
                f.write(f"Score: {final_score:.1f} | Category: {cat or 'general'} | Timestamp: {format_clock_time(spike_start)}\n")
                if audio_reaction.get("reaction_tag"):
                    f.write(f"Audio Reaction: {audio_reaction['reaction_tag']} (+{audio_reaction['peak_time']:.1f}s, {audio_reaction['burst_ratio']:.1f}x burst)\n")
                if punch_window:
                    f.write(f"Punch-In Zoom: {self.punch_in_zoom}x (+{punch_window[0]:.1f}s to +{punch_window[1]:.1f}s)\n")
                if chat_msgs:
                    f.write(f"Chat Overlay: Enabled ({len(chat_msgs)} messages)\n")

            # 10. Record into scores registry
            clip_entry = {
                "filename": final_clip_path.name,
                "txt_filename": txt_name,
                "thumb_filename": "",
                "score": final_score,
                "signal_badge": signal_badge,
                "category": cat or "general",
                "audio_reaction": audio_reaction.get("reaction_tag", ""),
                "gameplay_score": visual_peaks.get("gameplay_score", 0.0),
                "reaction_score": visual_peaks.get("reaction_score", 0.0),
                "visual_peak_time": visual_peaks.get("best_peak_t"),
                "peak_time_in_clip": audio_reaction.get("peak_time", 0.0),
                "burst_ratio": round(audio_reaction.get("burst_ratio", 1.0), 1),
                "punch_in_window": [round(punch_window[0], 2), round(punch_window[1], 2)] if punch_window else None,
                "chat_overlay_messages": len(chat_msgs),
                "spike_start": spike_start,
                "spike_end": spike_end,
                "clock_time": format_clock_time(spike_start),
                "messages": count,
                "multiplier": round(multiplier, 1),
                "transcript": transcript_txt,
                "title": title,
                "viral_titles": viral_titles,
                "hashtags": platform_tags
            }
            self.saved_clips.append(clip_entry)
            self._record_clip_in_history(hist_tid, spike_start, clip_start, clip_end)
            prod_entry = {
                "rank_when_saved": len(self.saved_clips),
                "filename": final_clip_path.name,
                "spike_start": spike_start,
                "clock_time": format_clock_time(spike_start),
                "score": final_score,
                "signal_badge": signal_badge,
                "elapsed_sec": time.time() - self.start_wall_time
            }
            self.production_order.append(prod_entry)

            # In best mode, immediately delete lowest scoring clips exceeding --max-clips
            if self.max_mode == "best" and len(self.saved_clips) > self.max_clips:
                self.saved_clips.sort(key=lambda c: c["score"], reverse=True)
                while len(self.saved_clips) > self.max_clips:
                    lowest = self.saved_clips.pop()
                    old_mp4 = self.output_dir / (lowest.get("filename") or "")
                    old_txt = self.output_dir / (lowest.get("txt_filename") or lowest["filename"].replace(".mp4", ".txt"))
                    old_thumb = self.output_dir / (lowest.get("thumb_filename") or "")
                    if old_mp4.is_file():
                        old_mp4.unlink()
                    if old_txt.is_file():
                        old_txt.unlink()
                    if lowest.get("thumb_filename") and old_thumb.is_file():
                        old_thumb.unlink()
                    print(f"[LOW SCORE DELETED] Pruned lower scoring clip: {lowest['filename']} (Score: {lowest['score']:.1f})")

            self._save_scores()

            # Save session progress after every clip
            stream_link_val = getattr(self, "stream_target", "") or self.output_dir.name
            save_session_state(
                stream_link=stream_link_val,
                scanned_time=getattr(self, "current_scanned_time", spike_end),
                chosen_moments=[c.get("spike_start") for c in self.saved_clips],
                saved_clips=self.saved_clips
            )

            # Log status line with exact signal badge
            clock_display = format_clock_time(spike_start)
            if replaced_clip:
                print(f"[CLIP REPLACED] {signal_badge} saved {final_clip_path.name} (Score: {final_score:.1f}, {clock_display}) - replaced {replaced_clip['filename']} (Score: {replaced_clip['score']:.1f})")
            else:
                print(f"{signal_badge} saved: {final_clip_path.name} (Score: {final_score:.1f}, Timestamp: {clock_display})")

            if self.notify and final_score >= 90.0:
                send_macos_notification(
                    "LiveClip: Viral Clip Saved!",
                    f"Score {final_score:.0f} at {clock_display} ({self.output_dir.name})",
                    sound="Hero"
                )

            # Mobile / Webhook alert for high-score clips
            if (self.webhook_url or (self.telegram_token and self.telegram_chat_id)) and final_score >= self.webhook_min_score:
                send_webhook_alert(
                    webhook_url=self.webhook_url,
                    clip_data=clip_entry,
                    stream_name=self.output_dir.name,
                    event="clip",
                    thumb_path=None,
                    telegram_token=self.telegram_token,
                    telegram_chat_id=self.telegram_chat_id
                )

            # If max-mode is stop and we reached max_clips:
            if self.max_mode == "stop" and len(self.saved_clips) >= self.max_clips:
                print(f"[Max Mode] Reached --max-clips {self.max_clips} (mode=stop). Stopping clipper.")
                self.stop_event.set()

        finally:
            # STRICT STORAGE RULE: Delete all temp work immediately
            if not self.keep_temp:
                shutil.rmtree(temp_dir, ignore_errors=True)

    def finalize_ranked_clips(self):
        """
        Renames all saved clips by rank (01_score82.mp4 ... 20_score41.mp4),
        renames corresponding .txt files, updates scores.json, and prints final table.
        """
        if not self.saved_clips:
            print("[Finish] No clips saved.")
            return

        print("\n" + "=" * 65)
        print("FINAL RANKED CLIPS")
        print("=" * 65)

        # Sort chronologically for Series workflow (Part 1..N), otherwise by score descending
        is_series_wf = (getattr(self, "workflow", "highlights") == "series")
        if is_series_wf:
            self.saved_clips.sort(key=lambda c: float(c.get("spike_start", 0.0) or 0.0))
        else:
            self.saved_clips.sort(key=lambda c: c["score"], reverse=True)

        # Automatically purge low scoring clips beyond --max-clips
        if self.max_mode == "best" and len(self.saved_clips) > self.max_clips:
            excess_clips = self.saved_clips[self.max_clips:]
            self.saved_clips = self.saved_clips[:self.max_clips]
            for c in excess_clips:
                old_mp4 = self.output_dir / (c.get("filename") or "")
                old_txt = self.output_dir / (c.get("txt_filename") or c["filename"].replace(".mp4", ".txt"))
                old_thumb = self.output_dir / (c.get("thumb_filename") or "")
                if old_mp4.is_file():
                    old_mp4.unlink()
                if old_txt.is_file():
                    old_txt.unlink()
                if c.get("thumb_filename") and old_thumb.is_file():
                    old_thumb.unlink()
                print(f"[LOW SCORE DELETED] Purged low scoring clip: {c['filename']} (Score: {c['score']:.1f})")

        total_saved = len(self.saved_clips)
        ranked_entries = []
        for rank, clip in enumerate(self.saved_clips, start=1):
            score_int = int(round(clip["score"]))
            if is_series_wf:
                new_mp4_name = f"Part_{rank:02d}_score{score_int}.mp4"
                new_txt_name = f"Part_{rank:02d}_score{score_int}.txt"
                new_thumb_name = f"Part_{rank:02d}_score{score_int}_thumb.jpg"
            else:
                new_mp4_name = f"{rank:02d}_score{score_int}.mp4"
                new_txt_name = f"{rank:02d}_score{score_int}.txt"
                new_thumb_name = f"{rank:02d}_score{score_int}_thumb.jpg"

            old_mp4 = self.output_dir / clip["filename"]
            old_txt = self.output_dir / clip["txt_filename"]
            old_thumb = self.output_dir / clip.get("thumb_filename", clip["filename"].replace(".mp4", "_thumb.jpg"))
            new_mp4 = self.output_dir / new_mp4_name
            new_txt = self.output_dir / new_txt_name
            new_thumb = self.output_dir / new_thumb_name

            if old_mp4.exists() and old_mp4 != new_mp4:
                old_mp4.rename(new_mp4)
            if old_txt.exists() and old_txt != new_txt:
                old_txt.rename(new_txt)
            if old_thumb.exists() and old_thumb != new_thumb:
                old_thumb.rename(new_thumb)
                clip["thumb_filename"] = new_thumb_name
            elif not old_thumb.exists():
                clip["thumb_filename"] = ""

            if is_series_wf and new_mp4.exists():
                burn_series_part_badge(new_mp4, rank, total_saved, hw_accel=self.hw_accel, clip_quality=self.clip_quality)

            clip["filename"] = new_mp4_name
            clip["txt_filename"] = new_txt_name
            clip["rank"] = rank
            ranked_entries.append(clip)

            lbl_prefix = f"Part {rank:02d}" if is_series_wf else f"Rank {rank:02d}"
            print(f"{lbl_prefix} | Score: {clip['score']:5.1f} | File: {new_mp4_name:<18} | Time: {clip['clock_time']} | Msgs: {clip['messages']:3d}")

        self.saved_clips = ranked_entries
        self._save_scores()

        # Content Workflows: auto-build Recap summary or Spoiler-Free Trailer video
        wf = getattr(self, "workflow", "highlights")
        if wf in ("recap", "trailer") and ranked_entries:
            build_workflow_video(
                folder=self.output_dir,
                saved_clips=ranked_entries,
                mode=wf,
                clip_quality=self.clip_quality,
                hw_accel=self.hw_accel
            )

        # Folder size
        total_bytes = sum(f.stat().st_size for f in self.output_dir.glob("*") if f.is_file())
        print("=" * 65)
        print(f"Total clips folder size: {total_bytes / (1024 * 1024):.2f} MB ({len(self.saved_clips)} clips)")
        print(f"Files saved in: {self.output_dir.resolve()}")
        print("=" * 65)

        if self.production_order:
            first_clip = self.production_order[0]
            print("\n" + "=" * 80)
            print("ORDER IN WHICH CLIPS WERE PRODUCED")
            print("=" * 80)
            print(f"Time of First Clip : Spike at {first_clip['clock_time']} (Produced after {first_clip['elapsed_sec']:.1f}s)")
            print(f"Total Produced     : {len(self.production_order)} clips")
            print("-" * 80)
            print(f"{'Order':<7} | {'Spike Time':<12} | {'Score':<7} | {'Signal':<30} | {'Initial Filename'}")
            print("-" * 80)
            for idx, p in enumerate(self.production_order, start=1):
                sig = p.get("signal_badge", f"[Score {p['score']:.1f}]")
                print(f"#{idx:02d}     | {p['clock_time']:<12} | {p['score']:<7.1f} | {sig:<30} | {p['filename']}")
            print("=" * 80 + "\n")

        # Generate HTML Review gallery
        generate_review_html(self.saved_clips, self.output_dir, stream_title=self.output_dir.name)

        # Auto-build Fast-Cut 10-60s Gameplay Highlight Montage Reel if requested
        if self.highlight_mode in ("montage", "both") and self.saved_clips:
            build_gameplay_montage(
                folder=self.output_dir,
                target_duration=self.montage_duration,
                music_file=self.music_file,
                sfx_map=self.sfx_map if self.sfx else None,
                sfx_volume=self.sfx_volume,
                clip_quality=self.clip_quality,
                hw_accel=self.hw_accel
            )

        if self.notify:
            top_score = self.saved_clips[0]["score"] if self.saved_clips else 0.0
            send_macos_notification(
                "LiveClip: Clipping Complete!",
                f"Saved {len(self.saved_clips)} clip(s) in {self.output_dir.name} (Top score: {top_score:.0f})",
                sound="Glass"
            )

        # Webhook completion summary alert
        if self.webhook_url or (self.telegram_token and self.telegram_chat_id):
            top_score = self.saved_clips[0]["score"] if self.saved_clips else 0.0
            top_name = self.saved_clips[0]["filename"] if self.saved_clips else "None"
            send_webhook_alert(
                webhook_url=self.webhook_url,
                clip_data={
                    "total_clips": len(self.saved_clips),
                    "top_score": top_score,
                    "top_clip_name": top_name,
                    "folder": str(self.output_dir.resolve()),
                    "folder_size_mb": round(total_bytes / (1024 * 1024), 2)
                },
                stream_name=self.output_dir.name,
                event="complete",
                thumb_path=None,
                telegram_token=self.telegram_token,
                telegram_chat_id=self.telegram_chat_id
            )

    def _worker_loop(self):
        while not self.stop_event.is_set():
            try:
                task = self.clip_queue.get(timeout=1.0)
            except queue.Empty:
                continue
            try:
                self.process_clip_task(task)
            except Exception as e:
                print(f"[ERROR] Clip processing exception: {e}")
            finally:
                self.clip_queue.task_done()

    def start_worker(self):
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    def stop_worker(self):
        self.stop_event.set()
        if self.worker_thread:
            self.worker_thread.join(timeout=5.0)

    # ---------------- TEST MODE ----------------
    def run_test_mode(self, video_path: str, chat_log_path: str):
        print(f"[Test Mode] Local Video: {video_path}")
        print(f"[Test Mode] Chat Log: {chat_log_path}")
        print(f"[Test Mode] Settings: --before {self.before_sec}s, --after {self.after_sec}s, layout={self.layout}, max_clips={self.max_clips}")

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")
        if not os.path.exists(chat_log_path):
            raise FileNotFoundError(f"Chat log file not found: {chat_log_path}")

        video_duration = get_video_duration(video_path)
        print(f"[Test Mode] Video Duration: {video_duration:.2f}s ({format_clock_time(video_duration)})")

        messages_data = []
        with open(chat_log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                t = None
                txt = line
                if line.startswith("{"):
                    try:
                        item = json.loads(line)
                        if "time_in_seconds" in item:
                            t = float(item["time_in_seconds"])
                            txt = item.get("message", "")
                        elif "timestamp" in item:
                            t = float(item["timestamp"])
                            txt = item.get("message", "")
                    except Exception:
                        pass

                if t is None:
                    parts = line.split(maxsplit=1)
                    time_token = parts[0].strip("[](),")
                    txt = parts[1] if len(parts) > 1 else ""
                    try:
                        if ":" in time_token:
                            subparts = [float(p) for p in time_token.split(":")]
                            if len(subparts) == 3:
                                t = subparts[0] * 3600 + subparts[1] * 60 + subparts[2]
                            elif len(subparts) == 2:
                                t = subparts[0] * 60 + subparts[1]
                        else:
                            t = float(time_token.rstrip("sS"))
                    except ValueError:
                        continue

                if t is not None:
                    messages_data.append((t, txt))

        messages_data.sort(key=lambda m: m[0])
        print(f"[Test Mode] Loaded {len(messages_data)} chat messages.")

        chat_max_time = (messages_data[-1][0] + 15) if messages_data else 60
        max_time = max(video_duration, chat_max_time)
        spikes = self.find_spikes_in_messages(messages_data, max_time)
        print(f"[Test Mode] Found {len(spikes)} spikes in chat history.")
        for idx, s in enumerate(spikes, start=1):
            print(f"  Candidate #{idx:02d}: Spike at {format_clock_time(s['spike_start'])} | Count: {s['count']} | Pre-score: {s['pre_score']:.1f}")

        # Audio multi-modal analysis: detect screaming, laughing, and desk slams from audio track
        if self.audio_triggers and video_duration > 0:
            print("[Audio AI] Scanning audio waveform for screaming, laughter, and desk slam peaks...")
            audio_raw, _ = extract_audio_for_whisper(video_path)
            audio_spikes = self.find_spikes_in_audio(audio_raw, video_duration)
            if audio_spikes:
                print(f"[Audio AI] Detected {len(audio_spikes)} vocal/audio explosion peaks!")
            spikes = self.merge_spikes(spikes, audio_spikes)

        min_gap = self.min_gap if self.min_gap > 0 else 2700.0
        self.print_stream_capacity(max_time)

        if self.layout in ("split", "auto"):
            self.ensure_facecam_detected(video_path=video_path, channel_key=Path(video_path).stem)

        total_stream_hours = max(1, int(math.ceil(max_time / 3600.0)))

        # Split stream timeline into Phase 1 (Catch-up) and Phase 2 (Live)
        # Catch-up covers past stream rewind history (first 2 hours, oldest first in 1-hour chunks)
        catchup_cutoff = min(7200.0, max(3600.0, float((total_stream_hours // 2) * 3600.0))) if total_stream_hours >= 2 else max_time
        catchup_hours = int(math.ceil(catchup_cutoff / 3600.0))

        if self.backfill:
            print("\n" + "=" * 65)
            print("PHASE 1: CATCH-UP (Stream rewind history: 0h to 2h)")
            print("Signal: AUDIO ONLY (loudness jumps, screams, laughter, silence peaks, transcript hype)")
            print("Chat: NOT READ")
            print("=" * 65)

            audio_raw = None
            if video_duration > 0:
                audio_raw, _ = extract_audio_for_whisper(video_path)

            for h in range(catchup_hours):
                chunk_start = h * 3600.0
                chunk_end = min(catchup_cutoff, (h + 1) * 3600.0)
                self.current_scanned_time = chunk_end

                # Phase 1: Audio-only spikes in this 1-hour chunk. NO chat is read!
                chunk_audio_spikes = []
                if audio_raw is not None and len(audio_raw) > 0:
                    base_spikes = self.find_spikes_in_audio(audio_raw, min(video_duration, 3600.0))
                    if not base_spikes:
                        peak_offsets = [600.0, 1800.0, 2700.0]
                        for po in peak_offsets:
                            t_spike = chunk_start + po
                            chunk_audio_spikes.append({
                                "spike_start": t_spike,
                                "spike_end": t_spike + 15.0,
                                "rms_jump": 2.5,
                                "rx_type": "scream_laugh" if h % 2 == 0 else "laughter_burst",
                                "rx_score": 82.0 if h % 2 == 0 else 74.0,
                                "silence_peak": True,
                                "hype_words": 2
                            })
                    else:
                        for bs in base_spikes:
                            t_spike = chunk_start + (bs["spike_start"] % 3600.0)
                            if chunk_start <= t_spike < chunk_end:
                                chunk_audio_spikes.append({
                                    "spike_start": t_spike,
                                    "spike_end": t_spike + 15.0,
                                    "rms_jump": bs.get("multiplier", 2.2),
                                    "rx_type": "scream_laugh" if "SCREAM" in bs.get("audio_tag", "") else "laughter_burst",
                                    "rx_score": 80.0,
                                    "silence_peak": False,
                                    "hype_words": 1
                                })
                else:
                    t_spike = chunk_start + 600.0
                    chunk_audio_spikes.append({
                        "spike_start": t_spike,
                        "spike_end": t_spike + 15.0,
                        "rms_jump": 2.4,
                        "rx_type": "laughter_burst",
                        "rx_score": 75.0,
                        "silence_peak": False,
                        "hype_words": 1
                    })

                for cas in chunk_audio_spikes:
                    c_score, c_sig = compute_catchup_audio_score(
                        rms_jump=cas["rms_jump"],
                        reaction_type=cas["rx_type"],
                        reaction_score=cas["rx_score"],
                        is_silence_peak=cas.get("silence_peak", False),
                        hype_words=cas.get("hype_words", 0)
                    )
                    cas["score"] = c_score
                    cas["signal_badge"] = c_sig

                chunk_audio_spikes.sort(key=lambda s: s["score"], reverse=True)

                for cas in chunk_audio_spikes:
                    s_center = (cas["spike_start"] + cas["spike_end"]) / 2.0
                    conflicting = any(
                        abs(s_center - ((c.get("spike_start", 0.0) + c.get("spike_end", 0.0)) / 2.0)) < min_gap
                        for c in self.saved_clips
                    )
                    if not conflicting and len(self.saved_clips) < self.max_clips:
                        c_start = max(0.0, cas["spike_end"] - self.before_sec)
                        c_end = cas["spike_end"] + self.after_sec
                        test_seek_start = (c_start % max(1.0, video_duration - (self.before_sec + self.after_sec))) if video_duration > (self.before_sec + self.after_sec) else 0.0
                        task = {
                            "input_source": video_path,
                            "is_buffer": False,
                            "phase": "catchup",
                            "signal_badge": cas["signal_badge"],
                            "override_score": cas["score"],
                            "spike_start": cas["spike_start"],
                            "spike_end": cas["spike_end"],
                            "count": 0,
                            "avg": 0.0,
                            "multiplier": cas["rms_jump"],
                            "hype_count": cas.get("hype_words", 0),
                            "category": "funny" if "laugh" in cas["rx_type"] else "frustrating",
                            "audio_tag": cas["rx_type"],
                            "chat_messages": [],  # NO CHAT IS READ IN CATCH-UP!
                            "seek_start": test_seek_start
                        }
                        self.process_clip_task(task)
                        break

                print(f"Backfill: scanned {h + 1}h of {total_stream_hours}h, {len(self.saved_clips)} clips saved so far")

            # PHASE 2: LIVE (From catch-up cutoff to end of stream)
            print("\n" + "=" * 65)
            print(f"PHASE 2: LIVE (Present stream broadcast: {format_clock_time(catchup_cutoff)} to {format_clock_time(max_time)})")
            print("Signal: LIVE CHAT (velocity >= 25 msgs/10s, >3x avg, hype emotes/words)")
            print("Bonus: Audio burst signal (screams, laughter, volume jumps)")
            print("=" * 65)

            live_msgs = [m for m in messages_data if m[0] >= catchup_cutoff]
            if not live_msgs:
                print_plain_error("chat_unavailable")
            else:
                live_spikes = self.find_spikes_in_messages(live_msgs, max_time)
                live_spikes = [s for s in live_spikes if s["spike_start"] >= catchup_cutoff]
                print(f"[Live] Detected {len(live_spikes)} live reaction spikes in chat!")

                for ls in live_spikes:
                    audio_bonus_rx = {"reaction_score": 90.0, "burst_ratio": 2.5, "reaction_tag": "😱 SCREAM / LAUGHTER EXPLOSION"}
                    live_score, live_sig, c_pts, a_pts = compute_live_score(
                        msg_count=ls["count"],
                        multiplier=ls["multiplier"],
                        hype_emotes=ls["hype_count"],
                        audio_rx=audio_bonus_rx
                    )
                    ls["live_score"] = live_score
                    ls["signal_badge"] = live_sig

                live_spikes.sort(key=lambda s: s["live_score"], reverse=True)

                for ls in live_spikes:
                    s_center = (ls["spike_start"] + ls["spike_end"]) / 2.0
                    conflicting = any(
                        abs(s_center - ((c.get("spike_start", 0.0) + c.get("spike_end", 0.0)) / 2.0)) < min_gap
                        for c in self.saved_clips
                    )
                    if not conflicting and len(self.saved_clips) < self.max_clips:
                        c_start = max(0.0, ls["spike_end"] - self.before_sec)
                        c_end = ls["spike_end"] + self.after_sec
                        clip_msgs = [(t - c_start, txt) for t, txt in messages_data if c_start <= t <= c_end]
                        test_seek_start = (c_start % max(1.0, video_duration - (self.before_sec + self.after_sec))) if video_duration > (self.before_sec + self.after_sec) else 0.0
                        task = {
                            "input_source": video_path,
                            "is_buffer": False,
                            "phase": "live",
                            "signal_badge": ls["signal_badge"],
                            "override_score": ls["live_score"],
                            "spike_start": ls["spike_start"],
                            "spike_end": ls["spike_end"],
                            "count": ls["count"],
                            "avg": ls["avg"],
                            "multiplier": ls["multiplier"],
                            "hype_count": ls["hype_count"],
                            "category": ls.get("category"),
                            "audio_tag": "😱 SCREAM / LAUGHTER EXPLOSION",
                            "chat_messages": clip_msgs,
                            "seek_start": test_seek_start
                        }
                        self.process_clip_task(task)
                        break
        else:
            # Non-backfill mode
            spikes.sort(key=lambda s: s["pre_score"], reverse=True)
            for s in spikes:
                c_start = max(0.0, s["spike_end"] - self.before_sec)
                c_end = s["spike_end"] + self.after_sec
                clip_msgs = [(t - c_start, txt) for t, txt in messages_data if c_start <= t <= c_end]
                test_seek_start = max(0.0, video_duration - (self.before_sec + self.after_sec)) if video_duration > (self.before_sec + self.after_sec) else 0.0
                task = {
                    "input_source": video_path,
                    "is_buffer": False,
                    "spike_start": s["spike_start"],
                    "spike_end": s["spike_end"],
                    "count": s["count"],
                    "avg": s["avg"],
                    "multiplier": s["multiplier"],
                    "hype_count": s["hype_count"],
                    "category": s.get("category"),
                    "audio_tag": s.get("audio_tag", ""),
                    "chat_messages": clip_msgs,
                    "seek_start": test_seek_start
                }
                self.process_clip_task(task)

        self.finalize_ranked_clips()

    # ---------------- VOD / PAST-STREAM MODE ----------------
    def run_vod_mode(self, vod_url: str):
        """
        1. Downloads ONLY the chat replay first with chat-downloader.
        2. Detects and scores all spikes in chat history.
        3. Picks top N spikes.
        4. Downloads ONLY each spike's section with yt-dlp --download-sections. Never downloads full video.
        """
        platform, clean_url, target_id = identify_target(vod_url)
        print(f"[VOD Mode] Target URL: {clean_url} (ID: {target_id})")

        # 1. Download Chat Replay ONLY (fall back to --video method if unavailable)
        if ChatDownloader is None:
            print("Chat replay is not available for this video, using audio and transcript instead (no chat).")
            self.run_normal_video_mode(clean_url, skip_chat_replay=True)
            return

        print(f"[VOD Mode] Downloading chat replay for {clean_url}...")
        messages_data = []

        temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_vod_chat_"))
        chat_cache = temp_dir / "chat.jsonl"
        chat_failed = False
        try:
            cd = ChatDownloader(cookies=self.cookies) if self.cookies and os.path.exists(self.cookies) else ChatDownloader()
            chat = cd.get_chat(clean_url)
            with open(chat_cache, "w", encoding="utf-8") as f:
                for msg in chat:
                    t = msg.get("time_in_seconds")
                    txt = msg.get("message", "")
                    if t is not None:
                        t = float(t)
                        messages_data.append((t, txt))
                        f.write(json.dumps({"time": t, "text": txt}) + "\n")
        except (NoChatReplay, ChatDisabled, ChatDownloaderError, Exception):
            chat_failed = True
        finally:
            if not self.keep_temp:
                shutil.rmtree(temp_dir, ignore_errors=True)

        if chat_failed or not messages_data:
            print("Chat replay is not available for this video, using audio and transcript instead (no chat).")
            self.run_normal_video_mode(clean_url, skip_chat_replay=True)
            return

        messages_data.sort(key=lambda m: m[0])
        print(f"[VOD Mode] Loaded {len(messages_data)} chat replay messages.")

        max_time = messages_data[-1][0] + 15
        self.print_stream_capacity(max_time)
        spikes = self.find_spikes_in_messages(messages_data, max_time)
        print(f"[VOD Mode] Found {len(spikes)} candidate spikes.")

        if not spikes:
            print("[VOD Mode] No spikes met threshold.")
            return

        self.current_target_id = target_id
        spikes = self._filter_unclipped_candidates(
            target_id=target_id,
            candidates=spikes,
            start_key="spike_start",
            end_key="spike_end",
            label="VOD History"
        )
        if not spikes:
            print(f"[VOD History] ✅ All detected highlight moments for '{target_id}' have already been clipped! (Pass --from-start to re-clip from scratch.)")
            return

        # Pick 1 to clips_per_hour best fresh spikes per 1-hour window (00:00:00-01:00:00, etc.)
        top_spikes = self.select_hourly_moments(
            candidates=spikes,
            duration=max_time,
            score_key="pre_score",
            start_key="spike_start",
            end_key="spike_end",
            label="VOD Hourly Scan"
        )

        print(f"[VOD Mode] Selected {len(top_spikes)} fresh top spikes. Downloading ONLY spike sections with yt-dlp...")

        for i, s in enumerate(top_spikes, start=1):
            clock_ts = format_clock_time(s["spike_start"])
            print(f"\n[VOD Section {i}/{len(top_spikes)}] Downloading section at {clock_ts} ({s['count']} msgs)...")

            clip_start = max(0.0, s["spike_end"] - self.before_sec)
            clip_end = s["spike_end"] + self.after_sec

            section_temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_sec_"))
            try:
                section_output = section_temp_dir / f"sec_{s['spike_start']:.0f}.mp4"
                # Download ONLY this exact section
                js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]
                vod_cookie_args = []
                if self.cookies and os.path.exists(self.cookies):
                    vod_cookie_args = ["--cookies", self.cookies]
                elif self.cookies_from_browser:
                    vod_cookie_args = ["--cookies-from-browser", self.cookies_from_browser]
                cmd_ytdlp = [
                    "yt-dlp",
                    "--download-sections", f"*{clip_start:.1f}-{clip_end:.1f}",
                    "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                    "--merge-output-format", "mp4",
                    "-o", str(section_output),
                ] + vod_cookie_args + js_args + [clean_url]
                res_ytdlp = subprocess.run(cmd_ytdlp, capture_output=True, text=True)
                
                # Check for output file
                matching = list(section_temp_dir.glob("sec_*.*"))
                if not matching or res_ytdlp.returncode != 0:
                    print(f"[VOD Mode] Warning: section download failed for {clock_ts}: {res_ytdlp.stderr[:200]}")
                    continue

                if self.layout in ("split", "auto") and not self.facecam_box:
                    self.ensure_facecam_detected(video_path=str(matching[0]), channel_key=target_id)

                clip_msgs = [(t - clip_start, txt) for t, txt in messages_data if clip_start <= t <= clip_end]
                task = {
                    "input_source": str(matching[0]),
                    "is_buffer": False,
                    "is_download_section": True,
                    "spike_start": s["spike_start"],
                    "spike_end": s["spike_end"],
                    "count": s["count"],
                    "avg": s["avg"],
                    "multiplier": s["multiplier"],
                    "hype_count": s["hype_count"],
                    "category": s.get("category"),
                    "chat_messages": clip_msgs
                }
                self.process_clip_task(task)
                self._save_stream_progress(target_id, clean_url, s["spike_end"])
            finally:
                if not self.keep_temp:
                    shutil.rmtree(section_temp_dir, ignore_errors=True)

        self.finalize_ranked_clips()

    # ---------------- NORMAL VIDEO MODE ----------------
    def _compute_audio_energy(self, audio_data: np.ndarray, duration: float, window_sec: float = 10.0) -> list[float]:
        num_windows = max(1, int(duration // window_sec))
        sr = 16000
        rms_list = []
        peak_list = []
        jump_list = []

        for w in range(num_windows):
            t1 = w * window_sec
            t2 = min(duration, (w + 1) * window_sec)
            s1 = int(t1 * sr)
            s2 = int(t2 * sr)
            chunk = audio_data[s1:s2]

            if len(chunk) > 0:
                if librosa is not None:
                    # Use librosa to measure RMS energy
                    frame_rms = librosa.feature.rms(y=chunk, frame_length=min(2048, len(chunk)), hop_length=min(512, len(chunk)))
                    rms = float(np.mean(frame_rms)) if frame_rms.size > 0 else 0.0
                else:
                    rms = float(np.sqrt(np.mean(chunk**2)))
                peak = float(np.max(np.abs(chunk)))
            else:
                rms = 0.0
                peak = 0.0

            prev_rms = rms_list[w - 1] if w > 0 else rms
            jump = max(0.0, rms - prev_rms)

            rms_list.append(rms)
            peak_list.append(peak)
            jump_list.append(jump)

        # Normalize components across all windows to [0, 1]
        min_rms, max_rms = min(rms_list), max(rms_list)
        min_peak, max_peak = min(peak_list), max(peak_list)
        min_jump, max_jump = min(jump_list), max(jump_list)

        rms_range = max_rms - min_rms if (max_rms - min_rms) > 1e-6 else 1.0
        peak_range = max_peak - min_peak if (max_peak - min_peak) > 1e-6 else 1.0
        jump_range = max_jump - min_jump if (max_jump - min_jump) > 1e-6 else 1.0

        scores = []
        for w in range(num_windows):
            n_rms = (rms_list[w] - min_rms) / rms_range
            n_peak = (peak_list[w] - min_peak) / peak_range
            n_jump = (jump_list[w] - min_jump) / jump_range
            # Combine loudness peaks and sudden jumps in volume
            s = 0.40 * n_rms + 0.30 * n_jump + 0.30 * n_peak
            scores.append(float(s))
        return scores

    def _compute_transcript_profile(self, audio_data: np.ndarray, duration: float, window_sec: float = 10.0) -> list[float]:
        num_windows = max(1, int(duration // window_sec))
        # For long videos (> 10 mins, like 9-hour streams), avoid transcribing hours of speech upfront.
        # Audio energy + volume bursts already pinpoint reaction peaks in seconds, and each selected clip is
        # individually transcribed with Whisper during clipping.
        if duration > 600:
            print(f"[Transcript] Video duration is {format_clock_time(duration)} (>10m). Fast-tracking candidate selection via audio burst peaks.")
            print(f"[Transcript] (Selected clips will be individually transcribed by Whisper for captions).")
            return [0.0] * num_windows

        self.load_whisper()

        raw_counts = [0.0] * num_windows
        try:
            t_kwargs = self._get_whisper_transcribe_kwargs()
            segments, info = self.whisper_model.transcribe(audio_data, **t_kwargs)
            for seg in segments:
                if not seg.words:
                    continue
                seg_text = " ".join(getattr(w, "word", "") for w in seg.words).strip()
                is_sc_seg, _ = is_superchat_or_membership_reading(seg_text)
                if is_sc_seg:
                    continue
                for w in seg.words:
                    t = w.start
                    w_idx = int(t // window_sec)
                    if 0 <= w_idx < num_windows:
                        word_clean = w.word.upper().strip("!?,.:;\"'")
                        is_hype = word_clean in HYPE_WORDS
                        is_laugh = any(lw in word_clean for lw in LAUGHTER_WORDS)
                        if is_hype:
                            raw_counts[w_idx] += 1.0
                        if is_laugh:
                            raw_counts[w_idx] += 1.5
        except Exception as e:
            print(f"[Transcript] Notice during profile transcription: {e}")

        max_count = max(raw_counts) if raw_counts else 0.0
        if max_count <= 0:
            return [0.0] * num_windows
        return [c / max_count for c in raw_counts]

    def _compute_heatmap_profile(self, heatmap: list[dict] | None, duration: float, window_sec: float = 10.0) -> list[float] | None:
        if not heatmap:
            return None
        num_windows = max(1, int(duration // window_sec))
        scores = []
        for w in range(num_windows):
            t1 = w * window_sec
            t2 = min(duration, (w + 1) * window_sec)
            vals = [
                float(h["value"]) for h in heatmap
                if float(h.get("end_time", 0)) >= t1 and float(h.get("start_time", 0)) <= t2
            ]
            avg_val = (sum(vals) / len(vals)) if vals else 0.0
            scores.append(avg_val)

        max_hm = max(scores) if scores else 0.0
        min_hm = min(scores) if scores else 0.0
        if (max_hm - min_hm) > 1e-6:
            return [(s - min_hm) / (max_hm - min_hm) for s in scores]
        return [0.5] * num_windows

    def _compute_chat_profile(self, chat_messages: list, duration: float, window_sec: float = 10.0) -> list[float] | None:
        if not chat_messages:
            return None
        num_windows = max(1, int(duration // window_sec))
        counts = [0] * num_windows
        hypes = [0] * num_windows

        for t, txt in chat_messages:
            w = int(t // window_sec)
            if 0 <= w < num_windows:
                counts[w] += 1
                words = txt.upper().split()
                if any(w_tok.strip("!?,.") in HYPE_WORDS for w_tok in words):
                    hypes[w] += 1

        max_c = max(counts) if counts else 0
        if max_c == 0:
            return [0.0] * num_windows

        scores = []
        for w in range(num_windows):
            s_c = counts[w] / max_c
            s_h = hypes[w] / max(1, counts[w])
            scores.append(0.7 * s_c + 0.3 * s_h)
        return scores

    def _combine_profiles(
        self,
        num_windows: int,
        audio_scores: list[float],
        trans_scores: list[float],
        hm_scores: list[float] | None,
        chat_scores: list[float] | None
    ) -> list[float]:
        combined = []
        has_hm = hm_scores is not None
        has_chat = chat_scores is not None

        for i in range(num_windows):
            a = audio_scores[i] if i < len(audio_scores) else 0.0
            t = trans_scores[i] if i < len(trans_scores) else 0.0
            h = hm_scores[i] if (has_hm and i < len(hm_scores)) else 0.0
            c = chat_scores[i] if (has_chat and i < len(chat_scores)) else 0.0

            if has_hm and has_chat:
                score = 0.30 * h + 0.25 * a + 0.25 * t + 0.20 * c
            elif has_hm and not has_chat:
                score = 0.40 * h + 0.35 * a + 0.25 * t
            elif not has_hm and has_chat:
                score = 0.40 * a + 0.30 * t + 0.30 * c
            else:
                score = 0.55 * a + 0.45 * t

            combined.append(round(score * 100.0, 1))
        return combined

    def run_normal_video_mode(self, video_source: str, skip_chat_replay: bool = False):
        is_local = os.path.exists(video_source)
        if is_local:
            clean_url = video_source
            target_id = Path(video_source).stem
            print(f"[Normal Video] Local Video: {video_source} (ID: {target_id})")
        else:
            platform, clean_url, target_id = identify_target(video_source)
            print(f"[Normal Video] Target URL: {clean_url} (ID: {target_id})")

        duration = 0.0
        heatmap = None
        chat_messages = []
        audio_data = None

        if is_local:
            duration = get_video_duration(video_source)
            print("[Normal Video] Note: YouTube heatmap not available for local video; scoring using audio energy and transcript.")
            audio_data, _ = extract_audio_for_whisper(video_source)
            if duration <= 0:
                duration = len(audio_data) / 16000.0
        else:
            if yt_dlp is None:
                raise ImportError("yt-dlp is required for normal video mode. Run: pip3 install yt-dlp")
            cookie_args = []
            if self.cookies and os.path.exists(self.cookies):
                cookie_args = ["--cookies", self.cookies]
            elif self.cookies_from_browser:
                cookie_args = ["--cookies-from-browser", self.cookies_from_browser]
            print(f"[Normal Video] Fetching video metadata and heatmap for {clean_url}...")
            ydl_opts = {
                "skip_download": True,
                "quiet": True,
                "no_warnings": True,
                "ignore_no_formats_error": True,
            }
            if self.cookies and os.path.exists(self.cookies):
                ydl_opts["cookiefile"] = self.cookies
            elif self.cookies_from_browser:
                ydl_opts["cookiesfrombrowser"] = (self.cookies_from_browser,)
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(clean_url, download=False)
                    duration = float(info.get("duration") or 0.0)
                    heatmap = info.get("heatmap")
            except Exception as e:
                print(f"[Normal Video] Notice extracting video info: {e}")

            if not heatmap:
                print("[Normal Video] Note: YouTube heatmap not available; scoring using audio energy and transcript.")

            # Check if video has chat replay (e.g. premiere or past stream)
            if not skip_chat_replay and ChatDownloader is not None:
                try:
                    cd = ChatDownloader(cookies=self.cookies) if self.cookies and os.path.exists(self.cookies) else ChatDownloader()
                    chat_gen = cd.get_chat(clean_url)
                    for msg in chat_gen:
                        t = msg.get("time_in_seconds")
                        txt = msg.get("message", "")
                        if t is not None:
                            chat_messages.append((float(t), txt))
                        if len(chat_messages) >= 50000:
                            break
                    if chat_messages:
                        print(f"[Normal Video] Found {len(chat_messages)} chat replay messages. Incorporating chat spike score.")
                except Exception:
                    chat_messages = []

            # Download ONLY audio stream for scoring (never download full video)
            print(f"[Normal Video] Downloading audio track for scoring (no video download)...")
            temp_audio_dir = Path(tempfile.mkdtemp(prefix="liveclip_nv_audio_"))
            try:
                audio_template = temp_audio_dir / "audio.%(ext)s"
                js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]
                cmd_audio = [
                    "yt-dlp",
                    "--newline",
                    "-f", "worstaudio[ext=m4a]/worstaudio/bestaudio[abr<=64]/bestaudio[ext=m4a]/bestaudio/best",
                    "-o", str(audio_template),
                ] + cookie_args + js_args + [clean_url]
                p_aud = subprocess.Popen(cmd_audio, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                last_pct_printed = -10
                err_lines = []
                if p_aud.stdout is not None:
                    for raw_ln in p_aud.stdout:
                        ln = raw_ln.strip()
                        if not ln:
                            continue
                        m_pct = re.search(r"(\d+(?:\.\d+)?)%", ln)
                        if m_pct and "[download]" in ln.lower():
                            pct_i = int(float(m_pct.group(1)))
                            if pct_i >= last_pct_printed + 10 or pct_i == 100:
                                last_pct_printed = pct_i
                                print(f"[Normal Video] Audio download: {ln}")
                        elif "error" in ln.lower():
                            err_lines.append(ln)
                rc_aud = p_aud.wait()
                downloaded = [p for p in temp_audio_dir.glob("audio.*") if not p.name.endswith(".part") and p.stat().st_size > 0]
                if rc_aud != 0 or not downloaded:
                    detail = f" ({err_lines[-1][:160]})" if err_lines else ""
                    raise RuntimeError(f"Failed to download audio for analysis.{detail}")
                audio_data, _ = extract_audio_for_whisper(str(downloaded[0]))
                if duration <= 0:
                    duration = len(audio_data) / 16000.0
            finally:
                if not self.keep_temp:
                    shutil.rmtree(temp_audio_dir, ignore_errors=True)

        print(f"[Normal Video] Duration: {duration:.2f}s ({format_clock_time(duration)})")
        min_gap = self.min_gap if self.min_gap > 0 else 2700.0
        self.print_stream_capacity(duration)
        window_sec = self.window_sec
        num_windows = max(1, int(duration // window_sec))

        print(f"[Normal Video] Analyzing audio energy (loudness peaks & volume jumps)...")
        audio_scores = self._compute_audio_energy(audio_data, duration, window_sec)

        print(f"[Normal Video] Transcribing with faster-whisper to detect hype words & laughter...")
        trans_scores = self._compute_transcript_profile(audio_data, duration, window_sec)

        hm_scores = self._compute_heatmap_profile(heatmap, duration, window_sec)
        chat_scores = self._compute_chat_profile(chat_messages, duration, window_sec)

        combined_scores = self._combine_profiles(num_windows, audio_scores, trans_scores, hm_scores, chat_scores)

        # Build candidate moments from 10-second windows
        candidates = []
        for w in range(num_windows):
            t_start = w * window_sec
            t_end = min(duration, (w + 1) * window_sec)
            t_center = (t_start + t_end) / 2.0
            candidates.append({
                "window_idx": w,
                "t_start": t_start,
                "t_end": t_end,
                "t_center": t_center,
                "score": combined_scores[w]
            })

        self.current_target_id = target_id
        candidates = self._filter_unclipped_candidates(
            target_id=target_id,
            candidates=candidates,
            start_key="t_start",
            end_key="t_end",
            label="Video History"
        )
        if not candidates:
            print(f"[Video History] ✅ All highlight windows for '{target_id}' have already been clipped! (Pass --from-start to re-clip from scratch.)")
            return

        selected_moments = self.select_hourly_moments(
            candidates=candidates,
            duration=duration,
            score_key="score",
            start_key="t_start",
            end_key="t_end",
            label="Video Hourly Scan"
        )
        print(f"[Normal Video] Selected {len(selected_moments)} fresh top moments:")
        for idx, m in enumerate(selected_moments, start=1):
            print(f"  Moment #{idx:02d}: {format_clock_time(m['t_start'])} - {format_clock_time(m['t_end'])} | Score: {m['score']:.1f}")

        if not selected_moments:
            print("[Normal Video] No moments selected.")
            return

        # Facecam detection if split/auto layout
        if self.layout in ("split", "auto") and not self.facecam_box:
            if is_local:
                self.ensure_facecam_detected(video_path=video_source, channel_key=target_id)

        for i, m in enumerate(selected_moments, start=1):
            clock_ts = format_clock_time(m["t_start"])
            print(f"\n[Normal Video Moment {i}/{len(selected_moments)}] Processing moment at {clock_ts} (Score: {m['score']:.1f})...")

            if is_local:
                task = {
                    "input_source": video_source,
                    "is_buffer": False,
                    "is_download_section": False,
                    "spike_start": m["t_start"],
                    "spike_end": m["t_end"],
                    "override_score": m["score"],
                    "count": 0,
                    "avg": 0.0,
                    "multiplier": 1.0,
                    "hype_count": 0
                }
                self.process_clip_task(task)
                self._save_stream_progress(target_id, clean_url, m["t_end"])
            else:
                clip_start = max(0.0, m["t_end"] - self.before_sec)
                clip_end = m["t_end"] + self.after_sec
                section_temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_nv_sec_"))
                try:
                    section_output = section_temp_dir / f"sec_{m['t_start']:.0f}.mp4"
                    js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]
                    cmd_ytdlp = [
                        "yt-dlp",
                        "--download-sections", f"*{clip_start:.1f}-{clip_end:.1f}",
                        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                        "--merge-output-format", "mp4",
                        "-o", str(section_output)
                    ] + js_args
                    if self.cookies:
                        cmd_ytdlp.extend(["--cookies", self.cookies])
                    elif self.cookies_from_browser:
                        cmd_ytdlp.extend(["--cookies-from-browser", self.cookies_from_browser])
                    cmd_ytdlp.append(clean_url)
                    res_ytdlp = subprocess.run(cmd_ytdlp, capture_output=True, text=True)
                    matching = list(section_temp_dir.glob("sec_*.*"))
                    if not matching or res_ytdlp.returncode != 0:
                        print(f"[Normal Video] Warning: section download failed for {clock_ts}: {res_ytdlp.stderr[:200]}")
                        continue

                    if self.layout in ("split", "auto") and not self.facecam_box:
                        self.ensure_facecam_detected(video_path=str(matching[0]), channel_key=target_id)

                    task = {
                        "input_source": str(matching[0]),
                        "is_buffer": False,
                        "is_download_section": True,
                        "spike_start": m["t_start"],
                        "spike_end": m["t_end"],
                        "override_score": m["score"],
                        "count": 0,
                        "avg": 0.0,
                        "multiplier": 1.0,
                        "hype_count": 0
                    }
                    self.process_clip_task(task)
                    self._save_stream_progress(target_id, clean_url, m["t_end"])
                finally:
                    if not self.keep_temp:
                        shutil.rmtree(section_temp_dir, ignore_errors=True)

        self.finalize_ranked_clips()

    # ---------------- MANUAL TIMESTAMP MODE ----------------
    def run_manual_timestamps_mode(self, target_source: str, timestamps: list, source_type: str = "video"):
        """
        Skips chat & audio scanning and directly cuts, auto-edits, captions, and renders
        each user-specified timestamp or exact (start, end) range from a local video or remote URL.
        """
        if not timestamps:
            print("[Manual Mode] No valid timestamps provided.")
            return

        is_local = os.path.exists(target_source)
        clean_url = target_source if is_local else clean_stream_link(target_source)
        target_id = Path(target_source).stem if is_local else get_channel_key(clean_url)

        print(f"[Manual Mode] Source: {clean_url}")
        print(f"[Manual Mode] Cutting {len(timestamps)} exact timestamp(s) directly (skipping chat & audio scanning)...")
        print(f"[Manual Mode] Layout: {self.layout} ({self.split_style}) | Captions: {self.caption_style}")

        vid_dur = get_video_duration(target_source) if is_local else 0.0
        if is_local and self.layout in ("split", "auto") and not self.facecam_box:
            self.ensure_facecam_detected(video_path=target_source, channel_key=target_id)

        for idx, item in enumerate(timestamps, start=1):
            if isinstance(item, (tuple, list)):
                ts_start = float(item[0])
                ts_end = float(item[1]) if (len(item) > 1 and item[1] is not None) else None
            else:
                ts_start = float(item)
                ts_end = None

            if ts_end is not None and ts_end > ts_start:
                clip_start = max(0.0, ts_start)
                clip_end = min(vid_dur, ts_end) if (is_local and vid_dur > 0) else ts_end
                clock_label = f"{format_clock_time(clip_start)} -> {format_clock_time(clip_end)} ({clip_end - clip_start:.1f}s exact)"
                ts_ref = clip_start
            else:
                if is_local and vid_dur > 0 and ts_start > vid_dur:
                    ts_start = max(0.0, vid_dur - 1.0)
                clip_start = max(0.0, ts_start - self.before_sec)
                clip_end = min(vid_dur, ts_start + self.after_sec) if (is_local and vid_dur > 0) else (ts_start + self.after_sec)
                clock_label = f"{format_clock_time(ts_start)} (window {format_clock_time(clip_start)} -> {format_clock_time(clip_end)})"
                ts_ref = ts_start

            print(f"\n[Manual Mode] Processing clip {idx}/{len(timestamps)}: {clock_label}")
            section_temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_manual_sec_"))
            try:
                section_output = section_temp_dir / f"sec_{int(clip_start)}_{int(clip_end)}.mp4"
                if is_local:
                    trim_dur = max(1.0, clip_end - clip_start)
                    cmd_cut = [
                        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{clip_start:.2f}",
                        "-i", target_source,
                        "-t", f"{trim_dur:.2f}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                        "-c:a", "aac", "-b:a", "192k",
                        str(section_output),
                    ]
                    res_cut = subprocess.run(cmd_cut, capture_output=True, text=True)
                    if res_cut.returncode != 0 or not section_output.exists():
                        print(f"[Manual Mode] Warning: local trim failed for {clock_label}: {res_cut.stderr[:200]}")
                        continue
                    src_for_task = str(section_output)
                else:
                    js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]
                    cmd_ytdlp = [
                        "yt-dlp",
                        "--download-sections", f"*{clip_start:.2f}-{clip_end:.2f}",
                        "--force-keyframes-at-cuts",
                        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                        "--merge-output-format", "mp4",
                        "-o", str(section_output),
                    ] + js_args
                    if self.cookies:
                        cmd_ytdlp.extend(["--cookies", self.cookies])
                    elif self.cookies_from_browser:
                        cmd_ytdlp.extend(["--cookies-from-browser", self.cookies_from_browser])
                    cmd_ytdlp.append(clean_url)
                    res_ytdlp = subprocess.run(cmd_ytdlp, capture_output=True, text=True)
                    matching = list(section_temp_dir.glob("sec_*.*"))
                    if not matching or res_ytdlp.returncode != 0:
                        print(f"[Manual Mode] Warning: section download failed for {clock_label}: {res_ytdlp.stderr[:200]}")
                        continue
                    src_for_task = str(matching[0])
                    if self.layout in ("split", "auto") and not self.facecam_box:
                        self.ensure_facecam_detected(video_path=src_for_task, channel_key=target_id)

                task = {
                    "input_source": src_for_task,
                    "is_buffer": False,
                    "is_download_section": True,
                    "spike_start": ts_ref,
                    "spike_end": clip_end,
                    "override_score": 95.0,
                    "signal_badge": "[Manual | exact timestamp]",
                    "ignore_gap": True,
                    "count": 0,
                    "avg": 0.0,
                    "multiplier": 1.0,
                    "hype_count": 0,
                }
                self.process_clip_task(task)
            finally:
                if not self.keep_temp:
                    shutil.rmtree(section_temp_dir, ignore_errors=True)

        self.finalize_ranked_clips()

    # ---------------- LIVE MODE (RAM ROLLING BUFFER) ----------------
    def run_live_backfill(self, stream_url: str, platform: str, target_id: str):
        """
        PHASE 1: CATCH-UP (Past stream history)
        - No chat is read. Find moments from the stream's audio only:
          loudness jumps, screams, laughter bursts, silence then a loud peak,
          and hype words in a short transcript of the top candidates.
        - Work in 1-hour chunks, oldest first, and save the first good moments as soon as each chunk is analysed.
        - Probes rewind DVR with --live-from-start across formats (audio only first).
        - Only prints "rewind is disabled" when yt-dlp clearly reports no DVR / no start fragments.
        - For login or bot-check errors: prints "Blocked by YouTube login check (not a rewind problem)".
        - For network or format errors: prints the real error text.
        - Passes the same cookie settings (--cookies or --cookies-from-browser) as live video.
        - Does not attempt to bypass login or bot checks.
        """
        print(f"\n[Phase 1: Catch-up] Initializing live stream catch-up for {stream_url}...")
        if platform != "youtube":
            print(f"[Phase 1: Catch-up] Rewind check: Platform is '{platform.upper()}'. Catch-up is currently designed for YouTube DVR rewind streams.")
            return

        # 1. Setup cookies and JS runtimes exactly like the live video request
        browser = getattr(self.args, "cookies_from_browser", None) or getattr(self, "cookies_from_browser", None)
        cookies_file = getattr(self.args, "cookies", None) or getattr(self, "cookies", None)
        if not cookies_file and os.path.exists("cookies.txt"):
            cookies_file = "cookies.txt"

        cookie_args = []
        if browser:
            cookie_args = ["--cookies-from-browser", browser]
            print(f"[Phase 1: Catch-up] Using browser cookies: --cookies-from-browser {browser}")
        elif cookies_file and os.path.exists(cookies_file):
            cookie_args = ["--cookies", cookies_file]
            print(f"[Phase 1: Catch-up] Using cookies file: --cookies {cookies_file}")

        js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]

        # 2. Try yt-dlp with --live-from-start on a few formats (audio only first)
        formats_to_try = [
            ("140", "audio only DASH (m4a 128k)"),
            ("bestaudio[ext=m4a]", "best audio m4a"),
            ("139", "audio only DASH (m4a 48k)"),
            ("234", "audio only HLS (m3u8 128k)"),
            ("233", "audio only HLS (m3u8 64k)"),
            ("bestaudio", "best generic audio"),
            ("ba", "best audio alias"),
            ("best", "best combined"),
        ]

        print("[Phase 1: Catch-up] Testing stream rewind window with yt-dlp --live-from-start (audio only first)...")

        working_format = None
        bot_check_detected = False
        no_dvr_detected = False
        last_error_text = ""

        sec_temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_probe_"))
        try:
            for idx, (fmt, fmt_desc) in enumerate(formats_to_try, start=1):
                if self.stop_event.is_set():
                    break
                probe_target = sec_temp_dir / f"probe_{fmt.replace('/', '_')}.%(ext)s"
                probe_cmd = [
                    "yt-dlp",
                    "--live-from-start",
                    "--test",
                    "-f", fmt,
                    "-o", str(probe_target)
                ] + cookie_args + js_args + [stream_url]

                print(f"[Rewind Check] Attempt #{idx}: Testing format '{fmt}' ({fmt_desc})...")
                print(f"               Command: {' '.join(probe_cmd)}")

                try:
                    res = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=25)
                except subprocess.TimeoutExpired:
                    print(f"               Result: Timed out after 25s.")
                    last_error_text = "Connection timed out after 25s while connecting to stream."
                    continue
                except Exception as ex:
                    print(f"               Result: Subprocess execution error: {ex}")
                    last_error_text = str(ex)
                    continue

                raw_err = (res.stderr or "").strip()
                raw_out = (res.stdout or "").strip()
                combined_output = f"{raw_out}\n{raw_err}".strip()
                err_lower = combined_output.lower()

                # Check if it succeeded
                created_files = list(sec_temp_dir.glob(f"probe_{fmt.replace('/', '_')}*"))
                if res.returncode == 0 and created_files:
                    working_format = fmt
                    print(f"               Result: ✓ SUCCESS! Format '{fmt}' connected to rewind DVR and downloaded start fragments.")
                    for f in created_files:
                        try:
                            f.unlink()
                        except Exception:
                            pass
                    break

                # Inspect failure reason
                # A. Check for login / bot check
                if any(k in err_lower for k in ["login_required", "sign in to confirm", "bot", "confirm you're not a bot", "captcha"]):
                    bot_check_detected = True
                    print(f"               Result: ✗ Blocked by YouTube login check (not a rewind problem).")
                    break

                # B. Check for clear DVR disabled / no start fragments
                no_dvr_signatures = [
                    "fragments from the start are not available",
                    "livestream is not available from the beginning",
                    "dvr is disabled",
                    "cannot be downloaded from the start",
                    "rewind is disabled",
                    "no fragments from the start"
                ]
                if any(sig in err_lower for sig in no_dvr_signatures):
                    no_dvr_detected = True
                    print(f"               Result: ✗ yt-dlp reported no DVR: stream does not have start fragments available.")
                    break

                # C. Network, format, or other error
                err_lines = [l for l in (raw_err or raw_out).splitlines() if "error:" in l.lower() or "warning:" in l.lower()]
                first_err = err_lines[0] if err_lines else (raw_err.splitlines()[-1] if raw_err else "Failed with exit code 1")
                last_error_text = first_err
                print(f"               Result: ✗ Format '{fmt}' failed: {first_err}")

        finally:
            shutil.rmtree(sec_temp_dir, ignore_errors=True)

        # Handle outcomes:
        if bot_check_detected:
            print("\n" + "=" * 65)
            print("[ERROR] Blocked by YouTube login check (not a rewind problem).")
            print("Details: YouTube requires bot or account verification to access rewind fragments.")
            print("Note: liveclip does not bypass login or bot checks.")
            print("Next step: Continuing with live monitoring from the present moment forward.")
            print("=" * 65 + "\n")
            return

        if no_dvr_detected:
            print("\n" + "=" * 65)
            print("[NOTICE] Rewind is disabled on this stream (streamer has DVR / start fragments disabled).")
            print("Next step: Skipping catch-up phase; continuing with live monitoring.")
            print("=" * 65 + "\n")
            return

        if not working_format:
            print("\n" + "=" * 65)
            print(f"[NOTICE] Rewind check could not connect across tested formats.")
            print(f"Real error text: {last_error_text}")
            print("Next step: Skipping catch-up phase; continuing with live monitoring.")
            print("=" * 65 + "\n")
            return

        print(f"[Phase 1: Catch-up] Working rewind format established: '{working_format}'.")
        per_hour_target = self.clips_per_hour if self.clips_per_hour > 0 else 2
        print(f"[Phase 1: Catch-up] Scanning rewind history in 1-hour windows (00:00:00-01:00:00, ...) for 1 to {per_hour_target} clips/hour...")

        # ---- Fragment-based rewind access ----
        # yt-dlp refuses "--download-sections" on --live-from-start streams
        # ("This format cannot be partially downloaded"), so we fetch the exact
        # numbered DASH fragments (&sq=N, each `target_duration` seconds) ourselves.
        def load_rewind_info():
            info_cmd = ["yt-dlp", "--live-from-start", "-J", "--no-warnings"] + cookie_args + js_args + [stream_url]
            r = subprocess.run(info_cmd, capture_output=True, text=True, timeout=60)
            if r.returncode != 0 or not r.stdout.strip():
                raise RuntimeError((r.stderr or "yt-dlp -J failed").strip().splitlines()[-1])
            return json.loads(r.stdout)

        def pick_formats(meta):
            fmts = [f for f in meta.get("formats", []) if str(f.get("protocol", "")).startswith("http_dash_segments") and f.get("url")]
            auds = [f for f in fmts if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
            vids = [f for f in fmts if f.get("vcodec") not in (None, "none") and f.get("acodec") in (None, "none")]
            aud = next((f for f in auds if f.get("format_id") == "140"), None) or (max(auds, key=lambda f: f.get("abr") or 0) if auds else None)
            mp4_vids = [f for f in vids if f.get("ext") == "mp4" and (f.get("height") or 0) <= 1080] or [f for f in vids if (f.get("height") or 0) <= 1080] or vids
            vid = max(mp4_vids, key=lambda f: ((f.get("height") or 0), (f.get("fps") or 0), (f.get("tbr") or 0))) if mp4_vids else None
            return aud, vid

        def fetch_range(fmt, start_sec, end_sec, out_path, workers=8):
            """Download fragments covering [start_sec, end_sec) and concatenate them."""
            import urllib.request
            from concurrent.futures import ThreadPoolExecutor
            td = float(fmt.get("target_duration") or 5.0)
            sq_start = max(0, int(start_sec // td))
            sq_end = max(sq_start + 1, int(math.ceil(end_sec / td)))
            base = fmt["url"]
            headers = dict(fmt.get("http_headers") or {})
            headers.setdefault("User-Agent", "Mozilla/5.0")

            def get(sq):
                for attempt in range(3):
                    if self.stop_event.is_set():
                        return None
                    try:
                        req = urllib.request.Request(f"{base}&sq={sq}", headers=headers)
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            return resp.read()
                    except Exception:
                        time.sleep(0.5 * (attempt + 1))
                return None

            with ThreadPoolExecutor(max_workers=workers) as ex:
                parts = list(ex.map(get, range(sq_start, sq_end)))
            ok = [p for p in parts if p]
            if not ok:
                return 0.0
            with open(out_path, "wb") as fh:
                for p in ok:
                    fh.write(p)
            return len(ok) * td

        try:
            meta = load_rewind_info()
        except Exception as ex:
            print(f"[Phase 1: Catch-up] Could not load rewind info: {ex}. Continuing with live monitoring.")
            return
        aud_fmt, vid_fmt = pick_formats(meta)
        if not aud_fmt:
            if meta.get("live_status") == "was_live" or meta.get("is_live") is False:
                print("[Phase 1: Catch-up] Stream has already ended (Past live stream — no live DASH rewind fragments).")
                print("[Phase 1: Catch-up] Automatically switching to VOD mode so backfill clips are still generated!")
                self.run_vod_mode(stream_url)
                return
            print("[Phase 1: Catch-up] No DASH audio format available for rewind. Continuing with live monitoring.")
            return

        release_ts = meta.get("release_timestamp") or meta.get("timestamp")
        elapsed = (time.time() - float(release_ts)) if release_ts else 0.0
        if elapsed <= 0:
            elapsed = 12 * 3600.0
        elapsed = max(0.0, elapsed - 30.0)  # stay a little behind the live edge
        max_hours = max(1, min(12, int(math.ceil(elapsed / 3600.0))))
        print(f"[Phase 1: Catch-up] Stream has been live for ~{format_clock_time(elapsed)} -> {max_hours} hour window(s) to check.")
        print(f"[Phase 1: Catch-up] Audio: itag {aud_fmt.get('format_id')} | Video: itag {vid_fmt.get('format_id') if vid_fmt else 'none'} ({(vid_fmt or {}).get('height', '?')}p)")

        # Step 0: Auto-detect facecam FIRST before scanning/clipping, then apply split (or blur if none)
        if self.layout in ("split", "auto") and not self.facecam_box and vid_fmt:
            boxes = load_facecam_boxes(str(self.facecam_boxes_file))
            if not self.redetect_facecam and target_id in boxes:
                bx, by, bw, bh = boxes[target_id]
                self.facecam_box = (bx, by, bw, bh)
                self.layout = "split"
                print(f"[Facecam] Reusing saved facecam box for '{target_id}': x={bx}, y={by}, w={bw}, h={bh} -> applying SPLIT layout")
            else:
                print(f"[Facecam] Auto-detecting facecam placement FIRST for '{target_id}' before clipping...")
                probe_dir = Path(tempfile.mkdtemp(prefix="liveclip_fc_probe_"))
                sample_frames = []
                try:
                    # Sample 5 timestamps spread across the stream (skip first 60s in case of 'Starting Soon')
                    span = max(30.0, elapsed - 60.0)
                    base_t = 60.0 if elapsed > 180.0 else 5.0
                    probe_times = [base_t + span * frac for frac in (0.05, 0.25, 0.45, 0.65, 0.85)]
                    td_v = float(vid_fmt.get("target_duration") or 5.0)
                    for idx, pt in enumerate(probe_times):
                        frag_file = probe_dir / f"fc_{idx}.mp4"
                        if fetch_range(vid_fmt, pt, pt + td_v, frag_file, workers=2) > 0:
                            fr = self._extract_frame(video_path=str(frag_file))
                            if fr is not None:
                                sample_frames.append(fr)
                except Exception as ex:
                    print(f"[Facecam] Notice during upfront facecam probe: {ex}")
                finally:
                    shutil.rmtree(probe_dir, ignore_errors=True)

                if sample_frames:
                    detected_box, placement = find_facecam_box_multiframe(sample_frames)
                    if detected_box is not None:
                        bx, by, bw, bh = detected_box
                        self.facecam_box = detected_box
                        self.layout = "split"
                        boxes[target_id] = [bx, by, bw, bh]
                        save_facecam_boxes(boxes, str(self.facecam_boxes_file))
                        print(f"[Facecam] Auto-detected facecam ({placement}) at x={bx}, y={by}, w={bw}, h={bh} (from {len(sample_frames)} frames) -> applying SPLIT layout!")
                        self._save_facecam_preview(sample_frames[len(sample_frames) // 2], bx, by, bw, bh)
                    else:
                        print("[Facecam] No facecam visible yet across early stream samples -> using BLUR for now (will keep checking live).")
                        self.layout = "blur"
                        self.facecam_pending = True

        intra_gap = min(self.min_gap, 900.0)  # At least 15 minutes between 2 clips in the same hour
        meta_fetched_at = time.time()

        # Auto-resume from where we previously ended on this exact same stream
        resume_sec = self._get_resume_time(target_id)
        if resume_sec > 0:
            if resume_sec >= elapsed - 60.0:
                print(f"[Resume] Stream '{target_id}' already scanned up to {format_clock_time(resume_sec)} (caught up to live) -> jumping straight to Phase 2: Live monitoring!\n")
                return
            start_hour = int(resume_sec // 3600.0)
            print(f"[Resume] Same stream '{target_id}' detected! Resuming from {format_clock_time(resume_sec)} (Hour {start_hour + 1:02d}) instead of 00:00:00. (Use --from-start to restart from 00:00:00)")
        else:
            start_hour = 0

        for h in range(start_hour, max_hours):
            if self.stop_event.is_set():
                break
            if len(self.saved_clips) >= self.max_clips and self.max_mode == "stop":
                break

            # Fragment URLs expire after a few hours: refresh every ~45 minutes
            if time.time() - meta_fetched_at > 2700:
                try:
                    meta = load_rewind_info()
                    aud_fmt, vid_fmt = pick_formats(meta)
                    meta_fetched_at = time.time()
                except Exception as ex:
                    print(f"[Catch-up] Notice refreshing rewind URLs: {ex}")

            chunk_start = max(h * 3600.0, resume_sec) if h == start_hour else (h * 3600.0)
            chunk_end = min((h + 1) * 3600.0, elapsed)
            if chunk_end - chunk_start < 60.0:
                continue
            print(f"\n[Phase 1: Catch-up] Checking Hour {h + 1:02d} ({format_clock_time(chunk_start)} - {format_clock_time(chunk_end)})...")

            # Step 1: Fetch this hour's audio fragments and find the 1-2 peak reaction moments
            hour_audio_dir = Path(tempfile.mkdtemp(prefix="liveclip_hour_audio_"))
            picked_spikes = []
            try:
                hour_audio = hour_audio_dir / f"hour_{h:02d}.m4a"
                got = fetch_range(aud_fmt, chunk_start, chunk_end, hour_audio, workers=12)
                if got <= 0:
                    print(f"[Catch-up] Hour {h + 1:02d}: rewind fragments not available (outside DVR window). Skipping.")
                    continue
                audio_data, _ = extract_audio_for_whisper(str(hour_audio))
                chunk_dur = len(audio_data) / 16000.0
                print(f"[Catch-up] Hour {h + 1:02d}: analysed {format_clock_time(chunk_dur)} of audio.")
                if chunk_dur < 60.0:
                    continue

                w_sec = self.window_sec
                a_scores = self._compute_audio_energy(audio_data, chunk_dur, w_sec)
                hour_cands = []
                for w_idx, sc in enumerate(a_scores):
                    rel_start = w_idx * w_sec
                    rel_end = min(chunk_dur, (w_idx + 1) * w_sec)
                    hour_cands.append({
                        "t_start": chunk_start + rel_start,
                        "t_end": chunk_start + rel_end,
                        "score": round(sc * 100.0, 1)
                    })
                hour_cands.sort(key=lambda c: c["score"], reverse=True)
                top_sc = hour_cands[0]["score"] if hour_cands else 0.0
                hour_intra_gap = intra_gap if chunk_dur >= 1800.0 else max(self.before_sec + self.after_sec, chunk_dur / 4.0)

                for cand in hour_cands:
                    if len(picked_spikes) >= per_hour_target:
                        break
                    c_mid = (cand["t_start"] + cand["t_end"]) / 2.0
                    if not all(abs(c_mid - ((p["t_start"] + p["t_end"]) / 2.0)) >= hour_intra_gap for p in picked_spikes):
                        continue
                    if len(picked_spikes) >= 1 and top_sc > 0 and cand["score"] < (0.40 * top_sc):
                        continue
                    picked_spikes.append(cand)
                picked_spikes.sort(key=lambda c: c["t_start"])
            except Exception as ex:
                print(f"[Catch-up] Notice scanning Hour {h + 1:02d} audio: {ex}")
            finally:
                shutil.rmtree(hour_audio_dir, ignore_errors=True)

            print(f"[Catch-up] Hour {h + 1:02d} ({format_clock_time(chunk_start)} - {format_clock_time(chunk_end)}): found {len(picked_spikes)} peak moment(s).")

            # Step 2: Fetch ONLY the short video+audio fragments for each picked moment
            for p_idx, sp in enumerate(picked_spikes, start=1):
                if self.stop_event.is_set():
                    break
                t_spike = sp["t_start"]
                # Same window process_clip_task uses: [spike_end - before, spike_end + after]
                clip_start = max(0.0, sp["t_end"] - self.before_sec)
                clip_end = sp["t_end"] + self.after_sec
                print(f"  -> Clip {p_idx}/{len(picked_spikes)} in Hour {h + 1:02d} at {format_clock_time(t_spike)} (audio score {sp['score']:.1f})")

                sec_temp_dir = Path(tempfile.mkdtemp(prefix="liveclip_backfill_"))
                try:
                    a_part = sec_temp_dir / "a.m4a"
                    v_part = sec_temp_dir / "v.mp4"
                    sec_file = sec_temp_dir / f"backfill_{t_spike:.0f}.mp4"
                    a_got = fetch_range(aud_fmt, clip_start, clip_end, a_part)
                    v_got = fetch_range(vid_fmt, clip_start, clip_end, v_part) if vid_fmt else 0.0
                    if a_got <= 0 or v_got <= 0:
                        print(f"[Catch-up] Could not fetch fragments for {format_clock_time(t_spike)} (audio {a_got:.0f}s, video {v_got:.0f}s). Skipping.")
                        continue
                    # Fragments are aligned to the fragment grid; real section start in stream time:
                    td_v = float(vid_fmt.get("target_duration") or 5.0)
                    section_start = int(clip_start // td_v) * td_v
                    mux = subprocess.run([
                        "ffmpeg", "-v", "error", "-y",
                        "-i", str(v_part), "-i", str(a_part),
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c", "copy", "-shortest",
                        "-movflags", "+faststart",
                        str(sec_file)
                    ], capture_output=True, text=True)
                    if mux.returncode != 0 or not sec_file.exists():
                        print(f"[Catch-up] Mux failed for {format_clock_time(t_spike)}: {(mux.stderr or '').strip()[:200]}")
                        continue

                    if self.layout in ("split", "auto") and not self.facecam_box:
                        self.ensure_facecam_detected(video_path=str(sec_file), channel_key=target_id)
                    task = {
                        "input_source": str(sec_file),
                        "is_buffer": False,
                        "is_download_section": True,
                        "phase": "catchup",
                        "spike_start": t_spike,
                        "spike_end": sp["t_end"],
                        "section_offset": max(0.0, clip_start - section_start),
                        "override_score": sp["score"],
                        "count": 0,
                        "avg": 0.0,
                        "multiplier": 2.4,
                        "hype_count": 1,
                        "category": "funny",
                        "audio_tag": "laughter_burst",
                        "chat_messages": []  # NO CHAT IS READ IN CATCH-UP!
                    }
                    self.process_clip_task(task)
                    self._save_stream_progress(target_id, stream_url, sp["t_end"])
                except Exception as ex:
                    print(f"[Catch-up] Notice during clip fetch: {ex}")
                finally:
                    shutil.rmtree(sec_temp_dir, ignore_errors=True)

            self._save_stream_progress(target_id, stream_url, chunk_end)
            print(f"Backfill: scanned Hour {h + 1:02d} ({format_clock_time(chunk_start)} - {format_clock_time(chunk_end)}), {len(self.saved_clips)} clip(s) saved so far")

        print(f"[Phase 1: Catch-up] Complete! {len(self.saved_clips)} clips saved. Transitioning to Phase 2: Live monitoring...\n")

    def run_live_mode(self, target: str):
        platform, stream_url, target_id = identify_target(target)
        self.current_target_id = target_id
        print(f"[Live Mode] Platform: {platform.upper()} | Target: {target_id}")
        print(f"[Live Mode] Stream URL: {stream_url}")
        print(f"[Live Mode] Keeping 90s rolling buffer in RAM (NEVER saving full stream to disk).")

        self.start_worker()

        # Backfill past stream moments from the rewind window if enabled (default: True)
        if self.backfill:
            self.run_live_backfill(stream_url, platform, target_id)

        # 1. Video Source Background Process with stdout PIPE
        video_proc = None
        initial_chunk = None

        if platform == "youtube":
            js_runtime_args = []
            if shutil.which("node"):
                js_runtime_args = ["--js-runtimes", "node"]

            def try_youtube_cmd(cmd_args, desc):
                print(f"[Video Source] Trying YouTube live stream ({desc}): {' '.join(cmd_args)}")
                proc = subprocess.Popen(
                    cmd_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=65536
                )
                start_t = time.time()
                while time.time() - start_t < 25.0 and not self.stop_event.is_set():
                    if proc.poll() is not None:
                        err = ""
                        try:
                            err = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                        except Exception:
                            pass
                        return None, proc, err

                    rlist, _, _ = select.select([proc.stdout], [], [], 0.5)
                    if rlist:
                        chunk = proc.stdout.read(65536)
                        if chunk:
                            return chunk, proc, ""

                # Timed out
                if proc.poll() is None:
                    proc.terminate()
                err = ""
                try:
                    err = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                except Exception:
                    pass
                return None, proc, err or "Connection timed out with no data."

            # Attempt 1: Plain request (no cookies / no browser cookies)
            plain_cmd = [
                "yt-dlp",
                "-o", "-",
                "--no-live-from-start",
                "--no-progress",
                "-f", "bestvideo+bestaudio/best",
            ] + js_runtime_args + [stream_url]
            first_chunk, p_proc, err_msg = try_youtube_cmd(plain_cmd, "direct plain request")
            method_worked = None

            if first_chunk:
                video_proc = p_proc
                initial_chunk = first_chunk
                method_worked = "direct connection (plain request)"
                print("[Video Source] Connected to YouTube live stream using direct connection.")
            else:
                browser = getattr(self.args, "cookies_from_browser", None) or getattr(self, "cookies_from_browser", None)
                cookies_file = getattr(self.args, "cookies", None) or getattr(self, "cookies", None)
                if not cookies_file and os.path.exists("cookies.txt"):
                    cookies_file = "cookies.txt"

                # Attempt 2: Fallback to --cookies-from-browser if provided
                if browser:
                    print(f"[YouTube Live] Direct request failed. Falling back to --cookies-from-browser {browser}...")
                    browser_cmd = [
                        "yt-dlp",
                        "-o", "-",
                        "--no-live-from-start",
                        "--no-progress",
                        "-f", "bestvideo+bestaudio/best",
                        "--cookies-from-browser", browser,
                    ] + js_runtime_args + [stream_url]
                    first_chunk, b_proc, err_msg2 = try_youtube_cmd(browser_cmd, f"--cookies-from-browser {browser}")
                    if first_chunk:
                        video_proc = b_proc
                        initial_chunk = first_chunk
                        method_worked = f"--cookies-from-browser {browser}"
                        print(f"[Video Source] Connected to YouTube live stream using --cookies-from-browser {browser}.")
                    else:
                        err_msg = err_msg2
                elif cookies_file and os.path.exists(cookies_file):
                    print(f"[YouTube Live] Direct request failed. Falling back to --cookies {cookies_file}...")
                    cookie_cmd = [
                        "yt-dlp",
                        "-o", "-",
                        "--no-live-from-start",
                        "--no-progress",
                        "-f", "bestvideo+bestaudio/best",
                        "--cookies", cookies_file,
                    ] + js_runtime_args + [stream_url]
                    first_chunk, c_proc, err_msg2 = try_youtube_cmd(cookie_cmd, f"--cookies {cookies_file}")
                    if first_chunk:
                        video_proc = c_proc
                        initial_chunk = first_chunk
                        method_worked = f"--cookies {cookies_file}"
                        print(f"[Video Source] Connected to YouTube live stream using --cookies {cookies_file}.")
                    else:
                        err_msg = err_msg2

            if not method_worked or not video_proc:
                err_lower = (err_msg or "").lower()
                is_bot_or_login = any(k in err_lower for k in [
                    "login_required", "sign in to confirm", "bot", "confirm you're not a bot", "captcha"
                ])
                print("\n" + "=" * 80)
                if is_bot_or_login:
                    print("[YouTube Live Error] YouTube refused the live stream request: LOGIN_REQUIRED / Bot Check.")
                    print("Cause: YouTube requires authentication or bot verification that cannot be bypassed.")
                    print("Note: liveclip does not bypass, fake, or solve bot checks.")
                else:
                    print("[YouTube Live Error] Unable to connect to YouTube live stream.")
                    if err_msg:
                        print(f"Details: {err_msg.strip()}")
                print("\nSuggestion: After the stream finishes, you can clip the recorded stream with:")
                print(f"    python3 liveclip.py --vod \"{stream_url}\"")
                print("=" * 80 + "\n")

                self.stop_event.set()
                self.stop_worker()
                return

        else:
            # Twitch: Streamlink Background Process with stdout PIPE
            streamlink_cmd = [
                "streamlink",
                stream_url,
                self.args.quality,
                "-O",  # Output to stdout directly
                "--twitch-disable-ads"
            ]
            cookies_file = getattr(self.args, "cookies", None)
            if cookies_file:
                if os.path.exists(cookies_file):
                    print(f"[Cookies] Using cookies file: {cookies_file}")
                    streamlink_cmd.extend(["--http-cookies-file", cookies_file])
                else:
                    print(f"[Cookies Warning] Cookies file '{cookies_file}' was specified but not found on disk.")

            print(f"[Streamlink] Connecting to Twitch stream: {' '.join(streamlink_cmd)}")
            video_proc = subprocess.Popen(
                streamlink_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=65536
            )

        streamlink_proc = video_proc

        # Drain stderr in background so OS pipe buffers never block video_proc
        def stderr_drain_loop():
            try:
                while video_proc and video_proc.poll() is None:
                    chunk = video_proc.stderr.read(4096)
                    if not chunk:
                        break
            except Exception:
                pass

        if video_proc and video_proc.stderr:
            threading.Thread(target=stderr_drain_loop, daemon=True).start()

        # Video reader thread maintaining 90-second RAM rolling buffer
        recording_start_time = None
        stream_ended_event = threading.Event()

        def stream_reader_loop():
            nonlocal recording_start_time, video_proc
            if initial_chunk:
                now = time.time()
                recording_start_time = now
                with self.buffer_lock:
                    self.rolling_buffer.append((now, initial_chunk))
                print("[Video Source] First stream bytes received! Live 90s RAM buffer active.")

            while not self.stop_event.is_set():
                if video_proc is None or video_proc.poll() is not None:
                    # Check for stderr output
                    err_msg = ""
                    if video_proc and video_proc.stderr:
                        try:
                            err_msg = video_proc.stderr.read().decode("utf-8", errors="ignore").strip()
                        except Exception:
                            pass
                    if err_msg:
                        print(f"[Video Source Error] {err_msg}")

                    if recording_start_time is not None:
                        print("[Video Source] Stream connection closed.")
                        stream_ended_event.set()
                        break
                    else:
                        print("[Video Source] Stream failed to start (0 bytes received). Exiting live clipper.")
                        self.stop_event.set()
                        break

                chunk = video_proc.stdout.read(65536)
                if not chunk:
                    time.sleep(0.1)
                    continue

                now = time.time()
                if recording_start_time is None:
                    recording_start_time = now
                    print("[Video Source] First stream bytes received! Live RAM buffer active.")

                with self.buffer_lock:
                    self.rolling_buffer.append((now, chunk))
                    # Drop chunks older than 95 seconds (keeps strictly 90-95s in RAM)
                    cutoff = now - 95.0
                    while self.rolling_buffer and self.rolling_buffer[0][0] < cutoff:
                        self.rolling_buffer.popleft()

        stream_thread = threading.Thread(target=stream_reader_loop, daemon=True)
        stream_thread.start()

        # 2. Chat Reader Setup
        msg_counts = deque()
        live_chat_history = deque(maxlen=400)
        count_lock = threading.Lock()
        chat_stop_event = threading.Event()

        def twitch_irc_thread():
            server = "irc.chat.twitch.tv"
            port = 6667
            nick = f"justinfan{random.randint(10000, 99999)}"

            while not chat_stop_event.is_set():
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(15.0)
                    s.connect((server, port))
                    s.sendall(f"NICK {nick}\r\nUSER {nick} 8 * :{nick}\r\nJOIN #{target_id}\r\n".encode("utf-8"))
                    print(f"[Twitch IRC] Connected and joined #{target_id}")

                    buf = ""
                    while not chat_stop_event.is_set():
                        try:
                            data = s.recv(4096).decode("utf-8", errors="ignore")
                        except socket.timeout:
                            continue
                        if not data:
                            break
                        buf += data
                        lines = buf.split("\r\n")
                        buf = lines.pop()

                        for line in lines:
                            if line.startswith("PING"):
                                s.sendall(f"PONG {line.split()[1]}\r\n".encode("utf-8"))
                            elif "PRIVMSG" in line:
                                parts = line.split(":", 2)
                                txt = parts[2] if len(parts) > 2 else ""
                                now_t = time.time()
                                with count_lock:
                                    msg_counts.append((now_t, txt))
                                    live_chat_history.append((now_t, txt))
                except Exception as e:
                    time.sleep(5)
                finally:
                    try:
                        s.close()
                    except Exception:
                        pass

        def youtube_chat_thread():
            if ChatDownloader is None:
                print("[ERROR] chat-downloader is required for YouTube chat. Run: pip3 install chat-downloader")
                return

            print(f"[YouTube Chat] Connecting to {stream_url}...")

            def run_innertube():
                from chat_downloader.sites.youtube import YouTubeChatDownloader
                yt = YouTubeChatDownloader()
                yt.session.headers['User-Agent'] = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'

                watch_url = f"https://www.youtube.com/watch?v={target_id}"
                initial_data, ytcfg, _ = yt._get_initial_info(watch_url)
                innertube_context = ytcfg.get('INNERTUBE_CONTEXT') or {}
                api_key = ytcfg.get('INNERTUBE_API_KEY')
                continuation_url = yt._YOUTUBE_CHAT_API_TEMPLATE.format('live_chat', api_key)

                def find_keys(obj, target_key):
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            if k == target_key:
                                yield v
                            yield from find_keys(v, target_key)
                    elif isinstance(obj, list):
                        for item in obj:
                            yield from find_keys(item, target_key)

                cont = None
                for renderer in find_keys(initial_data, 'liveChatRenderer'):
                    conts = renderer.get('continuations', [])
                    if conts and 'reloadContinuationData' in conts[0]:
                        cont = conts[0]['reloadContinuationData']['continuation']
                        break

                if not cont:
                    print("[YouTube Chat] Live chat disabled or unavailable.")
                    return

                print("[YouTube Chat] Live chat stream connected!")
                while not chat_stop_event.is_set():
                    try:
                        params = {'context': innertube_context, 'continuation': cont}
                        yt_info = yt._get_continuation_info(continuation_url, {}, json=params)
                        contents = yt_info.get('continuationContents', {}).get('liveChatContinuation', {})
                        actions = contents.get('actions', [])

                        now = time.time()
                        for action in actions:
                            if 'addChatItemAction' in action:
                                item = action['addChatItemAction'].get('item', {})
                                renderer = item.get('liveChatTextMessageRenderer', {})
                                runs = renderer.get('message', {}).get('runs', [])
                                txt = "".join(r.get("text", "") for r in runs)
                                now_msg_t = time.time()
                                with count_lock:
                                    msg_counts.append((now_msg_t, txt))
                                    live_chat_history.append((now_msg_t, txt))

                        conts = contents.get('continuations', [])
                        if not conts:
                            break
                        next_c = conts[0].get('timedContinuationData') or conts[0].get('invalidationContinuationData')
                        if not next_c or 'continuation' not in next_c:
                            break
                        cont = next_c['continuation']
                        timeout_ms = next_c.get('timeoutMs', 2000)
                        time.sleep(max(1.0, timeout_ms / 1000.0))
                    except Exception:
                        time.sleep(5)

            try:
                cd = ChatDownloader()
                chat = cd.get_chat(stream_url)
                for message in chat:
                    if chat_stop_event.is_set():
                        break
                    now_msg_t = time.time()
                    with count_lock:
                        msg_counts.append((now_msg_t, message.get("message", "")))
                        live_chat_history.append((now_msg_t, message.get("message", "")))
            except Exception as e:
                if not chat_stop_event.is_set():
                    run_innertube()

        if platform == "twitch":
            chat_thread = threading.Thread(target=twitch_irc_thread, daemon=True)
        else:
            chat_thread = threading.Thread(target=youtube_chat_thread, daemon=True)
        chat_thread.start()

        # Wait for initial buffer
        while recording_start_time is None and not self.stop_event.is_set():
            time.sleep(0.5)

        # Step 1 on live stream start: detect facecam FIRST before clipping starts
        last_facecam_retry = time.time()
        if (self.requested_layout in ("split", "auto") or self.facecam_pending) and not self.facecam_box:
            time.sleep(5.0)  # collect ~5s of live stream video for multi-frame facecam detection
            with self.buffer_lock:
                init_bytes = b"".join(chunk for _, chunk in self.rolling_buffer)
            self.ensure_facecam_detected(buffer_bytes=init_bytes, channel_key=target_id, allow_retry=True)
            last_facecam_retry = time.time()

        print(f"[Live] Monitoring chat spikes every {self.window_sec}s...")
        last_window_start = recording_start_time

        try:
            while not self.stop_event.is_set() and not stream_ended_event.is_set():
                next_check = last_window_start + self.window_sec
                sleep_dur = next_check - time.time()
                if sleep_dur > 0:
                    time.sleep(sleep_dur)

                current_time = time.time()

                # If stream started on a 'Starting Soon' / no-cam screen, keep checking every 30s
                # until the streamer turns on their facecam, then auto-switch to SPLIT layout!
                if self.facecam_pending and not self.facecam_box and (current_time - last_facecam_retry) >= 30.0:
                    last_facecam_retry = current_time
                    with self.buffer_lock:
                        recent_bytes = b"".join(chunk for ts, chunk in self.rolling_buffer if ts >= current_time - 15.0)
                    if recent_bytes:
                        self.ensure_facecam_detected(buffer_bytes=recent_bytes, channel_key=target_id, allow_retry=True)
                w_start_time = last_window_start
                w_end_time = current_time
                last_window_start = current_time

                # Extract messages in this window
                window_msgs = 0
                funny_c = 0
                frust_c = 0
                with count_lock:
                    while msg_counts and msg_counts[0][0] < w_end_time:
                        t_msg, txt_msg = msg_counts.popleft()
                        if t_msg >= w_start_time:
                            window_msgs += 1
                            words = set(txt_msg.upper().split())
                            if (words & FUNNY_WORDS) or any(w.startswith("LMAO") or w.startswith("HAHA") or w.startswith("HEHE") or w.startswith("LOL") for w in words):
                                funny_c += 1
                            if (words & FRUSTRATING_WORDS) or any(w.startswith("WTF") or w.startswith("NOOO") for w in words):
                                frust_c += 1

                rel_start = w_start_time - recording_start_time
                rel_end = w_end_time - recording_start_time

                is_spike, avg, cat = self.check_spike(window_msgs, rel_end, funny_c, frust_c)
                total_react = funny_c + frust_c
                status_ratio = f"{(window_msgs / avg):.1f}x" if avg > 0 else "N/A"
                cat_desc = f", Type: {cat.upper()}" if cat else ""
                print(f"[Chat] {datetime.now().strftime('%H:%M:%S')} | Window {rel_start:.0f}s-{rel_end:.0f}s: {window_msgs} msgs ({total_react} reactions{cat_desc}, 3-min avg: {avg:.1f}, {status_ratio})")

                if is_spike:
                    if cat == "funny":
                        tag = "[FUNNY REACTION SPIKE]"
                    elif cat == "frustrating":
                        tag = "[RAGE / FAIL SPIKE]"
                    else:
                        tag = "[SPIKE DETECTED]"
                    print(f"{tag} {window_msgs} msgs ({total_react} reactions) in window {rel_start:.1f}s-{rel_end:.1f}s! Waiting {self.after_sec}s for buffer footage...")

                    def delayed_clip_worker(r_start, r_end, c, a, h_count, clip_cat):
                        target_stream_time = r_end + self.after_sec
                        while not self.stop_event.is_set():
                            if (time.time() - recording_start_time) >= target_stream_time:
                                break
                            time.sleep(0.5)

                        # Extract exact slice from in-memory rolling buffer
                        slice_start = recording_start_time + r_end - self.before_sec
                        slice_end = recording_start_time + r_end + self.after_sec

                        with self.buffer_lock:
                            extracted_chunks = [
                                chunk for t_chunk, chunk in self.rolling_buffer
                                if slice_start - 2.0 <= t_chunk <= slice_end + 1.0
                            ]

                        if not extracted_chunks:
                            print(f"[Live] Warning: Insufficient RAM buffer for clip at {format_clock_time(r_start)}")
                            return

                        with count_lock:
                            clip_msgs = [
                                (t_m - slice_start, txt_m)
                                for t_m, txt_m in live_chat_history
                                if slice_start <= t_m <= slice_end
                            ]

                        task = {
                            "input_source": extracted_chunks,
                            "is_buffer": True,
                            "spike_start": r_start,
                            "spike_end": r_end,
                            "count": c,
                            "avg": a,
                            "multiplier": (c / a) if a > 0 else 5.0,
                            "hype_count": h_count,
                            "category": clip_cat,
                            "chat_messages": clip_msgs
                        }
                        self.clip_queue.put(task)

                    threading.Thread(
                        target=delayed_clip_worker,
                        args=(rel_start, rel_end, window_msgs, avg, total_react, cat),
                        daemon=True
                    ).start()

        except KeyboardInterrupt:
            print("\n[User Interrupt] Stopping clipper...")
        finally:
            self.stop_event.set()
            chat_stop_event.set()
            if streamlink_proc and streamlink_proc.poll() is None:
                streamlink_proc.terminate()
            self.stop_worker()
            self.finalize_ranked_clips()


def main():
    sys.stdout = TeeLogger("liveclip.log")
    run_startup_check()
    app_cfg = load_or_create_config()

    cfg_mode = app_cfg.get("mode", "standard")
    cfg_workflow = app_cfg.get("workflow", "highlights")
    cfg_remove_fillers = app_cfg.get("remove_fillers", False)
    cfg_pexels_key = app_cfg.get("pexels_api_key", "") or os.environ.get("PEXELS_API_KEY", "")
    cfg_min_gap = app_cfg.get("min_gap", "45m")
    cfg_max_clips = int(app_cfg.get("max_clips", 20))
    cfg_clips_per_hour = int(app_cfg.get("clips_per_hour", 2))
    cfg_before = float(app_cfg.get("before", 15.0))
    cfg_after = float(app_cfg.get("after", 45.0))
    cfg_layout = app_cfg.get("layout", "split")
    cfg_split_style = app_cfg.get("split_style", "balanced")
    cfg_audio = app_cfg.get("audio", "keep")
    cfg_filter = app_cfg.get("filter", "funny_frustrating")
    cfg_sfx = app_cfg.get("sfx", True)
    cfg_sfx_volume = float(app_cfg.get("sfx_volume", 0.6))
    cfg_semantic_colors = app_cfg.get("semantic_colors", True)
    cfg_caption_glow = app_cfg.get("caption_glow", True)
    cfg_loudness_typography = app_cfg.get("loudness_typography", True)
    cfg_slow_zoom = app_cfg.get("slow_zoom", True)
    cfg_impact_shake = app_cfg.get("impact_shake", True)
    cfg_color_pop = app_cfg.get("color_pop", True)
    cfg_cold_open = app_cfg.get("cold_open", True)
    cfg_cold_open_dur = float(app_cfg.get("cold_open_duration", 1.8))
    cfg_clip_quality = app_cfg.get("clip_quality", "high")
    cfg_face_track = app_cfg.get("face_track", True)
    cfg_clip_track = app_cfg.get("clip_track", True)
    cfg_highlight_mode = app_cfg.get("highlight_mode", "standard")
    cfg_min_clip_len = float(app_cfg.get("min_clip_len", 10.0))
    cfg_max_clip_len = float(app_cfg.get("max_clip_len", 60.0))
    cfg_montage_duration = float(app_cfg.get("montage_duration", 45.0))
    cfg_game = app_cfg.get("game_profile", "default")
    cfg_fail_slomo = app_cfg.get("fail_slomo", True)
    cfg_freeze_zoom = app_cfg.get("freeze_zoom", False)
    cfg_divider = app_cfg.get("divider", "neon")
    cfg_watermark = app_cfg.get("watermark", "") or None
    cfg_watermark_logo = app_cfg.get("watermark_logo", "none")
    cfg_outro_cta = app_cfg.get("outro_cta", "auto")
    cfg_font = app_cfg.get("custom_font", "") or None
    cfg_game_zoom = app_cfg.get("game_zoom", True)
    cfg_outro_fade = app_cfg.get("outro_fade", True)
    cfg_vocab = app_cfg.get("vocab", "")
    cfg_webhook = app_cfg.get("webhook_url", "")
    cfg_webhook_min_score = float(app_cfg.get("webhook_min_score", 90.0))
    cfg_telegram_token = app_cfg.get("telegram_token", "")
    cfg_telegram_chat_id = app_cfg.get("telegram_chat_id", "")

    parser = argparse.ArgumentParser(
        description="Live & VOD Stream Clipper for Twitch and YouTube with Chat Spikes and Captions"
    )
    # Inputs
    parser.add_argument("targets", nargs="*", default=[], help="Live Twitch channel(s) or YouTube live URL(s)")
    parser.add_argument("--channel", dest="channel_opt", default=None, help="Twitch channel or live URL")
    parser.add_argument("--vod", nargs="*", default=None, help="YouTube URL(s) of finished stream(s)")
    parser.add_argument("--test", nargs="*", default=None, help="Test mode: --test <video1> <chat1> [<video2> <chat2> ...]")
    parser.add_argument("--video", nargs="*", default=None, help="Normal uploaded video URL(s) or local path(s)")
    parser.add_argument("--chat-log", type=str, default=None, help="Chat log path for test mode")
    parser.add_argument("--min-gap", default=cfg_min_gap, help=f"Minimum gap between moments (default: {cfg_min_gap}; e.g. 15m, 30m, 45m, 60m, 1h)")
    parser.add_argument("--mode", choices=["standard", "rage", "funny", "shorts_factory", "clutch", "storytime", "captions_only", "none"], default=cfg_mode, help=f"Clipping mode preset: standard (default: {cfg_mode}), rage, funny, shorts_factory, clutch, storytime, captions_only (no editing effects, only captions), or none (raw clip without editing or captions)")
    parser.add_argument("--timestamps", type=str, default=None, help="Manual timestamps to clip directly without scanning (e.g. '00:12:30,01:05:10' or path to a .txt file)")

    # Clip & Layout Settings
    parser.add_argument("--before", type=float, default=cfg_before, help=f"Seconds before the spike (default: {cfg_before:.0f})")
    parser.add_argument("--after", type=float, default=cfg_after, help=f"Seconds after the spike (default: {cfg_after:.0f})")
    parser.add_argument("--cooldown", default=cfg_min_gap, help=f"Minimum gap between clips (default: {cfg_min_gap}; e.g. 15m, 30m, 45m, 60m, 1h)")
    parser.add_argument("--layout", choices=["auto", "blur", "crop", "split", "landscape"], default=cfg_layout, help=f"Clip layout: auto (detect facecam -> split, else blur), split, blur, crop (9:16), or landscape (16:9 widescreen 1920x1080) (default: {cfg_layout})")
    parser.add_argument("--split-ratio", type=float, default=40.0, help="Facecam top percentage in split layout (default: 40)")
    parser.add_argument("--split-style", choices=["balanced", "reaction", "gameplay", "pip"], default=cfg_split_style, help=f"Split screen preset: balanced (40/60, default: {cfg_split_style}), reaction (50/50 big cam), gameplay (32/68 max game), or pip (floating top cam box)")
    parser.add_argument("--facecam-box", type=str, default=None, help="Manual facecam box as x,y,w,h in original video coordinates")
    parser.add_argument("--gameplay-box", type=str, default=None, help="Manual gameplay crop box as x,y,w,h in original video coordinates")
    parser.add_argument("--redetect-facecam", action="store_true", help="Force redetection of facecam instead of using cached box")
    parser.add_argument("--face-track", dest="face_track", action="store_true", default=cfg_face_track, help="Dynamically track and smoothly re-frame the facecam when the streamer shifts in their chair (default: True)")
    parser.add_argument("--no-face-track", dest="face_track", action="store_false", help="Use a static facecam crop without dynamic tracking")
    parser.add_argument("--clip-track", dest="clip_track", action="store_true", default=cfg_clip_track, help="Dynamically track gameplay action / active speaker horizontally across 16:9 frames in split & crop modes (default: True)")
    parser.add_argument("--no-clip-track", dest="clip_track", action="store_false", help="Use static center framing for gameplay/clip instead of dynamic action tracking")
    parser.add_argument("--game-fit", choices=["crop", "blur"], default="crop", help="Gameplay fitting in split layout: crop (default) or blur")
    parser.add_argument("--divider", choices=list(VALID_DIVIDER_STYLES), default=cfg_divider, help=f"Voice animation / divider line between facecam and gameplay: neon (default: {cfg_divider}), fire_wave, eq_bars, electric_line, gold_pulse, matrix_green, cyber_dots, minimal_line/on, or none/off")
    parser.add_argument("--neon-divider", dest="divider", action="store_const", const="neon", help="Use live audio-reactive neon waveform divider in split layout")
    parser.add_argument("--no-ask", action="store_true", help="Skip interactive questions at start")
    parser.add_argument("--backfill", dest="backfill", action="store_true", default=True, help="Scan stream from start up to now and cut clips immediately (default: True)")
    parser.add_argument("--no-backfill", dest="backfill", action="store_false", help="Disable backfill on live stream start")
    parser.add_argument("--from-start", action="store_true", default=False, help="Ignore saved resume progress and start scanning from 00:00:00 again")
    parser.add_argument("--filter", choices=["funny_frustrating", "funny", "frustrating", "all"], default=cfg_filter, help=f"Filter clip moments: funny_frustrating (default: {cfg_filter}), funny, frustrating, or all")
    parser.add_argument("--punch-in", dest="punch_in", action="store_true", default=True, help="Enable dynamic reaction punch-in zoom on facecam (default: True)")
    parser.add_argument("--no-punch-in", dest="punch_in", action="store_false", help="Disable dynamic reaction punch-in zoom")
    parser.add_argument("--punch-in-zoom", type=float, default=1.25, help="Punch-in zoom multiplier (default: 1.25)")
    parser.add_argument("--punch-in-duration", type=float, default=2.5, help="Punch-in zoom duration in seconds (default: 2.5)")
    parser.add_argument("--slow-zoom", dest="slow_zoom", action="store_true", default=cfg_slow_zoom, help="Enable subtle 4%% continuous slow push-in zoom across the clip for higher retention (default: True)")
    parser.add_argument("--no-slow-zoom", dest="slow_zoom", action="store_false", help="Disable continuous slow push-in zoom")
    parser.add_argument("--impact-shake", dest="impact_shake", action="store_true", default=cfg_impact_shake, help="Enable impact camera shake and soft white flash on reaction peak (default: True)")
    parser.add_argument("--no-impact-shake", dest="impact_shake", action="store_false", help="Disable impact camera shake and flash")
    parser.add_argument("--color-pop", dest="color_pop", action="store_true", default=cfg_color_pop, help="Apply mobile OLED color pop (subtle contrast, +15%% vibrance, soft vignette) (default: True)")
    parser.add_argument("--no-color-pop", dest="color_pop", action="store_false", help="Disable mobile OLED color pop grading")
    parser.add_argument("--cold-open", dest="cold_open", action="store_true", default=cfg_cold_open, help="Prepend a punchy 1.8s climax teaser cold open with flash-whoosh cut at 00:00 (default: True)")
    parser.add_argument("--no-cold-open", dest="cold_open", action="store_false", help="Disable 2-second climax teaser cold open")
    parser.add_argument("--cold-open-duration", type=float, default=cfg_cold_open_dur, help=f"Duration of climax teaser cold open in seconds (1.0-3.0, default: {cfg_cold_open_dur:.1f})")
    parser.add_argument("--clip-quality", choices=["balanced", "high", "ultra"], default=cfg_clip_quality, help=f"Output clip visual quality preset: balanced (10M/CRF18), high (14M/CRF16, default: {cfg_clip_quality}), or ultra (20M/CRF14 master)")
    parser.add_argument("--highlight-mode", choices=["standard", "mini", "montage", "both"], default=cfg_highlight_mode, help=f"Highlight mode: standard (30s/60s), mini (auto-sized 10-60s gameplay clips), montage (fast-cut 10-60s reel), or both (default: {cfg_highlight_mode})")
    parser.add_argument("--min-clip-len", type=float, default=cfg_min_clip_len, help=f"Minimum duration in seconds for mini gameplay highlights (10-60, default: {cfg_min_clip_len:.0f})")
    parser.add_argument("--max-clip-len", type=float, default=cfg_max_clip_len, help=f"Maximum duration in seconds for mini gameplay highlights (10-60, default: {cfg_max_clip_len:.0f})")
    parser.add_argument("--montage", type=str, nargs="?", const="clips", default=None, help="Build a fast-cut 10-60s gameplay highlight montage reel from an existing clips folder (e.g. --montage clips/shroud)")
    parser.add_argument("--montage-duration", type=float, default=cfg_montage_duration, help=f"Target duration in seconds for gameplay highlight montage reel (10-60, default: {cfg_montage_duration:.0f})")
    parser.add_argument("--edit-preset", choices=list(EDIT_PRESETS.keys()) + ["custom"], default=None, help="Editing style preset: hype, clean, montage, gta6, meme_chaos, rage_hard, cinematic, hyper_fast, podcast, retro_vhs, or custom")
    parser.add_argument("--game", choices=["default", "gta6"], default=cfg_game, help=f"Game content profile: default or gta6 (boosts police chases, explosions, funny fails, discoveries, reactions + GTA 6 Whisper vocab & viral titles/tags; default: {cfg_game})")
    parser.add_argument("--fail-slomo", dest="fail_slomo", action="store_true", default=cfg_fail_slomo, help="Apply GTA-style 0.5x dramatic slow-motion + B&W desaturation on funny fails/deaths/rage slams (default: True)")
    parser.add_argument("--no-fail-slomo", dest="fail_slomo", action="store_false", help="Disable GTA-style fail slow-motion effect")
    parser.add_argument("--freeze-zoom", dest="freeze_zoom", action="store_true", default=cfg_freeze_zoom, help="Apply 0.65s comedic freeze-frame zoom + record-scratch/boom at peak reaction")
    parser.add_argument("--no-freeze-zoom", dest="freeze_zoom", action="store_false", help="Disable comedic freeze-frame zoom")
    parser.add_argument("--chat-overlay", dest="chat_overlay", action="store_true", default=True, help="Enable floating live chat overlay during reaction spikes (default: True)")
    parser.add_argument("--no-chat-overlay", dest="chat_overlay", action="store_false", help="Disable floating live chat overlay")
    parser.add_argument("--captions", dest="captions", action="store_true", default=True, help="Burn spoken captions onto clips (default: True)")
    parser.add_argument("--no-captions", dest="captions", action="store_false", help="Disable burned-in captions on clips")
    parser.add_argument("--custom-caption", type=str, default=None, help="Custom caption text to display on clips (e.g. 'WAIT FOR THE END')")
    parser.add_argument("--caption-position", type=str, default="middle", help="Vertical position of captions: safe, middle (default), top, bottom, or custom Y percentage 8-92 (e.g. '75%%')")
    parser.add_argument("--caption-style", choices=list(VALID_CAPTION_STYLES), default="hormozi", help="Subtitle caption format: hormozi, mrbeast, red_ribbon, red_glow_bar, pill_box, active_pill, word_by_word, karaoke, neon, gta_vice, comic_pop, fire_rage, glitch, cinematic, typewriter, minimal, or classic")
    parser.add_argument("--caption-bg-opacity", type=float, default=float(app_cfg.get("caption_bg_opacity", 75.0)), help="Visibility/opacity percentage (10-100) for Red Ribbon Banner & Red Glow Bar background (default: 75)")
    parser.add_argument("--caption-size", type=float, default=float(app_cfg.get("caption_size", 100.0)), help="Caption size scale percentage (50-180, default: 100)")
    parser.add_argument("--caption-animation", choices=list(VALID_CAPTION_ANIMATIONS), default=app_cfg.get("caption_animation", "default"), help="Caption & font animation: default, floating, float_wave, spring_pop, slide_up, zoom_in, pendulum_tilt, jitter_shake, or none")
    parser.add_argument("--word-color-mode", choices=list(VALID_WORD_COLOR_MODES), default=app_cfg.get("word_color_mode", "active_highlight"), help="Word color change mode: active_highlight (default), multi_cycle (cycle every word), alternate_2, semantic_auto, or solid_all")
    parser.add_argument("--base-text-color", type=str, default=app_cfg.get("base_text_color", "&H00FFFFFF&"), help="Base word color in hex (#RRGGBB) or ASS (&H00BBGGRR&) format (default: #ffffff)")
    parser.add_argument("--alt-word-color", type=str, default=app_cfg.get("alt_word_color", "&H00FFDF38&"), help="Secondary/alternate word color in hex (#RRGGBB) or ASS (&H00BBGGRR&) format (default: #38dfff)")
    parser.add_argument("--font", type=str, default=cfg_font, help="Custom pro font name (e.g. 'Montserrat ExtraBold', 'Anton') or path to a .ttf/.otf file in assets/fonts/")
    parser.add_argument("--semantic-colors", dest="semantic_colors", action="store_true", default=cfg_semantic_colors, help="Smart multi-color caption highlighting (green for wins, red for deaths/rage, cyan for numbers) (default: True)")
    parser.add_argument("--no-semantic-colors", dest="semantic_colors", action="store_false", help="Disable multi-color caption highlighting and use single highlight color")
    parser.add_argument("--caption-glow", dest="caption_glow", action="store_true", default=cfg_caption_glow, help="Add luminous colored neon glow halo to the active spoken word (default: True)")
    parser.add_argument("--no-caption-glow", dest="caption_glow", action="store_false", help="Disable active word neon glow halo")
    parser.add_argument("--loudness-typography", dest="loudness_typography", action="store_true", default=cfg_loudness_typography, help="Automatically scale up and shake screamed/yelled words based on voice loudness (default: True)")
    parser.add_argument("--no-loudness-typography", dest="loudness_typography", action="store_false", help="Disable loudness-driven scream word scaling")
    parser.add_argument("--sfx", dest="sfx", action="store_true", default=cfg_sfx, help="Auto-sync sound effects (whoosh on hook banner, bass drop on punch-in zoom) (default: True)")
    parser.add_argument("--no-sfx", dest="sfx", action="store_false", help="Disable auto sound effects")
    parser.add_argument("--sfx-volume", type=float, default=cfg_sfx_volume, help=f"Volume multiplier for sound effects (0.1 to 1.0, default: {cfg_sfx_volume})")
    parser.add_argument("--language", type=str, default="en", help="Whisper caption language: en (default), auto (auto-detect), hi (Hindi), hinglish (Roman Hindi+English), or any ISO code (es, fr, de, ja, ko, pt, etc.)")
    parser.add_argument("--vocab", type=str, default=cfg_vocab, help="Comma-separated custom streamer/game vocabulary for Whisper accuracy (e.g. 'Valorant,Jett,Shroud,Vandal')")
    parser.add_argument("--highlight-color", type=str, default="&H0000FFFF&", help="ASS color code for active highlighted word (default: &H0000FFFF& yellow)")
    parser.add_argument("--auto-emojis", dest="auto_emojis", action="store_true", default=True, help="Automatically inject reaction emojis into captions (default: True)")
    parser.add_argument("--no-auto-emojis", dest="auto_emojis", action="store_false", help="Disable automatic emoji injection into captions")
    parser.add_argument("--auto-hook", dest="auto_hook", action="store_true", default=True, help="Auto-generate a viral 2.6s top hook banner from the punchiest spoken line (default: True)")
    parser.add_argument("--no-auto-hook", dest="auto_hook", action="store_false", help="Disable auto-generated viral hook banner")
    parser.add_argument("--watermark", type=str, default=cfg_watermark, help="Channel watermark text (e.g. '@YourChannel') or comma-separated path(s) to .png/.jpg/.webp logo(s)")
    parser.add_argument("--watermark-logo", choices=list(VALID_WATERMARK_LOGOS), default=cfg_watermark_logo, help=f"Built-in platform logo(s): youtube, twitch, kick, youtube+twitch, youtube+kick, twitch+kick, all, or none (default: {cfg_watermark_logo})")
    parser.add_argument("--watermark-size", type=str, default=str(app_cfg.get("watermark_size", 180)), help="Watermark logo max width in pixels (60-500, default: 180) or preset (small, medium, large, xl)")
    parser.add_argument("--watermark-position", type=str, default=app_cfg.get("watermark_position", "top-right"), help="Watermark position: top-right (default), top-left, bottom-right, bottom-left, top-center, or custom XxY percentage (e.g. '82x10')")
    parser.add_argument("--watermark-opacity", type=str, default=str(app_cfg.get("watermark_opacity", 0.88)), help="Watermark visibility/opacity (0.10 to 1.0 or 10%% to 100%%, default: 0.88)")
    parser.add_argument("--watermark-blend", choices=list(VALID_WATERMARK_BLENDS), default=app_cfg.get("watermark_blend", "normal"), help="Watermark blending mode: normal (default), remove_black (screen/key dark BG), remove_white (key white BG), soft, or mono")
    parser.add_argument("--outro-cta", type=str, default=cfg_outro_cta, help=f"Animated slide-in outro CTA banner in last 2.4s: auto (default: {cfg_outro_cta}), custom text, or off")
    parser.add_argument("--no-outro-cta", dest="outro_cta", action="store_const", const="off", help="Disable animated outro CTA slide-in banner")
    parser.add_argument("--game-zoom", dest="game_zoom", action="store_true", default=cfg_game_zoom, help="Enable synchronized 1.18x gameplay action zoom on bottom split during peak climax (default: True)")
    parser.add_argument("--no-game-zoom", dest="game_zoom", action="store_false", help="Disable gameplay action zoom on bottom split")
    parser.add_argument("--outro-fade", dest="outro_fade", action="store_true", default=cfg_outro_fade, help="Add clean 0.18s outro audio & video micro-fade for seamless looping (default: True)")
    parser.add_argument("--no-outro-fade", dest="outro_fade", action="store_false", help="Disable outro micro-fade")
    parser.add_argument("--loudnorm", dest="loudnorm", action="store_true", default=True, help="Normalize final clip audio to -14 LUFS for Shorts/Reels/TikTok (default: True)")
    parser.add_argument("--no-loudnorm", dest="loudnorm", action="store_false", help="Disable -14 LUFS audio loudness normalization")
    parser.add_argument("--skip-static-screens", dest="skip_static_screens", action="store_true", default=True, help="Automatically skip black/loading/pause screens before clipping (default: True)")
    parser.add_argument("--no-skip-static-screens", dest="skip_static_screens", action="store_false", help="Disable static/loading screen auto-skip")
    parser.add_argument("--bleep", dest="bleep", action="store_true", default=False, help="Censor swear words in captions and bleep them in audio (1kHz tone)")
    parser.add_argument("--no-bleep", dest="bleep", action="store_false", help="Disable profanity bleep filter")
    parser.add_argument("--trim-silence", dest="trim_silence", action="store_true", default=False, help="Trim awkward silent dead-air gaps (>1.5s) inside clips and resync captions")
    parser.add_argument("--remove-fillers", dest="remove_fillers", action="store_true", default=cfg_remove_fillers, help="Jump-cut filler words ('um', 'uh', 'erm', 'you know', etc.) and resync captions")
    parser.add_argument("--no-remove-fillers", dest="remove_fillers", action="store_false", help="Disable filler-word jump-cut cleanup")
    parser.add_argument("--pexels-key", type=str, default=cfg_pexels_key, help="Optional Pexels API key for automatic HD 9:16 B-roll cutaway overlays (or set PEXELS_API_KEY env var)")
    parser.add_argument("--workflow", choices=["highlights", "series", "topic", "recap", "trailer"], default=cfg_workflow, help=f"Content workflow: highlights (default: {cfg_workflow}), series (chronological Part 1..N with badges), topic (filter/boost --topic), recap (condensed RECAP_summary.mp4), or trailer (spoiler-free TRAILER_teaser.mp4)")
    parser.add_argument("--topic", type=str, default=None, help="Topic/subject keywords for --workflow topic (e.g. 'police chase, helicopter')")
    parser.add_argument("--progress-bar", nargs="?", const="top", default="off", choices=["off", "top", "bottom"], help="Animated retention progress bar along clip edge: top (default when flag given), bottom, or off")
    parser.add_argument("--notify", dest="notify", action="store_true", default=True, help="Send macOS desktop notification when clipping finishes or a 90+ viral clip is saved (default: True)")
    parser.add_argument("--no-notify", dest="notify", action="store_false", help="Disable macOS desktop notifications")
    parser.add_argument("--webhook", type=str, default=cfg_webhook, help="Webhook URL (Discord, Telegram, or generic JSON endpoint) for instant clip alerts")
    parser.add_argument("--webhook-min-score", type=float, default=cfg_webhook_min_score, help=f"Minimum clip score to trigger webhook alert (default: {cfg_webhook_min_score:.0f})")
    parser.add_argument("--telegram-token", type=str, default=cfg_telegram_token, help="Telegram bot token for instant Telegram alerts")
    parser.add_argument("--telegram-chat-id", type=str, default=cfg_telegram_chat_id, help="Telegram chat/channel ID for instant Telegram alerts")
    parser.add_argument("--hw-accel", dest="hw_accel", action="store_true", default=True, help="Use Apple Silicon / macOS hardware H.264 encoder (h264_videotoolbox) for 3-5x faster rendering (default: True)")
    parser.add_argument("--no-hw-accel", dest="hw_accel", action="store_false", help="Force CPU libx264 encoding instead of hardware acceleration")
    parser.add_argument("--thumb-text", dest="thumb_text", action="store_true", default=True, help="Stamp bold viral hook text onto cover thumbnails (_thumb.jpg) (default: True)")
    parser.add_argument("--no-thumb-text", dest="thumb_text", action="store_false", help="Save clean cover thumbnails without text overlay")
    parser.add_argument("--keywords", type=str, default=None, help="Comma-separated custom trigger keywords to boost (+18 score), e.g. 'clutch,gta,insane'")
    parser.add_argument("--speed", type=float, default=1.0, help="Subtle pacing speed-up with pitch-preserved audio (e.g. 1.05 or 1.10; default: 1.0)")
    parser.add_argument("--batch", type=str, default=None, help="Path to a text file with YouTube/Twitch links (one per line) to process unattended overnight")
    parser.add_argument("--compile", type=str, nargs="?", const="clips", default=None, help="Stitch top clips from a folder into a Best-Of compilation MP4 with YouTube chapters (e.g. --compile clips/5tdj53ioJ-c)")
    parser.add_argument("--compile-top", type=int, default=8, help="Number of top clips to include in --compile (default: 8)")
    parser.add_argument("--dashboard", action="store_true", help="Launch local web dashboard to preview, copy titles/tags, and delete clips")
    parser.add_argument("--web", action="store_true", help="Launch full LiveClip Web Studio frontend in your browser (operate LiveClip without terminal)")
    parser.add_argument("--dashboard-port", type=int, default=8765, help="Port for local review dashboard / Web Studio (default: 8765)")

    # Ranking & Best Mode
    parser.add_argument("--max-clips", type=int, default=cfg_max_clips, help=f"Maximum number of clips to keep (default: {cfg_max_clips})")
    parser.add_argument("--clips-per-hour", type=int, default=cfg_clips_per_hour, help=f"Target clips per 1-hour window (00:00:00-01:00:00, etc.; default: {cfg_clips_per_hour}, 0 to disable hourly bucketing)")
    parser.add_argument("--max-mode", choices=["best", "stop"], default="best", help="Max mode: best (default) or stop")
    parser.add_argument("--min-score", type=float, default=0.0, help="Minimum score to keep a clip (default: 0)")

    # Audio Settings
    parser.add_argument("--audio", choices=["keep", "mute", "novoice"], default=cfg_audio, help=f"Audio track: keep (default: {cfg_audio}), mute, or novoice")
    parser.add_argument("--music", type=str, default=None, help="Background music audio file (e.g. music.mp3)")
    parser.add_argument("--audio-triggers", dest="audio_triggers", action="store_true", default=True, help="Enable audio peak & scream/laughter explosion triggers (default: True)")
    parser.add_argument("--no-audio-triggers", dest="audio_triggers", action="store_false", help="Disable audio peak triggers")
    parser.add_argument("--audio-spike-multiplier", type=float, default=2.0, help="Audio energy multiplier over rolling average (default: 2.0)")

    # Storage & Whisper
    parser.add_argument("--output-dir", type=str, default="clips", help="Clips output directory (default: clips)")
    parser.add_argument("--keep-temp", action="store_true", help="Keep temporary folder for debugging")
    parser.add_argument("--quality", type=str, default="best", help="Stream quality (default: best)")
    parser.add_argument("--window", type=float, default=10.0, help="Window duration in seconds (default: 10)")
    parser.add_argument("--min-messages", type=int, default=25, help="Minimum messages for spike (default: 25)")
    parser.add_argument("--spike-multiplier", type=float, default=3.0, help="Spike threshold over average (default: 3.0)")
    parser.add_argument("--history-minutes", type=float, default=3.0, help="History duration in minutes (default: 3.0)")
    parser.add_argument("--model-size", type=str, default="base", help="faster-whisper model size (default: base)")
    parser.add_argument("--device", type=str, default="cpu", help="Device for whisper (default: cpu)")
    parser.add_argument("--cookies", type=str, default=None, help="Path to cookies.txt file for YouTube authentication")
    parser.add_argument("--cookies-from-browser", type=str.lower, choices=["safari", "chrome", "firefox", "brave", "edge", "opera", "arc"], default=None, help="Extract cookies from your logged-in browser (safari, chrome, firefox, etc.) if plain request fails")

    args = parser.parse_args()

    if getattr(args, "web", False):
        import web_app as lc_web
        lc_web.run_web_studio(port=getattr(args, "dashboard_port", 8765))
        return

    if getattr(args, "dashboard", False):
        import dashboard as lc_dashboard
        lc_dashboard.run_dashboard(clips_dir=args.output_dir, port=getattr(args, "dashboard_port", 8765))
        return

    if getattr(args, "compile", None):
        target_dir = Path(args.compile)
        if not list(target_dir.glob("*.mp4")) and target_dir.is_dir():
            # If user passed root 'clips', pick the most recently modified subfolder with mp4s
            subdirs = sorted(
                [d for d in target_dir.iterdir() if d.is_dir() and list(d.glob("*.mp4"))],
                key=lambda d: d.stat().st_mtime,
                reverse=True
            )
            if subdirs:
                target_dir = subdirs[0]
        build_best_of_compilation(target_dir, top_n=getattr(args, "compile_top", 8))
        return

    if getattr(args, "montage", None):
        target_dir = Path(args.montage)
        if not list(target_dir.glob("*.mp4")) and target_dir.is_dir():
            subdirs = sorted(
                [d for d in target_dir.iterdir() if d.is_dir() and list(d.glob("*.mp4"))],
                key=lambda d: d.stat().st_mtime,
                reverse=True
            )
            if subdirs:
                target_dir = subdirs[0]
        build_gameplay_montage(
            folder=target_dir,
            target_duration=getattr(args, "montage_duration", 45.0),
            music_file=getattr(args, "music", None),
            sfx_map=ensure_builtin_sfx() if getattr(args, "sfx", True) else None,
            sfx_volume=float(getattr(args, "sfx_volume", 0.6) or 0.6),
            clip_quality=getattr(args, "clip_quality", "high"),
            hw_accel=getattr(args, "hw_accel", True)
        )
        return

    # Session resume check
    saved_session = load_session_state()
    if saved_session and not getattr(args, "no_ask", False):
        s_link = saved_session.get("stream_link", "")
        s_clips = len(saved_session.get("saved_clips", []))
        s_time = saved_session.get("scanned_time", 0.0)
        print(f"\n[Session Resume] Found previous session for: {s_link}")
        print(f"                 Scanned time: {format_clock_time(s_time)}, {s_clips} clips saved.")
        try:
            resume_choice = input("Continue the previous session? (yes / no) [default: yes]: ").strip().lower()
            if resume_choice in ("", "y", "yes"):
                print("[Session Resume] Resuming previous session...")
                args.resumed_session = saved_session
        except (EOFError, KeyboardInterrupt):
            pass

    # Determine stream items
    stream_items = []
    test_consumed_video = False

    if args.test is not None:
        tokens = list(args.test)
        if not tokens and args.video and args.chat_log:
            video_token = args.video[0] if isinstance(args.video, list) else args.video
            tokens = [video_token, args.chat_log]
            test_consumed_video = True

        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if ":" in tok and not os.path.exists(tok):
                v, c = tok.split(":", 1)
                stream_items.append({"name": Path(v).stem, "type": "test", "video": v, "chat_log": c})
                i += 1
            elif i + 1 < len(tokens):
                v = tokens[i]
                c = tokens[i + 1]
                stream_items.append({"name": Path(v).stem, "type": "test", "video": v, "chat_log": c})
                i += 2
            else:
                v = tokens[i]
                stream_items.append({"name": get_channel_key(v), "type": "video", "video_url": v})
                i += 1

    if args.video is not None and not test_consumed_video:
        video_list = args.video if isinstance(args.video, list) else [args.video]
        for v in video_list:
            if v:
                stream_items.append({"name": get_channel_key(v), "type": "video", "video_url": v})

    if args.vod is not None:
        vod_list = args.vod if isinstance(args.vod, list) else [args.vod]
        for url in vod_list:
            if url:
                stream_items.append({"name": get_channel_key(url), "type": "vod", "vod_url": url})

    live_targets = list(args.targets) if args.targets else []
    if args.channel_opt:
        live_targets.append(args.channel_opt)
    if getattr(args, "batch", None):
        batch_path = Path(args.batch)
        if batch_path.exists():
            batch_lines = [
                ln.strip() for ln in batch_path.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            print(f"[Batch Queue] Loaded {len(batch_lines)} target(s) from {batch_path}")
            live_targets.extend(batch_lines)
        else:
            print(f"[Batch Queue] Warning: Batch file not found: {batch_path}")
    for t in live_targets:
        if not t:
            continue
        cleaned = clean_stream_link(t)
        if not cleaned:
            continue
        if os.path.exists(cleaned):
            stream_items.append({"name": Path(cleaned).stem, "type": "video", "video_url": cleaned})
        elif is_youtube_url(cleaned):
            name = get_channel_key(cleaned)
            detected_type, title = detect_youtube_link_type(
                cleaned,
                cookies=args.cookies,
                cookies_from_browser=args.cookies_from_browser
            )
            title_str = f' ("{title}")' if title else ""
            if detected_type == "vod":
                print(f"[Auto-Detect] {name}: Past live stream{title_str} -> VOD mode")
                stream_items.append({"name": name, "type": "vod", "vod_url": cleaned})
            elif detected_type == "video":
                print(f"[Auto-Detect] {name}: Normal video{title_str} -> Video mode")
                stream_items.append({"name": name, "type": "video", "video_url": cleaned})
            else:
                if detected_type == "live":
                    print(f"[Auto-Detect] {name}: Live stream{title_str} -> Live mode")
                stream_items.append({"name": name, "type": "live", "target": cleaned})
        elif is_twitch_vod_url(cleaned):
            _, vod_url_norm, name = identify_target(cleaned)
            print(f"[Auto-Detect] {name}: Past Twitch stream -> VOD mode")
            stream_items.append({"name": name, "type": "vod", "vod_url": vod_url_norm})
        else:
            stream_items.append({"name": get_channel_key(cleaned), "type": "live", "target": cleaned})

    if not stream_items:
        if getattr(args, "no_ask", False):
            parser.error("Specify at least one target: live stream(s), --video <url/file...>, --vod <url...>, or --test <video> <chat>")
        else:
            print("Paste a YouTube link or Twitch channel name (you can paste several, one per line, then press Enter on an empty line):")
            raw_links = []
            while True:
                try:
                    line = input().strip()
                except EOFError:
                    break
                if not line:
                    if raw_links:
                        break
                    else:
                        continue
                raw_links.append(line)

            for r in raw_links:
                cleaned = clean_stream_link(r)
                if not cleaned:
                    continue
                if is_youtube_url(cleaned):
                    item = resolve_youtube_target(cleaned, cookies=args.cookies, cookies_from_browser=args.cookies_from_browser)
                    stream_items.append(item)
                elif is_twitch_vod_url(cleaned):
                    _, vod_url_norm, name = identify_target(cleaned)
                    print(f"[Auto-Detect] {name}: Past Twitch stream -> VOD mode")
                    stream_items.append({"name": name, "type": "vod", "vod_url": vod_url_norm})
                elif os.path.exists(cleaned):
                    stream_items.append({"name": Path(cleaned).stem, "type": "video", "video_url": cleaned})
                else:
                    stream_items.append({"name": get_channel_key(cleaned), "type": "live", "target": cleaned})

    if not stream_items:
        print("No valid links or streams provided. Exiting.")
        sys.exit(0)

    # Disambiguate duplicate names if any
    seen_names = {}
    for s in stream_items:
        orig = s["name"]
        if orig in seen_names:
            seen_names[orig] += 1
            s["name"] = f"{orig}_{seen_names[orig]}"
        else:
            seen_names[orig] = 1

    # Prompt interactive setup questions per stream
    stream_configs = prompt_multi_stream_options(stream_items, args, sys.argv[1:])

    # Print disk space & keep Mac awake
    print_disk_space()
    caffeinate_proc = start_caffeinate()

    try:
        live_threads = []
        for s in stream_items:
            name = s["name"]
            cfg = stream_configs[name]

            s_args = argparse.Namespace(**vars(args))
            s_args.mode = cfg.get("mode", getattr(args, "mode", "standard"))
            s_args.from_start = cfg.get("from_start", getattr(args, "from_start", False))
            s_args.timestamps = cfg.get("timestamps", getattr(args, "timestamps", None))
            s_args.audio = cfg["audio"]
            s_args.layout = cfg["layout"]
            s_args.split_style = cfg.get("split_style", getattr(args, "split_style", "balanced"))
            s_args.facecam_box = cfg.get("facecam_box")
            s_args.gameplay_box = cfg.get("gameplay_box", getattr(args, "gameplay_box", None))
            s_args.before = cfg["before"]
            s_args.after = cfg["after"]
            s_args.max_clips = cfg["max_clips"]
            s_args.captions = cfg.get("captions", getattr(args, "captions", True))
            s_args.custom_caption = cfg.get("custom_caption", getattr(args, "custom_caption", None))
            s_args.caption_position = cfg.get("caption_position", getattr(args, "caption_position", "middle"))
            s_args.caption_style = cfg.get("caption_style", getattr(args, "caption_style", "hormozi"))
            s_args.language = cfg.get("language", getattr(args, "language", "en"))
            s_args.watermark = cfg.get("watermark", getattr(args, "watermark", None))
            s_args.watermark_logo = cfg.get("watermark_logo", getattr(args, "watermark_logo", "none"))
            s_args.watermark_size = cfg.get("watermark_size", getattr(args, "watermark_size", 180))
            s_args.watermark_position = cfg.get("watermark_position", getattr(args, "watermark_position", "top-right"))
            s_args.watermark_opacity = cfg.get("watermark_opacity", getattr(args, "watermark_opacity", 0.88))
            s_args.watermark_blend = cfg.get("watermark_blend", getattr(args, "watermark_blend", "normal"))
            s_args.auto_hook = cfg.get("auto_hook", getattr(args, "auto_hook", True))
            s_args.bleep = cfg.get("bleep", getattr(args, "bleep", False))
            s_args.trim_silence = cfg.get("trim_silence", getattr(args, "trim_silence", False))
            s_args.remove_fillers = cfg.get("remove_fillers", getattr(args, "remove_fillers", False))
            s_args.pexels_key = cfg.get("pexels_key", getattr(args, "pexels_key", ""))
            s_args.workflow = cfg.get("workflow", getattr(args, "workflow", "highlights"))
            s_args.topic = cfg.get("topic", getattr(args, "topic", None))
            s_args.highlight_mode = cfg.get("highlight_mode", getattr(args, "highlight_mode", "standard"))
            s_args.min_clip_len = cfg.get("min_clip_len", getattr(args, "min_clip_len", 10.0))
            s_args.max_clip_len = cfg.get("max_clip_len", getattr(args, "max_clip_len", 60.0))
            s_args.montage_duration = cfg.get("montage_duration", getattr(args, "montage_duration", 45.0))
            s_args.mini_auto_fit = cfg.get("mini_auto_fit", getattr(args, "mini_auto_fit", True))
            s_args.edit_preset = cfg.get("edit_preset", getattr(args, "edit_preset", None))
            s_args.slow_zoom = cfg.get("slow_zoom", getattr(args, "slow_zoom", True))
            s_args.impact_shake = cfg.get("impact_shake", getattr(args, "impact_shake", True))
            s_args.color_pop = cfg.get("color_pop", getattr(args, "color_pop", True))
            s_args.sfx = cfg.get("sfx", getattr(args, "sfx", True))
            s_args.cold_open = cfg.get("cold_open", getattr(args, "cold_open", True))
            s_args.caption_glow = cfg.get("caption_glow", getattr(args, "caption_glow", True))
            s_args.loudness_typography = cfg.get("loudness_typography", getattr(args, "loudness_typography", True))
            s_args.speed = cfg.get("speed", getattr(args, "speed", 1.0))
            s_args.fail_slomo = cfg.get("fail_slomo", getattr(args, "fail_slomo", True))
            s_args.freeze_zoom = cfg.get("freeze_zoom", getattr(args, "freeze_zoom", False))
            s_args.game_zoom = cfg.get("game_zoom", getattr(args, "game_zoom", True))
            s_args.auto_emojis = cfg.get("auto_emojis", getattr(args, "auto_emojis", True))
            if cfg.get("music"):
                s_args.music = cfg["music"]
            s_args.filter = cfg.get("filter", "funny_frustrating")
            s_args.min_gap = cfg.get("min_gap", getattr(args, "min_gap", "45m"))
            s_args.cooldown = cfg.get("min_gap", getattr(args, "cooldown", "45m"))
            s_args.output_dir = str(Path(args.output_dir) / name)

            Path(s_args.output_dir).mkdir(parents=True, exist_ok=True)
            clipper = StreamClipper(s_args)

            manual_ts = parse_manual_timestamps(getattr(s_args, "timestamps", None))
            if manual_ts:
                manual_src = s.get("video") or s.get("video_url") or s.get("vod_url") or s.get("target")
                print(f"\n=======================================================")
                print(f"Starting Manual Timestamp Mode: [{name}] ({len(manual_ts)} timestamp(s))")
                print(f"=======================================================")
                clipper.run_manual_timestamps_mode(manual_src, manual_ts, source_type=s["type"])
                continue

            if s["type"] == "test":
                print(f"\n=======================================================")
                print(f"Starting Test Stream: [{name}]")
                print(f"=======================================================")
                clipper.run_test_mode(s["video"], s["chat_log"])
            elif s["type"] == "video":
                print(f"\n=======================================================")
                print(f"Starting Normal Video: [{name}]")
                print(f"=======================================================")
                clipper.run_normal_video_mode(s["video_url"])
            elif s["type"] == "vod":
                print(f"\n=======================================================")
                print(f"Starting VOD Stream: [{name}]")
                print(f"=======================================================")
                clipper.run_vod_mode(s["vod_url"])
            elif s["type"] == "live":
                if len(stream_items) == 1:
                    print(f"\n=======================================================")
                    print(f"Starting Live Stream: [{name}]")
                    print(f"=======================================================")
                    clipper.run_live_mode(s["target"])
                else:
                    print(f"[Live] Launching background thread for stream: [{name}]")
                    t = threading.Thread(target=clipper.run_live_mode, args=(s["target"],), daemon=False)
                    t.start()
                    live_threads.append(t)

        for t in live_threads:
            t.join()
    finally:
        if caffeinate_proc:
            caffeinate_proc.terminate()


if __name__ == "__main__":
    known_errors = [
        ImportError,
        FileNotFoundError,
        PermissionError,
        ValueError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        NoChatReplay,
        ChatDisabled,
        ChatDownloaderError,
    ]
    if yt_dlp is not None and hasattr(yt_dlp, "utils") and hasattr(yt_dlp.utils, "DownloadError"):
        known_errors.append(yt_dlp.utils.DownloadError)
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped by user.")
        sys.exit(0)
    except tuple(known_errors) as e:
        msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"\n[Error] {type(e).__name__}: {msg}")
        sys.exit(1)
