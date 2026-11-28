#!/usr/bin/env python3
"""
LiveClip Web Studio — Browser-based frontend & API server for LiveClip.
Run via:
  ./web
or:
  /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 web_app.py [--port 8765]
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
WEB_UI_DIR = BASE_DIR / "web_ui"
CLIPS_DIR = BASE_DIR / "clips"
UPLOADS_DIR = BASE_DIR / "assets" / "uploads"
VIDEOS_DIR = UPLOADS_DIR / "videos"
CONFIG_FILE = BASE_DIR / "config.json"
HISTORY_FILE = BASE_DIR / "clipped_history.json"
FAVORITES_FILE = CLIPS_DIR / ".favorites.json"
TEMPLATES_FILE = BASE_DIR / "brand_templates.json"
CALENDAR_FILE = BASE_DIR / "calendar.json"

DEFAULT_BRAND_TEMPLATES = [
    {
        "id": "tpl_karaoke",
        "name": "Karaoke",
        "caption_style": "hormozi",
        "edit_preset": "hype",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#22c55e",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "youtube",
        "is_default": True,
    },
    {
        "id": "tpl_deep_diver",
        "name": "Deep Diver",
        "caption_style": "active_pill",
        "edit_preset": "clean",
        "layout": "split",
        "split_style": "balanced",
        "position": "bottom",
        "highlight_color": "#7c3aed",
        "text_color": "#ffffff",
        "uppercase": False,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_beast_mode",
        "name": "Beast Mode",
        "caption_style": "mrbeast",
        "edit_preset": "rage_hard",
        "layout": "split",
        "split_style": "reaction",
        "position": "middle",
        "highlight_color": "#facc15",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "youtube",
        "is_default": False,
    },
    {
        "id": "tpl_mozi",
        "name": "Mozi Bold",
        "caption_style": "word_by_word",
        "edit_preset": "hyper_fast",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#4ade80",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_vice_neon",
        "name": "Vice Neon",
        "caption_style": "gta_vice",
        "edit_preset": "gta6",
        "layout": "split",
        "split_style": "gameplay",
        "position": "middle",
        "highlight_color": "#f472b6",
        "text_color": "#67e8f9",
        "uppercase": True,
        "emojis": False,
        "watermark_path": "",
        "watermark_logo": "twitch",
        "is_default": False,
    },
    {
        "id": "tpl_podcast_clean",
        "name": "Podcast Pro",
        "caption_style": "pill_box",
        "edit_preset": "podcast",
        "layout": "blur",
        "split_style": "balanced",
        "position": "bottom",
        "highlight_color": "#38bdf8",
        "text_color": "#ffffff",
        "uppercase": False,
        "emojis": False,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_red_ribbon",
        "name": "Red Ribbon (Samay Style)",
        "caption_style": "red_ribbon",
        "edit_preset": "captions_only",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#ef4444",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_red_glow_bar",
        "name": "Red Glow Bar (Roast Style)",
        "caption_style": "red_glow_bar",
        "edit_preset": "captions_only",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#ef4444",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": False,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_cursive_gold",
        "name": "Gold + Cursive (Aesthetic Edit)",
        "caption_style": "cursive_gold",
        "edit_preset": "captions_only",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#fbbf24",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_smoke_ribbon",
        "name": "Dark Smoke Ribbon (2-Tone)",
        "caption_style": "smoke_ribbon",
        "edit_preset": "captions_only",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#facc15",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": True,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_captions_only",
        "name": "Captions Only",
        "caption_style": "hormozi",
        "edit_preset": "captions_only",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#22c55e",
        "text_color": "#ffffff",
        "uppercase": True,
        "emojis": False,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
    {
        "id": "tpl_raw_none",
        "name": "None (Raw Clip)",
        "caption_style": "none",
        "edit_preset": "none",
        "layout": "split",
        "split_style": "balanced",
        "position": "middle",
        "highlight_color": "#ffffff",
        "text_color": "#ffffff",
        "uppercase": False,
        "emojis": False,
        "watermark_path": "",
        "watermark_logo": "none",
        "is_default": False,
    },
]

PYTHON_BIN = (
    "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
    if os.path.exists("/Library/Frameworks/Python.framework/Versions/3.13/bin/python3")
    else sys.executable
)

# Active & recent jobs registry
JOBS_LOCK = threading.Lock()
JOBS: dict[str, dict] = {}

STUDIO_OPTIONS = {
    "modes": [
        {"id": "standard", "label": "Standard (Balanced Funny + Rage)"},
        {"id": "captions_only", "label": "Captions Only (No Editing Effects, Only Captions)"},
        {"id": "none", "label": "None / Raw Clip (No Editing, No Captions)"},
        {"id": "rage", "label": "Rage & Fails (50/50 + Fail Slow-Mo + Shake + MrBeast)"},
        {"id": "funny", "label": "Funny & Laughs (Freeze Zoom + Hormozi + Emojis)"},
        {"id": "shorts_factory", "label": "Shorts Factory (15-25s High Volume + 15m Gap + 1.05x)"},
        {"id": "clutch", "label": "Clutch & Insane Plays (32/68 Max Game + 45s Montage)"},
        {"id": "storytime", "label": "Storytime / Just Chatting (Clean 60s + Pill Box)"},
    ],
    "workflows": [
        {"id": "highlights", "label": "Highlights (Best Standalone Viral Clips)"},
        {"id": "series", "label": "Series (Chronological Part 1..N with Badges)"},
        {"id": "topic", "label": "Topic (Filter & Boost Specific Subject)"},
        {"id": "recap", "label": "Recap (Condensed RECAP_summary.mp4)"},
        {"id": "trailer", "label": "Trailer (Spoiler-Free TRAILER_teaser.mp4)"},
    ],
    "layouts": [
        {"id": "split", "label": "Split Screen (Facecam Top + Gameplay Bottom)"},
        {"id": "blur", "label": "Blur (Full 16:9 Centered over Blurred Background)"},
        {"id": "crop", "label": "Game Only / Active Speaker (Full 9:16 Crop)"},
        {"id": "landscape", "label": "Landscape 16:9 (Full Widescreen 1920x1080 YouTube Clip)"},
        {"id": "auto", "label": "Auto (Split if Facecam Found, Else Blur)"},
    ],
    "split_styles": [
        {"id": "balanced", "label": "Balanced (40% Cam / 60% Game)"},
        {"id": "reaction", "label": "Big Reaction (50% Cam / 50% Game)"},
        {"id": "gameplay", "label": "Max Gameplay (32% Cam / 68% Game)"},
        {"id": "pip", "label": "Floating PiP (Full Game + Top Cam Box)"},
    ],
    "caption_styles": [
        {"id": "hormozi", "label": "Bold Pop (Hormozi)"},
        {"id": "mrbeast", "label": "MrBeast Heavy"},
        {"id": "red_ribbon", "label": "Red Ribbon Banner (Samay / Reel Strip)"},
        {"id": "red_glow_bar", "label": "Red Glow Bar (Roast / Feathered Neon Pill)"},
        {"id": "cursive_gold", "label": "Gold + Cursive Script (Aesthetic Edit)"},
        {"id": "smoke_ribbon", "label": "Dark Smoke Ribbon (Yellow + White 2-Tone)"},
        {"id": "active_pill", "label": "Active Pill (CapCut / TikTok)"},
        {"id": "pill_box", "label": "Sleek Pill Box (Podcast)"},
        {"id": "word_by_word", "label": "One-Word Punch"},
        {"id": "karaoke", "label": "Karaoke Box"},
        {"id": "neon", "label": "Neon Glow"},
        {"id": "gta_vice", "label": "GTA Vice Neon"},
        {"id": "comic_pop", "label": "Comic Sticker"},
        {"id": "fire_rage", "label": "Fire / Rage Impact"},
        {"id": "glitch", "label": "Cyberpunk Glitch"},
        {"id": "cinematic", "label": "Cinematic Clean"},
        {"id": "typewriter", "label": "Typewriter Reveal"},
        {"id": "minimal", "label": "Minimal Clean"},
        {"id": "none", "label": "None (No Captions)"},
    ],
    "edit_presets": [
        {"id": "captions_only", "label": "Captions Only (No Editing Effects, Keep Captions)"},
        {"id": "none", "label": "None / Raw Clip (No Editing Effects, No Captions)"},
        {"id": "hype", "label": "Hype / Viral (Shake + Zoom + OLED + SFX + Cold Open)"},
        {"id": "clean", "label": "Clean Gameplay (OLED + SFX, No Shake/Cold Open)"},
        {"id": "montage", "label": "Montage Fast-Cut (1.05x + Shake + SFX)"},
        {"id": "gta6", "label": "GTA 6 / Vice Neon (Vibrant Neon + Fail Slow-Mo)"},
        {"id": "meme_chaos", "label": "Meme / Comedy Chaos (Freeze Zoom + 1.08x + Shake)"},
        {"id": "rage_hard", "label": "Rage / Hard Impact (High Contrast + 0.5x B&W Slow-Mo)"},
        {"id": "cinematic", "label": "Cinematic / Film (Warm Teal-Orange + Slow Zoom)"},
        {"id": "hyper_fast", "label": "Hyper-Fast TikTok (1.12x + Silence Trim + Cold Open)"},
        {"id": "podcast", "label": "Podcast / Storytime (Clean Warm + Silence Trim)"},
        {"id": "retro_vhs", "label": "Retro / VHS Gaming (VHS Grain + Vintage Warm)"},
        {"id": "speed_chaos", "label": "Speed / Kai Chaos (Warm Punch + Freeze + Fail Slow-Mo)"},
        {"id": "anime_edgy", "label": "Anime / AMV Edit (Crushed Blacks + Ultra-Vibrant)"},
        {"id": "horror_dark", "label": "Horror / Jumpscare (Cold Desaturated + Deep Vignette)"},
        {"id": "esports_pro", "label": "Esports / Pro Clutch (Cool Tactical + Kill Shake)"},
        {"id": "noir_bw", "label": "Noir / Dramatic B&W (High-Contrast Monochrome)"},
        {"id": "cyberpunk", "label": "Cyberpunk / Synth (Electric Cyan-Magenta Split)"},
    ],
    "watermark_logos": [
        {"id": "none", "label": "No Platform Logo"},
        {"id": "youtube", "label": "YouTube"},
        {"id": "twitch", "label": "Twitch"},
        {"id": "kick", "label": "Kick"},
        {"id": "youtube+twitch", "label": "YouTube + Twitch"},
        {"id": "youtube+kick", "label": "YouTube + Kick"},
        {"id": "twitch+kick", "label": "Twitch + Kick"},
        {"id": "all", "label": "All (YouTube + Twitch + Kick)"},
    ],
    "dividers": [
        {"id": "neon", "label": "Neon Pulse Wave (Cyan & Magenta Cline)"},
        {"id": "fire_wave", "label": "Fire / Red Roast Wave (Crimson & Gold Pulse)"},
        {"id": "eq_bars", "label": "Spectrum EQ Bars (Live Frequency Equalizer)"},
        {"id": "electric_line", "label": "Electric Laser Sine (High-Voltage Wire)"},
        {"id": "gold_pulse", "label": "Gold Hype Pulse (Gold & White Peak Spikes)"},
        {"id": "matrix_green", "label": "Cyber Emerald Wave (Neon Green Pulse)"},
        {"id": "cyber_dots", "label": "Voice Particle Dots (Floating Neon Dots)"},
        {"id": "minimal_line", "label": "Clean Solid Line (Minimal White Bar, No Audio)"},
        {"id": "none", "label": "None (No Voice Line / No Divider)"},
    ],
    "caption_animations": [
        {"id": "default", "label": "Auto (Style Default Animation)"},
        {"id": "floating", "label": "Floating Drift / Hover (Smooth Up-Down Float + Breeze Tilt)"},
        {"id": "float_wave", "label": "Floating Wave + Pulse (Hover Float + Breathing Scale)"},
        {"id": "spring_pop", "label": "Elastic Spring Pop (Snappy Bounce Scale)"},
        {"id": "slide_up", "label": "Smooth Slide-Up Reveal (Rise & Fade In)"},
        {"id": "zoom_in", "label": "Cinema Smooth Zoom-In (Continuous Push-In)"},
        {"id": "pendulum_tilt", "label": "Pendulum Rocking Swing (Rhythmic Tilt)"},
        {"id": "jitter_shake", "label": "Hype Micro-Shake (High-Energy Vibration)"},
        {"id": "none", "label": "None / Static Text (No Movement)"},
    ],
    "word_color_modes": [
        {"id": "active_highlight", "label": "Highlight Active Word (Base + Active Accent)"},
        {"id": "multi_cycle", "label": "Multi-Color Words (Every Word Changes Color)"},
        {"id": "alternate_2", "label": "Alternate 2-Color Words (Highlight / 2nd Color)"},
        {"id": "semantic_auto", "label": "Smart Auto Keyword Colors (Wins / Rage / Numbers)"},
        {"id": "solid_all", "label": "Single Base Color All Words"},
    ],
    "caption_fonts": [
        {"id": "", "label": "Auto (Style Default Font)"},
        {"id": "Arial Black", "label": "Arial Black (Heavy Bold Viral)"},
        {"id": "Impact", "label": "Impact (Tall Condensed Roast)"},
        {"id": "Snell Roundhand", "label": "Snell Roundhand (Calligraphic Cursive)"},
        {"id": "Brush Script MT", "label": "Brush Script MT (Bold Handwritten Script)"},
        {"id": "Helvetica Neue", "label": "Helvetica Neue (Clean Modern Cinema)"},
        {"id": "Futura", "label": "Futura (Geometric Sans)"},
        {"id": "Courier New", "label": "Courier New (Monospace Typewriter)"},
    ],
}


def _load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return default


def _load_favorites() -> set[str]:
    data = _load_json(FAVORITES_FILE, [])
    return set(str(x) for x in data) if isinstance(data, list) else set()


def _save_favorites(favs: set[str]):
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    FAVORITES_FILE.write_text(json.dumps(sorted(favs), indent=2), encoding="utf-8")


def _parse_target_id(url: str) -> str:
    s = (url or "").strip()
    sl = s.lower()
    if not s:
        return ""
    if "youtube.com" in sl or "youtu.be" in sl:
        if "v=" in s:
            return s.split("v=")[1].split("&")[0]
        if "youtu.be/" in s:
            return s.split("youtu.be/")[1].split("?")[0].split("/")[0]
        if "/live/" in s:
            return s.split("/live/")[1].split("?")[0].split("/")[0]
    m_tvod = re.search(r"twitch\.tv/(?:videos|[^/\s]+/video)/(\d+)", sl)
    if m_tvod:
        return f"twitch_vod_{m_tvod.group(1)}"
    if "twitch.tv/" in sl:
        return sl.split("twitch.tv/")[1].split("/")[0].split("?")[0]
    if os.path.exists(s):
        return Path(s).stem
    return s.lstrip("#").split("/")[0]


def _parse_clip_txt(txt_path: Path) -> dict:
    info = {"title": "", "titles": [], "description": "", "hashtags": "", "raw": ""}
    if not txt_path.exists():
        return info
    try:
        raw = txt_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return info
    info["raw"] = raw
    info["titles"] = [m.strip() for m in re.findall(r"\[\d+\]\s*(.+)", raw)]
    if info["titles"]:
        info["title"] = info["titles"][0]
    m_desc = re.search(r"READY-TO-POST DESCRIPTION:\s*\n(.*?)\n={10,}", raw, re.DOTALL)
    if m_desc:
        info["description"] = m_desc.group(1).strip()
    m_tags = re.search(r"YouTube\s*:\s*(.+)", raw)
    if m_tags:
        info["hashtags"] = m_tags.group(1).strip()
    return info


def scan_all_clips() -> list[dict]:
    items = []
    if not CLIPS_DIR.exists():
        return items
    favs = _load_favorites()
    for mp4 in sorted(CLIPS_DIR.rglob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
        rel = mp4.relative_to(CLIPS_DIR)
        if rel.parts and rel.parts[0] == "upload_ready":
            continue
        folder = rel.parts[0] if len(rel.parts) > 1 else "root"
        meta = _parse_clip_txt(mp4.with_suffix(".txt"))
        m_score = re.search(r"score(\d+(?:\.\d+)?)", mp4.stem)
        score = float(m_score.group(1)) if m_score else 0.0
        m_ts = re.search(r"_(\d{2}-\d{2}-\d{2})_", mp4.stem)
        clock_ts = m_ts.group(1).replace("-", ":") if m_ts else ""
        rel_posix = rel.as_posix()
        items.append({
            "rel_path": rel_posix,
            "folder": folder,
            "filename": mp4.name,
            "name": mp4.name,
            "media_url": f"/media/{urllib.parse.quote(rel_posix)}",
            "size_mb": round(mp4.stat().st_size / (1024 * 1024), 1),
            "mtime": mp4.stat().st_mtime,
            "score": score,
            "timestamp": clock_ts,
            "favorite": rel_posix in favs,
            "title": meta["title"] or mp4.stem,
            "titles": meta["titles"],
            "description": meta["description"],
            "hashtags": meta["hashtags"],
            "meta_text": meta["raw"] or (f"{meta['title'] or mp4.stem}\n\n{meta['description']}\n{meta['hashtags']}".strip()),
        })
    return items


def _build_cli_command(payload: dict) -> list[str]:
    target = str(payload.get("target", "")).strip()
    source_kind = str(payload.get("source_kind", "auto")).strip().lower()
    cmd = [PYTHON_BIN, "-u", str(BASE_DIR / "liveclip.py")]

    if source_kind == "vod":
        cmd.extend(["--vod", target])
    elif source_kind == "video":
        cmd.extend(["--video", target])
    else:
        cmd.append(target)

    cmd.append("--no-ask")

    # Mode & Workflow
    mode = str(payload.get("mode", "standard") or "standard").strip()
    if mode:
        cmd.extend(["--mode", mode])
    workflow = str(payload.get("workflow", "highlights") or "highlights").strip()
    if workflow:
        cmd.extend(["--workflow", workflow])
    topic = str(payload.get("topic", "") or "").strip()
    if topic:
        cmd.extend(["--topic", topic])

    # Manual timestamps
    ts = str(payload.get("timestamps", "") or "").strip()
    if ts:
        cmd.extend(["--timestamps", ts])

    # Layout & Split
    layout = str(payload.get("layout", "split") or "split").strip()
    cmd.extend(["--layout", layout])
    div_val = str(payload.get("divider", "") or "").strip()
    if div_val:
        cmd.extend(["--divider", div_val])
    if layout == "split":
        cmd.extend(["--split-style", str(payload.get("split_style", "balanced") or "balanced")])
        fbox = str(payload.get("facecam_box", "") or "").strip()
        if fbox:
            cmd.extend(["--facecam-box", fbox])
        gbox = str(payload.get("gameplay_box", "") or "").strip()
        if gbox:
            cmd.extend(["--gameplay-box", gbox])
        if payload.get("redetect_facecam"):
            cmd.append("--redetect-facecam")

    # Clip timing & limits
    clip_len = str(payload.get("clip_length", "60")).strip()
    if clip_len == "30":
        cmd.extend(["--before", "20", "--after", "10"])
    elif clip_len == "15":
        cmd.extend(["--before", "7", "--after", "8"])
    else:
        cmd.extend(["--before", "15", "--after", "45"])

    if payload.get("max_clips"):
        cmd.extend(["--max-clips", str(int(payload["max_clips"]))])
    if payload.get("min_gap"):
        cmd.extend(["--min-gap", str(payload["min_gap"])])

    # Audio & Captions
    audio = str(payload.get("audio", "keep") or "keep")
    cmd.extend(["--audio", audio])
    cap_style = str(payload.get("caption_style", "hormozi") or "hormozi").strip()
    ep = str(payload.get("edit_preset", "hype") or "hype").strip()
    no_caps = (mode == "none") or (ep == "none") or (cap_style == "none") or (payload.get("captions") is False)
    no_editing = mode in ("captions_only", "none") or ep in ("captions_only", "none")
    if not no_caps:
        cmd.append("--captions")
        cmd.extend(["--caption-style", cap_style])
        cmd.extend(["--caption-position", str(payload.get("caption_position", "safe") or "safe")])
        if payload.get("caption_bg_opacity") is not None:
            cmd.extend(["--caption-bg-opacity", str(float(payload.get("caption_bg_opacity") or 75))])
        if payload.get("caption_size") is not None:
            cmd.extend(["--caption-size", str(float(payload.get("caption_size") or 100))])
        cap_anim = str(payload.get("caption_animation", "default") or "default").strip()
        if cap_anim:
            cmd.extend(["--caption-animation", cap_anim])
        wcm_val = str(payload.get("word_color_mode", "active_highlight") or "active_highlight").strip()
        if wcm_val:
            cmd.extend(["--word-color-mode", wcm_val])
        if payload.get("highlight_color"):
            cmd.extend(["--highlight-color", str(payload.get("highlight_color"))])
        if payload.get("base_text_color"):
            cmd.extend(["--base-text-color", str(payload.get("base_text_color"))])
        if payload.get("alt_word_color"):
            cmd.extend(["--alt-word-color", str(payload.get("alt_word_color"))])
        cap_font = str(payload.get("custom_font", "") or "").strip()
        if cap_font:
            cmd.extend(["--font", cap_font])
        cmd.extend(["--language", str(payload.get("language", "en") or "en")])
    else:
        cmd.append("--no-captions")

    custom_cap = str(payload.get("custom_caption", "") or "").strip()
    if custom_cap and not no_caps:
        cmd.extend(["--custom-caption", custom_cap])

    # Editing Preset & Quality
    if ep:
        cmd.extend(["--edit-preset", ep])
    cmd.extend(["--clip-quality", str(payload.get("clip_quality", "high") or "high")])

    # Watermark & Platform Logo
    wm = str(payload.get("watermark") or payload.get("watermark_image") or "").strip()
    if wm:
        cmd.extend(["--watermark", wm])
    wm_logo = str(payload.get("watermark_logo", "none") or "none").strip()
    if wm_logo:
        cmd.extend(["--watermark-logo", wm_logo])
    wm_size = str(payload.get("watermark_size", "180") or "180").strip()
    if wm_size:
        cmd.extend(["--watermark-size", wm_size])
    wm_pos = str(payload.get("watermark_position", "top-right") or "top-right").strip()
    if wm_pos:
        cmd.extend(["--watermark-position", wm_pos])
    wm_op = str(payload.get("watermark_opacity", "") or "").strip()
    if wm_op:
        cmd.extend(["--watermark-opacity", wm_op])
    wm_blend = str(payload.get("watermark_blend", "") or "").strip()
    if wm_blend:
        cmd.extend(["--watermark-blend", wm_blend])

    # Toggles
    cmd.append("--no-auto-hook" if no_editing or not payload.get("auto_hook", True) else "--auto-hook")
    if no_editing:
        cmd.extend(["--no-outro-cta", "--no-sfx", "--no-slow-zoom", "--no-impact-shake", "--no-color-pop", "--no-cold-open", "--no-fail-slomo", "--no-freeze-zoom", "--no-punch-in", "--no-game-zoom"])
    cmd.append("--face-track" if payload.get("face_track", False) else "--no-face-track")
    cmd.append("--clip-track" if payload.get("clip_track", True) else "--no-clip-track")
    if payload.get("allow_repeats") and "--from-start" not in cmd:
        cmd.append("--from-start")
    if payload.get("trim_silence"):
        cmd.append("--trim-silence")
    if payload.get("remove_fillers"):
        cmd.append("--remove-fillers")
    if payload.get("bleep"):
        cmd.append("--bleep")
    if payload.get("from_start"):
        cmd.append("--from-start")

    # Optional Pexels B-Roll & Cookies
    pexels_key = str(payload.get("pexels_key", "") or "").strip()
    if pexels_key:
        cmd.extend(["--pexels-key", pexels_key])
    cookies_browser = str(payload.get("cookies_from_browser", "") or "").strip()
    if cookies_browser:
        cmd.extend(["--cookies-from-browser", cookies_browser])
    elif (BASE_DIR / "cookies.txt").exists():
        cmd.extend(["--cookies", str(BASE_DIR / "cookies.txt")])

    return cmd


def _score_gameplay_with_facecam_frame(img_path: Path) -> tuple[float, bool]:
    """
    Scores a candidate 16:9 snapshot frame for manual framing:
    - Strongly REWARDS frames with gameplay action/HUD + a corner/side facecam box.
    - Strongly PENALIZES full-screen 'Just Chatting' talking-head intros (large centered face)
      or dark/static 'Starting Soon' screens.
    Returns `(score, is_gameplay_with_corner_cam)`.
    """
    try:
        import cv2
        import numpy as np
        img = cv2.imread(str(img_path))
        if img is None or img.size == 0:
            return -999.0, False
        h, w = img.shape[:2]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Penalize very dark / blank / Starting Soon screens
        brightness = float(np.mean(gray))
        edges = cv2.Canny(gray, 60, 150)
        edge_density = float(np.mean(edges > 0))
        score = edge_density * 220.0 + (15.0 if 25.0 <= brightness <= 230.0 else -50.0)

        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        clf = cv2.CascadeClassifier(cascade_path)
        # Detect faces on scaled-down frame for speed (~15ms)
        scale_f = min(1.0, 640.0 / max(1, w))
        small = cv2.resize(gray, (max(1, int(w * scale_f)), max(1, int(h * scale_f))))
        faces = clf.detectMultiScale(small, scaleFactor=1.15, minNeighbors=4, minSize=(22, 22))
        if len(faces) == 0:
            return score, False

        sh, sw = small.shape[:2]
        has_corner_cam = False
        has_fullscreen_chat = False
        for (fx, fy, fw, fh) in faces:
            cx_n = (fx + fw * 0.5) / max(1, sw)
            cy_n = (fy + fh * 0.5) / max(1, sh)
            w_n = fw / max(1, sw)
            h_n = fh / max(1, sh)
            is_center = (0.28 <= cx_n <= 0.72) and (0.18 <= cy_n <= 0.80)
            is_large_face = (h_n >= 0.20) or (w_n >= 0.14)
            if is_center and is_large_face:
                has_fullscreen_chat = True
            elif (cx_n < 0.28 or cx_n > 0.72 or cy_n < 0.28 or cy_n > 0.72) and w_n < 0.24:
                has_corner_cam = True

        if has_corner_cam and not has_fullscreen_chat:
            return score + 140.0, True
        if has_fullscreen_chat and not has_corner_cam:
            return score - 120.0, False
        return score, has_corner_cam
    except Exception:
        return 0.0, False


def _probe_stream_duration_sec(source: str, is_local: bool, cookie_args: list, js_args: list) -> float:
    try:
        if is_local:
            r = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", source],
                capture_output=True, text=True, timeout=6
            )
            if r.returncode == 0 and r.stdout.strip():
                return float(r.stdout.strip())
        else:
            r = subprocess.run(
                ["yt-dlp", "--no-playlist", "--print", "duration"] + cookie_args + js_args + [source],
                capture_output=True, text=True, timeout=12
            )
            if r.returncode == 0 and r.stdout.strip():
                val = r.stdout.strip().splitlines()[0].strip()
                if val.replace(".", "", 1).isdigit():
                    return float(val)
    except Exception:
        pass
    return 0.0


def grab_snapshot_frame(target: str, cookies_browser: str = "", seek_time: str = "") -> tuple[Path, int, int]:
    """
    Grabs a single crisp 16:9 frame snapshot from a local video, YouTube Live/VOD,
    or Twitch Live/VOD for interactive mouse mapping of facecam & gameplay.
    When `seek_time` is blank, automatically skips full-screen 'Just Chatting' intro frames
    by sampling deeper into the VOD and picking the best Gameplay + Corner Facecam frame!
    """
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    tid = re.sub(r"[^a-zA-Z0-9_-]", "_", _parse_target_id(target) or "stream")
    out_jpg = UPLOADS_DIR / f"frame_{tid}.jpg"
    if out_jpg.exists():
        out_jpg.unlink()

    cleaned = target.strip().strip('"').strip("'").replace("\\ ", " ")
    stream_direct = None
    custom_seek = seek_time.strip()
    yt_err_detail = ""
    cookie_args = []
    js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]

    local_candidates = [
        Path(cleaned),
        BASE_DIR / cleaned,
        UPLOADS_DIR / cleaned,
        CLIPS_DIR / cleaned,
    ]
    local_hit = next((str(p) for p in local_candidates if p.exists() and p.is_file()), None)

    if local_hit:
        stream_direct = local_hit
        seek_args = ["-ss", custom_seek] if custom_seek else []
    else:
        if cookies_browser:
            cookie_args = ["--cookies-from-browser", cookies_browser]
        elif (BASE_DIR / "cookies.txt").exists():
            cookie_args = ["--cookies", str(BASE_DIR / "cookies.txt")]

        # Resolve direct video URL via yt-dlp -g (fast, downloads 0 MB)
        cmd_url = [
            "yt-dlp", "-g", "-f", "bestvideo[height<=1080][ext=mp4]/best[height<=1080]/best",
        ] + cookie_args + js_args + [cleaned]
        res_u = subprocess.run(cmd_url, capture_output=True, text=True, timeout=30)
        urls = [ln.strip() for ln in (res_u.stdout or "").splitlines() if ln.strip().startswith("http")]
        if urls:
            stream_direct = urls[0]
        else:
            yt_err_detail = (res_u.stderr or "").strip().splitlines()[-1] if (res_u.stderr or "").strip() else ""
            # Twitch live fallback via streamlink --stream-url
            if "twitch.tv" in cleaned.lower() and shutil.which("streamlink"):
                r_sl = subprocess.run(["streamlink", "--stream-url", cleaned, "best"], capture_output=True, text=True, timeout=20)
                if r_sl.returncode == 0 and r_sl.stdout.strip().startswith("http"):
                    stream_direct = r_sl.stdout.strip()
        seek_args = ["-ss", custom_seek] if custom_seek else []

    if not stream_direct:
        hint = f" ({yt_err_detail[:140]})" if yt_err_detail else ""
        raise RuntimeError(f"Could not resolve stream URL to grab a preview frame. Check link/cookies or internet access.{hint}")

    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    net_args = ["-user_agent", ua, "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "3"] if str(stream_direct).startswith("http") else []

    # Smart Auto-Skip Intro: when no manual seek_time is provided, sample 3 deeper timestamps
    # and pick the frame where the streamer is actually playing the game with a corner facecam!
    from types import SimpleNamespace
    r_ff = SimpleNamespace(returncode=1, stderr="")
    if not custom_seek:
        dur = _probe_stream_duration_sec(local_hit or cleaned, bool(local_hit), cookie_args, js_args)
        if dur >= 1800:
            cand_secs = [round(dur * 0.30), round(dur * 0.52), round(dur * 0.74)]
        elif dur >= 180:
            cand_secs = [round(dur * 0.35), round(dur * 0.58), round(dur * 0.78)]
        elif dur >= 25:
            cand_secs = [round(dur * 0.45), round(dur * 0.72)]
        else:
            cand_secs = [10] if local_hit else [1500, 2700, 5]

        best_score = -9999.0
        best_tmp = None
        tmp_cands = []
        for idx_c, sec_c in enumerate(cand_secs):
            cand_jpg = UPLOADS_DIR / f".tmp_cand_{tid}_{idx_c}.jpg"
            tmp_cands.append(cand_jpg)
            if cand_jpg.exists():
                cand_jpg.unlink()
            cmd_c = ["ffmpeg", "-v", "error", "-y"] + net_args + ["-ss", str(sec_c), "-i", stream_direct, "-vframes", "1", "-q:v", "2", str(cand_jpg)]
            rc = subprocess.run(cmd_c, capture_output=True, text=True, timeout=20)
            r_ff = rc
            if rc.returncode == 0 and cand_jpg.exists() and cand_jpg.stat().st_size > 0:
                sc, is_gp_cam = _score_gameplay_with_facecam_frame(cand_jpg)
                if sc > best_score:
                    best_score = sc
                    best_tmp = cand_jpg
                if is_gp_cam and sc >= 145.0:
                    break  # Found a crisp gameplay + corner facecam frame immediately!
        if best_tmp and best_tmp.exists():
            shutil.copy2(best_tmp, out_jpg)
        for p_c in tmp_cands:
            try:
                if p_c.exists():
                    p_c.unlink()
            except Exception:
                pass

    if not out_jpg.exists() or out_jpg.stat().st_size == 0:
        cmd_ff = ["ffmpeg", "-v", "error", "-y"] + net_args + seek_args + ["-i", stream_direct, "-vframes", "1", "-q:v", "2", str(out_jpg)]
        r_ff = subprocess.run(cmd_ff, capture_output=True, text=True, timeout=25)
    if (r_ff.returncode != 0 or not out_jpg.exists() or out_jpg.stat().st_size == 0) and seek_args:
        # Retry at t=0 if video is shorter than seek offset or live stream rejects -ss
        cmd_ff0 = ["ffmpeg", "-v", "error", "-y"] + net_args + ["-i", stream_direct, "-vframes", "1", "-q:v", "2", str(out_jpg)]
        r_ff = subprocess.run(cmd_ff0, capture_output=True, text=True, timeout=25)

    # Fallback: If YouTube/Kick/Twitch CDN returned 403 to raw FFmpeg, grab a 2s snippet via yt-dlp directly
    if (not out_jpg.exists() or out_jpg.stat().st_size == 0) and not local_hit:
        tmp_snip = UPLOADS_DIR / f".tmp_snip_{tid}_{int(time.time())}.mp4"
        try:
            def _to_sec(ts_s: str) -> float:
                s = (ts_s or "").strip()
                if not s:
                    return 5.0
                if ":" in s:
                    ps = [float(x) for x in s.split(":")]
                    return ps[0] * 3600 + ps[1] * 60 + ps[2] if len(ps) == 3 else ps[0] * 60 + ps[1]
                return max(0.0, float(s))

            s_sec = _to_sec(custom_seek) if custom_seek else 5.0
            e_sec = s_sec + 2.5
            cmd_yt_snip = [
                "yt-dlp", "--no-playlist", "-f", "best[height<=1080][ext=mp4]/bestvideo[height<=1080]/best",
                "--download-sections", f"*{s_sec:.1f}-{e_sec:.1f}",
                "-o", str(tmp_snip),
            ] + cookie_args + js_args + [cleaned]
            subprocess.run(cmd_yt_snip, capture_output=True, text=True, timeout=35)
            snip_files = [tmp_snip] if tmp_snip.exists() else list(UPLOADS_DIR.glob(f".tmp_snip_{tid}_*"))
            if snip_files:
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-i", str(snip_files[0]), "-vframes", "1", "-q:v", "2", str(out_jpg)],
                    capture_output=True, text=True, timeout=15
                )
        except Exception:
            pass
        finally:
            for p_tmp in UPLOADS_DIR.glob(f".tmp_snip_{tid}_*"):
                try:
                    p_tmp.unlink()
                except Exception:
                    pass

    # Live-stream pipe fallback (when --download-sections isn't supported on a live HLS stream)
    if (not out_jpg.exists() or out_jpg.stat().st_size == 0) and not local_hit:
        try:
            p_yt = subprocess.Popen(
                ["yt-dlp", "--no-playlist", "-f", "best[height<=1080]/bestvideo[height<=1080]/best", "-o", "-"] + cookie_args + js_args + [cleaned],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            try:
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-i", "pipe:0", "-vframes", "1", "-q:v", "2", str(out_jpg)],
                    stdin=p_yt.stdout, capture_output=True, timeout=20
                )
            finally:
                try:
                    p_yt.kill()
                    p_yt.wait(timeout=3)
                except Exception:
                    pass
        except Exception:
            pass

    if not out_jpg.exists() or out_jpg.stat().st_size == 0:
        ff_err = (r_ff.stderr or "").strip().splitlines()[-1] if (r_ff.stderr or "").strip() else ""
        detail = f" ({ff_err[:140]})" if ff_err else ""
        raise RuntimeError(f"FFmpeg failed to extract a preview frame from this stream.{detail}")

    # Probe exact pixel dimensions of grabbed frame
    w, h = 1920, 1080
    r_pr = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(out_jpg)],
        capture_output=True, text=True, timeout=5
    )
    if "x" in (r_pr.stdout or ""):
        try:
            ws, hs = r_pr.stdout.strip().split("x", 1)
            w, h = int(ws), int(hs)
        except Exception:
            pass
    return out_jpg, w, h


_WHISPER_MODEL_CACHE = None
_WHISPER_LOCK = threading.Lock()
_FILLER_WORDS = {"um", "uh", "uhh", "umm", "er", "erm", "hmm", "ah", "like", "literally", "basically"}


def _get_whisper_model():
    global _WHISPER_MODEL_CACHE
    with _WHISPER_LOCK:
        if _WHISPER_MODEL_CACHE is None:
            from faster_whisper import WhisperModel
            cool_w_threads = min(4, max(2, (os.cpu_count() or 4) // 2))
            _WHISPER_MODEL_CACHE = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=cool_w_threads)
        return _WHISPER_MODEL_CACHE


def analyze_reference_video_style(target: str, cookies_browser: str = "") -> dict:
    """
    Local 'Copy Video Style' analyzer (inspired by opus-pro/opus-skills).
    Samples frames from a reference short/video URL or local file to extract:
      - Layout & split-screen ratio
      - Color mood & best matching editing preset
      - Dominant vibrant highlight color hex
      - Cut frequency / pacing & best caption style
      - Caption vertical placement (top / middle / bottom)
    """
    import cv2
    import numpy as np

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    cleaned = target.strip().strip('"').strip("'").replace("\\ ", " ")
    temp_vid = None
    video_path = None

    if os.path.exists(cleaned):
        video_path = Path(cleaned)
    else:
        tid = re.sub(r"[^a-zA-Z0-9_-]", "_", _parse_target_id(cleaned) or uuid.uuid4().hex[:8])
        temp_vid = UPLOADS_DIR / f"style_dl_{tid}.mp4"
        if temp_vid.exists():
            temp_vid.unlink()
        js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]
        cookie_args = []
        if cookies_browser:
            cookie_args = ["--cookies-from-browser", cookies_browser]
        elif (BASE_DIR / "cookies.txt").exists():
            cookie_args = ["--cookies", str(BASE_DIR / "cookies.txt")]
        cmd = [
            "yt-dlp", "-f", "best[height<=720][ext=mp4]/best[height<=720]/best",
            "--download-sections", "*0:00-0:22",
            "--force-keyframes-at-cuts",
            "-o", str(temp_vid),
        ] + cookie_args + js_args + [cleaned]
        subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if not temp_vid.exists() or temp_vid.stat().st_size == 0:
            # Fallback: grab full short without download-sections (fast for <60s shorts)
            cmd2 = [
                "yt-dlp", "-f", "best[height<=720][ext=mp4]/best[height<=720]/best",
                "--max-filesize", "40M",
                "-o", str(temp_vid),
            ] + cookie_args + js_args + [cleaned]
            subprocess.run(cmd2, capture_output=True, text=True, timeout=60)
        if not temp_vid.exists() or temp_vid.stat().st_size == 0:
            raise RuntimeError("Could not download reference video. Check the link or upload a local .mp4 short.")
        video_path = temp_vid

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("OpenCV could not open reference video.")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = (total_frames / fps) if (total_frames > 0 and fps > 0) else 15.0
    sample_count = 16
    indices = [int(i * max(1, total_frames - 1) / sample_count) for i in range(sample_count)] if total_frames > sample_count else list(range(0, max(1, total_frames), max(1, total_frames // sample_count or 1)))

    frames = []
    for idx in indices[:sample_count]:
        if total_frames > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, fr = cap.read()
        if ok and fr is not None:
            frames.append(fr)
    cap.release()

    if temp_vid and temp_vid.exists():
        try:
            temp_vid.unlink()
        except Exception:
            pass

    if not frames:
        raise RuntimeError("No readable video frames found in reference video.")

    # Save middle frame as preview image
    preview_name = f"style_ref_{uuid.uuid4().hex[:8]}.jpg"
    preview_path = UPLOADS_DIR / preview_name
    mid_fr = frames[len(frames) // 2]
    cv2.imwrite(str(preview_path), mid_fr, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

    h, w = mid_fr.shape[:2]
    is_vertical = h > w

    # 1. Color & Mood Analysis
    sats, vals, contrasts = [], [], []
    accent_hsvs = []
    zone_edges = [0.0, 0.0, 0.0]  # top, middle, bottom
    seam_profile = np.zeros(h, dtype=np.float64)
    prev_hist = None
    hard_cuts = 0

    for fr in frames:
        small = cv2.resize(fr, (360, int(360 * h / max(1, w))))
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sats.append(float(np.mean(hsv[:, :, 1])))
        vals.append(float(np.mean(hsv[:, :, 2])))
        contrasts.append(float(np.std(gray)))

        # Vivid highlight pixels (high S and high V — often viral captions or neon graphics)
        mask = (hsv[:, :, 1] > 145) & (hsv[:, :, 2] > 155)
        if np.any(mask):
            accent_hsvs.append(hsv[mask])

        # Cut detection via histogram correlation
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None:
            corr = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL)
            if corr < 0.62:
                hard_cuts += 1
        prev_hist = hist

        # Edge density in top / middle / bottom bands (caption zone)
        edges = cv2.Canny(gray, 110, 220)
        sh = edges.shape[0]
        zone_edges[0] += float(np.mean(edges[int(sh * 0.12):int(sh * 0.34), :]))
        zone_edges[1] += float(np.mean(edges[int(sh * 0.38):int(sh * 0.64), :]))
        zone_edges[2] += float(np.mean(edges[int(sh * 0.68):int(sh * 0.88), :]))

        # Horizontal split-seam detection on full height
        g_full = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        row_diff = np.mean(np.abs(np.diff(g_full.astype(np.float32), axis=0)), axis=1)
        seam_profile[:len(row_diff)] += row_diff

    avg_sat = float(np.mean(sats))
    avg_val = float(np.mean(vals))
    avg_con = float(np.mean(contrasts))
    cuts_per_min = round((hard_cuts / max(3.0, min(duration, 25.0))) * 60.0, 1)

    # Detect split seam between 28% and 56% height
    layout = "split"
    split_style = "balanced"
    if is_vertical:
        y0, y1 = int(h * 0.28), int(h * 0.56)
        band = seam_profile[y0:y1]
        if len(band) > 5:
            peak_idx = int(np.argmax(band))
            peak_val = float(band[peak_idx])
            med_val = float(np.median(seam_profile[int(h * 0.15):int(h * 0.85)])) + 1e-5
            if peak_val > med_val * 2.1:
                seam_ratio = (y0 + peak_idx) / float(h)
                layout = "split"
                if seam_ratio < 0.36:
                    split_style = "gameplay"
                elif seam_ratio > 0.46:
                    split_style = "reaction"
                else:
                    split_style = "balanced"
            else:
                # Check if top/bottom are blurred (blur layout) vs full crop
                g_mid = cv2.cvtColor(mid_fr, cv2.COLOR_BGR2GRAY)
                lap_top = float(cv2.Laplacian(g_mid[:int(h * 0.2), :], cv2.CV_64F).var())
                lap_ctr = float(cv2.Laplacian(g_mid[int(h * 0.35):int(h * 0.65), :], cv2.CV_64F).var()) + 1e-5
                layout = "blur" if (lap_top < lap_ctr * 0.22) else "crop"

    # Extract dominant vivid highlight hex
    highlight_color = "#22c55e"
    if accent_hsvs:
        all_acc = np.concatenate(accent_hsvs, axis=0)
        med_hsv = np.median(all_acc, axis=0).astype(np.uint8).reshape(1, 1, 3)
        bgr = cv2.cvtColor(med_hsv, cv2.COLOR_HSV2BGR)[0, 0]
        highlight_color = f"#{int(bgr[2]):02x}{int(bgr[1]):02x}{int(bgr[0]):02x}"

    # Map color + pacing to Edit Preset & Caption Style
    if avg_sat < 26:
        edit_preset = "noir_bw"
        mood_label = "High-Contrast Monochrome"
    elif avg_sat > 125 and avg_con > 55:
        edit_preset = "gta6" if cuts_per_min < 25 else "cyberpunk"
        mood_label = "Ultra-Vibrant Neon"
    elif avg_val < 72:
        edit_preset = "horror_dark" if avg_sat < 70 else "rage_hard"
        mood_label = "Dark & Dramatic"
    elif cuts_per_min >= 24:
        edit_preset = "hyper_fast"
        mood_label = "Hyper-Fast Viral Pacing"
    elif avg_con > 64:
        edit_preset = "hype"
        mood_label = "Punchy High-Contrast Hype"
    elif avg_sat < 75 and cuts_per_min < 10:
        edit_preset = "podcast"
        mood_label = "Clean Editorial / Storytime"
    else:
        edit_preset = "cinematic" if avg_con < 52 else "clean"
        mood_label = "Balanced Cinematic"

    if cuts_per_min >= 24:
        caption_style = "word_by_word"
        pacing_label = "Ultra-Fast"
    elif cuts_per_min >= 14:
        caption_style = "hormozi"
        pacing_label = "Fast / High-Retention"
    elif avg_sat > 120:
        caption_style = "gta_vice"
        pacing_label = "Energetic Neon"
    elif avg_con > 65:
        caption_style = "mrbeast"
        pacing_label = "Punchy Impact"
    else:
        caption_style = "active_pill"
        pacing_label = "Smooth Conversational"

    pos_idx = int(np.argmax(zone_edges))
    position = ["top", "middle", "bottom"][pos_idx]

    return {
        "ok": True,
        "preview_url": f"/api/frame/{urllib.parse.quote(preview_name)}",
        "resolution": f"{w}x{h}",
        "duration": round(duration, 1),
        "cuts_per_min": cuts_per_min,
        "pacing_label": pacing_label,
        "mood_label": mood_label,
        "avg_saturation": round(avg_sat, 1),
        "avg_contrast": round(avg_con, 1),
        "recommended_template": {
            "id": f"tpl_copied_{uuid.uuid4().hex[:6]}",
            "name": f"Copied: {mood_label.split()[0]}",
            "caption_style": caption_style,
            "edit_preset": edit_preset,
            "layout": layout,
            "split_style": split_style,
            "position": position,
            "highlight_color": highlight_color,
            "text_color": "#ffffff",
            "uppercase": caption_style in ("hormozi", "mrbeast", "word_by_word", "gta_vice"),
            "emojis": cuts_per_min >= 12,
            "watermark_logo": "none",
            "watermark_path": "",
            "is_default": False,
        },
    }


def transcribe_clip_words(clip_path: Path) -> dict:
    """Word-level Whisper transcription with filler & dead-air detection for AI Producer."""
    cache_path = clip_path.with_suffix(".words.json")
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and "words" in cached:
                return cached
        except Exception:
            pass

    model = _get_whisper_model()
    segments, info = model.transcribe(str(clip_path), word_timestamps=True, vad_filter=True)
    words = []
    idx = 0
    for seg in segments:
        for w in (seg.words or []):
            txt = (w.word or "").strip()
            if not txt:
                continue
            clean = re.sub(r"[^a-zA-Z']", "", txt).lower()
            words.append({
                "id": idx,
                "word": txt,
                "start": round(float(w.start), 3),
                "end": round(float(w.end), 3),
                "is_filler": clean in _FILLER_WORDS,
                "pause_after": 0.0,
            })
            idx += 1

    for i in range(len(words) - 1):
        gap = max(0.0, words[i + 1]["start"] - words[i]["end"])
        words[i]["pause_after"] = round(gap, 3)

    duration = round(float(getattr(info, "duration", 0) or (words[-1]["end"] if words else 30.0)), 2)
    result = {"duration": duration, "words": words}
    try:
        cache_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    except Exception:
        pass
    return result


def render_producer_cut(src: Path, keep_segments: list[list[float]], opts: dict) -> Path:
    """
    AI Producer FFmpeg renderer:
      - Surgically cuts out deleted words / dead-air pauses via trim+atrim+concat
      - Applies optional Lower-Third speaker title card, Top Hook Banner, Progress Bar, Color Grade & Speed
    """
    # Merge adjacent/overlapping segments
    cleaned_segs = []
    for seg in sorted(keep_segments, key=lambda x: float(x[0])):
        s, e = max(0.0, float(seg[0])), float(seg[1])
        if e - s < 0.06:
            continue
        if cleaned_segs and s <= cleaned_segs[-1][1] + 0.12:
            cleaned_segs[-1][1] = max(cleaned_segs[-1][1], e)
        else:
            cleaned_segs.append([s, e])
    if not cleaned_segs:
        raise RuntimeError("No words/segments left to keep! Restore at least one word.")

    speed = min(1.5, max(0.75, float(opts.get("speed", 1.0) or 1.0)))
    color_preset = str(opts.get("color_preset", "none") or "none")
    lower_name = str(opts.get("lower_name", "") or "").strip()
    lower_role = str(opts.get("lower_role", "") or "").strip()
    hook_text = str(opts.get("hook_text", "") or "").strip()
    progress_bar = bool(opts.get("progress_bar", False))
    progress_color = str(opts.get("progress_color", "#22c55e") or "#22c55e").lstrip("#")
    if not re.match(r"^[0-9a-fA-F]{6}$", progress_color):
        progress_color = "22c55e"

    total_out_dur = sum(e - s for s, e in cleaned_segs) / speed
    save_as_new = bool(opts.get("save_as_new", True))
    out_path = (
        src.parent / f"{src.stem}_producer_{int(time.time()) % 10000}{src.suffix}"
        if save_as_new
        else src.parent / f".tmp_prod_{src.stem}_{int(time.time())}{src.suffix}"
    )

    fc_parts = []
    concat_in = []
    for i, (s, e) in enumerate(cleaned_segs):
        fc_parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        fc_parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
        concat_in.append(f"[v{i}][a{i}]")

    n = len(cleaned_segs)
    fc_parts.append(f"{''.join(concat_in)}concat=n={n}:v=1:a=1[vcat][acat]")

    v_filters = []
    if abs(speed - 1.0) > 0.01:
        v_filters.append(f"setpts={1.0 / speed:.4f}*PTS")
    def _color_grade_vf(preset: str) -> str:
        p = (preset or "none").strip().lower()
        return {
            "dlss_ultra": "hqdn3d=1.2:1.2:3:3,cas=0.65,unsharp=5:5:0.50:3:3:0.0,eq=contrast=1.06:saturation=1.10",
            "hdr_oled": "eq=contrast=1.16:saturation=1.24:gamma=0.95:brightness=-0.01,cas=0.45,curves=m='0/0 0.22/0.17 0.5/0.52 0.82/0.88 1/1'",
            "esports_clarity": "hqdn3d=1.0:1.0:2.5:2.5,cas=0.75,eq=contrast=1.14:saturation=1.22:brightness=0.02",
            "teal_orange": "eq=contrast=1.12:saturation=1.16:gamma=0.97,colorbalance=rs=0.06:gs=-0.02:bs=-0.08:rm=0.04:bm=-0.04:rh=0.05:bh=-0.03,cas=0.30",
            "gta6_vice": "eq=contrast=1.14:saturation=1.34:gamma=0.98,colorbalance=rs=0.08:gs=0.01:bs=0.05:rh=0.09:gh=-0.02:bh=0.06,cas=0.40",
            "golden_hour": "eq=contrast=1.08:saturation=1.18:brightness=0.02,colorbalance=rs=0.09:gs=0.03:bs=-0.07:rh=0.08:gh=0.02:bh=-0.05",
            "cyber_cold": "eq=contrast=1.15:saturation=0.88:gamma=0.93,colorbalance=rs=-0.05:gs=0.01:bs=0.08:rh=-0.03:bh=0.06,cas=0.35",
            "vibrant": "eq=contrast=1.12:saturation=1.28:brightness=0.02",
            "cinematic": "eq=contrast=1.10:saturation=0.92:gamma=0.96,colorbalance=rs=0.04:bs=-0.04",
            "noir": "hue=s=0,eq=contrast=1.25",
            "neon": "eq=contrast=1.15:saturation=1.42,colorbalance=rs=0.05:bs=0.07",
        }.get(p, "")

    cg_vf_prod = _color_grade_vf(color_preset)
    if cg_vf_prod:
        v_filters.append(cg_vf_prod)

    def _esc(txt: str) -> str:
        return txt.replace("\\", "").replace("'", "").replace(":", " ").replace("%", "")[:64]

    if hook_text:
        st = _esc(hook_text)
        v_filters.append(
            f"drawbox=x=55:y=95:w=iw-110:h=98:color=black@0.74:t=fill,"
            f"drawtext=text='{st}':fontcolor=white:fontsize=42:x=(w-text_w)/2:y=126"
        )

    if lower_name:
        sn = _esc(lower_name)
        sr = _esc(lower_role)
        en = "enable='between(t,0.4,4.6)'"
        v_filters.append(f"drawbox=x=48:y=ih-280:w=560:h=112:color=black@0.78:t=fill:{en}")
        v_filters.append(f"drawbox=x=48:y=ih-280:w=10:h=112:color=0x{progress_color}:t=fill:{en}")
        v_filters.append(f"drawtext=text='{sn}':fontcolor=white:fontsize=40:x=76:y=ih-262:{en}")
        if sr:
            v_filters.append(f"drawtext=text='{sr}':fontcolor=0xd4d4d8:fontsize=28:x=76:y=ih-210:{en}")

    if progress_bar and total_out_dur > 0.2:
        v_filters.append(f"drawbox=x=0:y=0:w=iw:h=10:color=black@0.45:t=fill")
        v_filters.append(f"drawbox=x=0:y=0:w='iw*min(1,t/{total_out_dur:.3f})':h=10:color=0x{progress_color}:t=fill")

    burn_captions = str(opts.get("burn_captions", "none") or "none").strip()
    remapped_words = opts.get("remapped_words") or []
    tmp_ass_path = None
    if burn_captions and burn_captions != "none" and isinstance(remapped_words, list) and remapped_words:
        try:
            from types import SimpleNamespace
            import liveclip
            ns_words = [
                SimpleNamespace(
                    word=str(w.get("word", "")).strip(),
                    start=max(0.0, float(w.get("start", 0)) / speed),
                    end=max(0.05, float(w.get("end", 0.2)) / speed),
                )
                for w in remapped_words
                if str(w.get("word", "")).strip()
            ]
            if ns_words:
                cap_y_pct = float(opts.get("caption_y_pct") or 78.0)
                prod_margin_v = max(90, min(1760, int(round((1.0 - (cap_y_pct / 100.0)) * 1920))))
                ass_hi = f"&H00{progress_color[4:6]}{progress_color[2:4]}{progress_color[0:2]}&".upper()
                tmp_ass_path = src.parent / f".tmp_prod_cap_{int(time.time())}_{uuid.uuid4().hex[:6]}.ass"
                liveclip.create_highlighted_ass_subtitles(
                    ns_words,
                    str(tmp_ass_path),
                    video_width=1080,
                    video_height=1920,
                    margin_v=prod_margin_v,
                    caption_style=burn_captions,
                    highlight_color=ass_hi,
                    clip_duration=total_out_dur,
                    semantic_colors=(str(opts.get("word_color_mode") or "active_highlight") == "semantic_auto"),
                    custom_font=str(opts.get("custom_font") or "").strip() or None,
                    caption_bg_opacity=float(opts.get("caption_bg_opacity") or 75.0),
                    caption_size=float(opts.get("caption_size") or 100.0),
                    caption_animation=str(opts.get("caption_animation") or "default"),
                    word_color_mode=str(opts.get("word_color_mode") or "active_highlight"),
                    base_text_color=str(opts.get("base_text_color") or "#ffffff"),
                    alt_word_color=str(opts.get("alt_word_color") or "#38dfff"),
                )
                esc_ass = str(tmp_ass_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
                fdir = str((BASE_DIR / "assets" / "fonts").resolve()).replace("\\", "/").replace(":", "\\:")
                v_filters.append(f"ass='{esc_ass}':fontsdir='{fdir}'")
        except Exception as cap_ex:
            print(f"[AI Producer] Caption burn warning: {cap_ex}")

    if v_filters:
        fc_parts.append(f"[vcat]{','.join(v_filters)}[vout]")
        v_map = "[vout]"
    else:
        v_map = "[vcat]"

    if abs(speed - 1.0) > 0.01:
        fc_parts.append(f"[acat]atempo={speed:.4f}[aout]")
        a_map = "[aout]"
    else:
        a_map = "[acat]"

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-filter_complex", ";".join(fc_parts),
        "-map", v_map, "-map", a_map,
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if tmp_ass_path and tmp_ass_path.exists():
        tmp_ass_path.unlink(missing_ok=True)
    if res.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"FFmpeg AI Producer render failed: {res.stderr[-300:]}")
    if not save_as_new:
        shutil.move(str(out_path), str(src))
        out_path = src
    else:
        if src.with_suffix(".txt").exists():
            shutil.copy2(src.with_suffix(".txt"), out_path.with_suffix(".txt"))
    return out_path


def _get_gemini_api_key(override_key: str = "") -> str:
    if override_key and override_key.strip():
        return override_key.strip()
    env_k = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_k:
        return env_k
    cfg = _load_json(CONFIG_FILE, {})
    return str(cfg.get("gemini_api_key", "") or "").strip()


def _call_gemini_json(prompt: str, api_key: str) -> dict:
    """Calls Google AI Studio Gemini REST API (free-tier compatible) and parses JSON."""
    if not api_key:
        raise RuntimeError("No Gemini API key configured. Click '✨ Gemini AI' in the top bar to paste your free Google AI Studio key.")
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")

    last_err = None
    endpoints = []
    for model_name in ("gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash", "gemini-2.5-flash"):
        endpoints.append((model_name, f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={urllib.parse.quote(api_key)}"))
    if api_key.startswith("AQ."):
        endpoints.append(("gemini-2.5-flash", f"https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:generateContent?key={urllib.parse.quote(api_key)}"))

    for model_name, url in endpoints:
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            text = raw["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```json\s*|\s*```$", "", text.strip())
            return json.loads(text)
        except urllib.error.HTTPError as he:
            err_body = he.read().decode("utf-8", errors="replace")[:260]
            last_err = f"{model_name} HTTP {he.code}: {err_body}"
        except Exception as ex:
            last_err = f"{model_name}: {ex}"
    raise RuntimeError(f"Gemini request failed: {last_err}")


def render_studio_video(payload: dict) -> Path:
    """
    Programmatic Video Studio renderer (inspired by opus-pro/opusclip-video-tools).
    Generates multi-scene motion-graphic launch/promo/hook videos (9:16 or 16:9)
    with optional dimmed background clip, animated accent bars, typography, and fades.
    """
    out_dir = CLIPS_DIR / "video_studio"
    out_dir.mkdir(parents=True, exist_ok=True)

    title_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", str(payload.get("title") or "studio_video").strip())[:36] or "studio_video"
    aspect = str(payload.get("aspect") or "9:16")
    w, h = (1080, 1920) if aspect == "9:16" else (1920, 1080)
    template = str(payload.get("template") or "launch_dark")
    accent = str(payload.get("accent_color") or "#7c3aed").lstrip("#")
    if not re.match(r"^[0-9a-fA-F]{6}$", accent):
        accent = "7c3aed"

    bg_colors = {
        "launch_dark": "09090b",
        "neon_hype": "10081f",
        "kinetic_bold": "0b0f17",
        "clean_apple": "121216",
    }
    bg_hex = bg_colors.get(template, "09090b")

    scenes = payload.get("scenes") or []
    if not isinstance(scenes, list) or not scenes:
        raise RuntimeError("Add at least 1 scene before rendering.")

    bg_clip_rel = str(payload.get("bg_clip_rel") or "").strip()
    bg_clip_path = None
    if bg_clip_rel:
        cand = (CLIPS_DIR / bg_clip_rel).resolve()
        try:
            cand.relative_to(CLIPS_DIR.resolve())
            if cand.exists():
                bg_clip_path = cand
        except ValueError:
            pass

    def _esc(txt: str, limit: int = 44) -> str:
        return (txt or "").replace("\\", "").replace("'", "").replace(":", " ").replace("%", "").replace("\n", " ").strip()[:limit]

    tmp_parts = []
    out_path = out_dir / f"{title_slug}_{int(time.time()) % 10000}.mp4"

    try:
        offset = 0.0
        for idx, sc in enumerate(scenes[:8]):
            dur = min(12.0, max(1.5, float(sc.get("duration", 3.0) or 3.0)))
            badge = _esc(str(sc.get("badge") or ""), 30)
            headline = _esc(str(sc.get("headline") or f"Scene {idx + 1}"), 36)
            subtext = _esc(str(sc.get("subtext") or ""), 56)

            part_path = out_dir / f".tmp_scene_{idx}_{uuid.uuid4().hex[:6]}.mp4"
            hl_size = 74 if aspect == "9:16" else 86
            sub_size = 36 if aspect == "9:16" else 40
            badge_size = 28

            vf = []
            if bg_clip_path:
                vf.append(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=10,eq=brightness=-0.22:contrast=1.1")
            else:
                # Subtle dark card panel + accent top bar
                vf.append(f"drawbox=x=0:y=0:w=iw:h=12:color=0x{accent}:t=fill")
                vf.append(f"drawbox=x={int(w*0.07)}:y={int(h*0.26)}:w={int(w*0.86)}:h={int(h*0.48)}:color=white@0.04:t=fill")

            # Animated accent underline growing across the scene
            bar_w = int(w * 0.52)
            bar_x = (w - bar_w) // 2
            bar_y = int(h * 0.53)
            vf.append(f"drawbox=x={bar_x}:y={bar_y}:w='min({bar_w},{bar_w}*t/0.65)':h=8:color=0x{accent}:t=fill")

            if badge:
                vf.append(f"drawbox=x=(w-360)/2:y={int(h*0.34)}:w=360:h=54:color=0x{accent}@0.25:t=fill")
                vf.append(f"drawtext=text='{badge}':fontcolor=0xe4e4e7:fontsize={badge_size}:x=(w-text_w)/2:y={int(h*0.34)+13}")
            if headline:
                vf.append(f"drawtext=text='{headline}':fontcolor=white:fontsize={hl_size}:x=(w-text_w)/2:y={int(h*0.44)}")
            if subtext:
                vf.append(f"drawtext=text='{subtext}':fontcolor=0xa1a1aa:fontsize={sub_size}:x=(w-text_w)/2:y={int(h*0.58)}")

            fade_out_st = max(0.2, dur - 0.35)
            vf.append(f"fade=t=in:st=0:d=0.3,fade=t=out:st={fade_out_st:.2f}:d=0.35")

            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
            if bg_clip_path:
                cmd.extend(["-stream_loop", "-1", "-ss", f"{offset:.2f}", "-t", f"{dur:.2f}", "-i", str(bg_clip_path)])
            else:
                cmd.extend(["-f", "lavfi", "-i", f"color=c=0x{bg_hex}:s={w}x{h}:d={dur:.2f}:r=30"])
            # Silent stereo audio track so concat always has clean audio
            cmd.extend(["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=48000:cl=stereo"])
            cmd.extend([
                "-vf", ",".join(vf),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-shortest",
                str(part_path),
            ])
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if res.returncode != 0 or not part_path.exists():
                raise RuntimeError(f"Scene {idx + 1} render failed: {res.stderr[-250:]}")
            tmp_parts.append(part_path)
            offset += dur

        concat_list = out_dir / f".concat_{uuid.uuid4().hex[:6]}.txt"
        concat_list.write_text("\n".join(f"file '{p.name}'" for p in tmp_parts), encoding="utf-8")
        res_cat = subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy", "-movflags", "+faststart", str(out_path),
            ],
            cwd=str(out_dir),
            capture_output=True,
            text=True,
            timeout=60,
        )
        try:
            concat_list.unlink()
        except Exception:
            pass
        if res_cat.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"Concat failed: {res_cat.stderr[-250:]}")
    finally:
        for p in tmp_parts:
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

    return out_path


def _run_job_thread(job_id: str, cmd: list[str]):
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        with JOBS_LOCK:
            JOBS[job_id]["proc"] = proc
            JOBS[job_id]["pid"] = proc.pid

        if proc.stdout is not None:
            for line in proc.stdout:
                clean_line = line.rstrip("\r\n")
                with JOBS_LOCK:
                    JOBS[job_id]["logs"].append(clean_line)
                    if len(JOBS[job_id]["logs"]) > 2000:
                        JOBS[job_id]["logs"] = JOBS[job_id]["logs"][-1500:]
        rc = proc.wait()
        with JOBS_LOCK:
            if JOBS[job_id]["status"] != "stopped":
                JOBS[job_id]["status"] = "done" if rc == 0 else "error"
            JOBS[job_id]["returncode"] = rc
            JOBS[job_id]["ended_at"] = time.time()
    except Exception as ex:
        with JOBS_LOCK:
            JOBS[job_id]["logs"].append(f"[Web Studio Error] {ex}")
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["ended_at"] = time.time()


def start_clip_job(payload: dict) -> dict:
    target = str(payload.get("target", "")).strip()
    if not target:
        raise ValueError("Please enter a YouTube link, Twitch link/channel, or local video path.")
    cmd = _build_cli_command(payload)
    job_id = uuid.uuid4().hex[:10]
    job = {
        "id": job_id,
        "target": target,
        "target_id": _parse_target_id(target),
        "mode": payload.get("mode", "standard"),
        "workflow": payload.get("workflow", "highlights"),
        "layout": payload.get("layout", "split"),
        "status": "running",
        "started_at": time.time(),
        "ended_at": None,
        "returncode": None,
        "pid": None,
        "cmd_preview": " ".join(cmd[2:]),
        "logs": [f"[Web Studio] Starting job {job_id} for: {target}"],
        "proc": None,
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
    t = threading.Thread(target=_run_job_thread, args=(job_id, cmd), daemon=True)
    t.start()
    return {k: v for k, v in job.items() if k != "proc"}


def stop_clip_job(job_id: str) -> bool:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return False
        proc = job.get("proc")
        job["status"] = "stopped"
        job["logs"].append("[Web Studio] Stop requested by user...")
    if proc and proc.poll() is None:
        try:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
        except Exception:
            pass
    return True


class LiveClipWebHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return  # Keep terminal clean

    def _send_json(self, data, status: int = 200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8", errors="replace"))

    def _serve_file_with_range(self, file_path: Path):
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404, "File not found")
            return
        file_size = file_path.stat().st_size
        ctype, _ = mimetypes.guess_type(str(file_path))
        ctype = ctype or "application/octet-stream"
        range_hdr = self.headers.get("Range")

        if range_hdr and range_hdr.startswith("bytes="):
            try:
                r_spec = range_hdr.replace("bytes=", "").split(",")[0]
                s_str, e_str = r_spec.split("-", 1)
                start = int(s_str) if s_str else 0
                end = int(e_str) if e_str else (file_size - 1)
                start = max(0, min(start, file_size - 1))
                end = max(start, min(end, file_size - 1))
                chunk_len = (end - start) + 1
            except Exception:
                start, end, chunk_len = 0, file_size - 1, file_size

            try:
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(chunk_len))
                self.end_headers()
                with open(file_path, "rb") as f:
                    f.seek(start)
                    rem = chunk_len
                    while rem > 0:
                        buf = f.read(min(65536, rem))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        rem -= len(buf)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(file_size))
            self.end_headers()
            with open(file_path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            idx = WEB_UI_DIR / "index.html"
            if not idx.exists():
                self.send_error(404, "web_ui/index.html missing")
                return
            data = idx.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/config":
            cfg = _load_json(CONFIG_FILE, {})
            safe_cfg = {k: v for k, v in cfg.items() if k != "gemini_api_key"}
            hist = _load_json(HISTORY_FILE, {})
            self._send_json({
                "config": safe_cfg,
                "options": STUDIO_OPTIONS,
                "history_count": sum(len(v) for v in hist.values() if isinstance(v, list)),
                "has_cookies": (BASE_DIR / "cookies.txt").exists(),
                "has_facecam_preview": (BASE_DIR / "facecam_preview.jpg").exists(),
                "has_gemini_key": bool(_get_gemini_api_key()),
            })
            return

        if path == "/api/jobs":
            with JOBS_LOCK:
                job_list = []
                for j in sorted(JOBS.values(), key=lambda x: x["started_at"], reverse=True):
                    job_list.append({
                        "id": j["id"],
                        "target": j["target"],
                        "target_id": j["target_id"],
                        "mode": j["mode"],
                        "workflow": j["workflow"],
                        "layout": j["layout"],
                        "status": j["status"],
                        "started_at": j["started_at"],
                        "ended_at": j["ended_at"],
                        "returncode": j["returncode"],
                        "log_count": len(j["logs"]),
                    })
            self._send_json({"jobs": job_list})
            return

        m_logs = re.match(r"^/api/jobs/([a-f0-9]+)/logs$", path)
        if m_logs:
            jid = m_logs.group(1)
            since = int((qs.get("since") or ["0"])[0] or 0)
            with JOBS_LOCK:
                job = JOBS.get(jid)
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                lines = job["logs"][since:]
                self._send_json({
                    "id": jid,
                    "status": job["status"],
                    "returncode": job["returncode"],
                    "next_index": len(job["logs"]),
                    "lines": lines,
                })
            return

        if path == "/api/clips":
            clips = scan_all_clips()
            folders = sorted({c["folder"] for c in clips})
            self._send_json({"clips": clips, "folders": folders})
            return

        if path == "/api/templates":
            tpls = _load_json(TEMPLATES_FILE, None)
            if not isinstance(tpls, list) or not tpls:
                tpls = list(DEFAULT_BRAND_TEMPLATES)
            else:
                existing_ids = {t.get("id") for t in tpls if isinstance(t, dict)}
                for dt in DEFAULT_BRAND_TEMPLATES:
                    if dt["id"] not in existing_ids:
                        tpls.append(dt)
            self._send_json({"templates": tpls})
            return

        if path == "/api/calendar":
            events = _load_json(CALENDAR_FILE, [])
            if not isinstance(events, list):
                events = []
            self._send_json({"events": events})
            return

        if path == "/api/assets":
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
            videos = []
            for p in sorted(VIDEOS_DIR.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.is_file() and p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
                    st = p.stat()
                    videos.append({
                        "name": p.name,
                        "path": str(p),
                        "size_mb": round(st.st_size / (1024 * 1024), 2),
                        "mtime": st.st_mtime,
                    })
            watermarks = []
            for p in sorted(UPLOADS_DIR.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and not p.name.startswith("snap_"):
                    st = p.stat()
                    watermarks.append({
                        "name": p.name,
                        "path": str(p),
                        "url": f"/api/frame/{urllib.parse.quote(p.name)}",
                        "size_kb": round(st.st_size / 1024, 1),
                        "mtime": st.st_mtime,
                    })
            self._send_json({"videos": videos, "watermarks": watermarks})
            return

        if path == "/api/analytics":
            clips = scan_all_clips()
            total = len(clips)
            folders_map: dict[str, dict] = {}
            buckets = {"90+": 0, "80-89": 0, "70-79": 0, "<70": 0}
            total_mb = 0.0
            score_sum = 0.0
            fav_count = 0
            for c in clips:
                total_mb += float(c.get("size_mb", 0) or 0)
                if c.get("favorite"):
                    fav_count += 1
                raw_s = float(c.get("score", 0) or 0)
                # Normalize raw score to 0-99 OpusClip Virality scale
                vscore = min(99, max(62, int(round(62 + min(raw_s, 100) * 0.37)))) if raw_s <= 100 else min(99, int(round(88 + min(raw_s - 100, 100) * 0.11)))
                score_sum += vscore
                if vscore >= 90:
                    buckets["90+"] += 1
                elif vscore >= 80:
                    buckets["80-89"] += 1
                elif vscore >= 70:
                    buckets["70-79"] += 1
                else:
                    buckets["<70"] += 1
                f = c["folder"]
                if f not in folders_map:
                    folders_map[f] = {"folder": f, "count": 0, "max_score": 0, "total_mb": 0.0}
                folders_map[f]["count"] += 1
                folders_map[f]["max_score"] = max(folders_map[f]["max_score"], vscore)
                folders_map[f]["total_mb"] = round(folders_map[f]["total_mb"] + float(c.get("size_mb", 0) or 0), 2)
            top_clips = sorted(clips, key=lambda x: float(x.get("score", 0) or 0), reverse=True)[:8]
            self._send_json({
                "total_clips": total,
                "total_projects": len(folders_map),
                "avg_virality": round(score_sum / total, 1) if total else 0,
                "favorites": fav_count,
                "total_mb": round(total_mb, 1),
                "buckets": buckets,
                "projects": sorted(folders_map.values(), key=lambda x: x["count"], reverse=True),
                "top_clips": top_clips,
            })
            return

        if path == "/api/clips/info":
            rel = (qs.get("rel") or [""])[0]
            target_file = (CLIPS_DIR / rel).resolve()
            try:
                target_file.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not target_file.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            duration = 30.0
            width, height = 1080, 1920
            try:
                pr = subprocess.run(
                    [
                        "ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height:format=duration",
                        "-of", "json", str(target_file),
                    ],
                    capture_output=True, text=True, timeout=10,
                )
                if pr.returncode == 0 and pr.stdout.strip():
                    info = json.loads(pr.stdout)
                    dur_v = (info.get("format") or {}).get("duration")
                    if dur_v:
                        duration = round(float(dur_v), 2)
                    streams = info.get("streams") or []
                    if streams:
                        width = int(streams[0].get("width") or width)
                        height = int(streams[0].get("height") or height)
            except Exception:
                pass
            meta_txt = ""
            txt_p = target_file.with_suffix(".txt")
            if txt_p.exists():
                try:
                    meta_txt = txt_p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    pass
            srt_txt = ""
            srt_p = target_file.with_suffix(".srt")
            if srt_p.exists():
                try:
                    srt_txt = srt_p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    pass
            self._send_json({
                "ok": True,
                "rel_path": rel,
                "duration": duration,
                "width": width,
                "height": height,
                "meta_text": meta_txt,
                "srt_text": srt_txt,
            })
            return

        if path == "/api/ytdlp/version":
            ver = "unknown"
            try:
                import yt_dlp
                ver = getattr(yt_dlp.version, "__version__", "unknown")
            except Exception:
                try:
                    rv = subprocess.run(["yt-dlp", "--version"], capture_output=True, text=True, timeout=5)
                    if rv.returncode == 0 and rv.stdout.strip():
                        ver = rv.stdout.strip()
                except Exception:
                    ver = "not_installed"
            self._send_json({"ok": True, "version": ver, "cli_found": bool(shutil.which("yt-dlp"))})
            return

        if path == "/api/facecam-preview":
            fp = BASE_DIR / "facecam_preview.jpg"
            if not fp.exists():
                self.send_error(404, "No facecam preview yet")
                return
            self._serve_file_with_range(fp)
            return

        if path.startswith("/api/frame/"):
            fname = Path(urllib.parse.unquote(path[len("/api/frame/"):])).name
            fp = (UPLOADS_DIR / fname).resolve()
            logos_dir = (BASE_DIR / "assets" / "logos").resolve()
            if not fp.exists():
                fp_logo = (logos_dir / fname).resolve()
                try:
                    fp_logo.relative_to(logos_dir)
                    if fp_logo.exists():
                        self._serve_file_with_range(fp_logo)
                        return
                except ValueError:
                    pass
            try:
                fp.relative_to(UPLOADS_DIR.resolve())
            except ValueError:
                self.send_error(403, "Forbidden")
                return
            self._serve_file_with_range(fp)
            return

        if path.startswith("/media/"):
            rel = urllib.parse.unquote(path[len("/media/"):])
            target_file = (CLIPS_DIR / rel).resolve()
            try:
                target_file.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self.send_error(403, "Forbidden")
                return
            self._serve_file_with_range(target_file)
            return

        self.send_error(404, "Not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # Binary streaming upload for local videos (drag-and-drop on Home or Asset Library)
        if path in ("/api/upload-video", "/api/clips/import"):
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    self._send_json({"error": "Empty upload body"}, status=400)
                    return
                raw_name = urllib.parse.unquote(self.headers.get("X-Filename", "uploaded_video.mp4"))
                fname = Path(raw_name).name
                ext = Path(fname).suffix.lower()
                if ext not in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
                    self._send_json({"error": "Supported video formats: .mp4, .mov, .mkv, .webm, .m4v"}, status=400)
                    return
                target_dir = (CLIPS_DIR / "imported") if path == "/api/clips/import" else VIDEOS_DIR
                target_dir.mkdir(parents=True, exist_ok=True)
                safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", fname)
                dest = target_dir / safe_name
                rem = length
                with open(dest, "wb") as out_f:
                    while rem > 0:
                        chunk = self.rfile.read(min(1024 * 1024, rem))
                        if not chunk:
                            break
                        out_f.write(chunk)
                        rem -= len(chunk)
                st = dest.stat()
                rel_path = str(dest.relative_to(CLIPS_DIR)) if path == "/api/clips/import" else ""
                self._send_json({
                    "ok": True,
                    "path": str(dest),
                    "filename": safe_name,
                    "rel_path": rel_path,
                    "media_url": f"/media/{urllib.parse.quote(rel_path)}" if rel_path else "",
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                })
            except Exception as ex:
                self._send_json({"error": f"Upload failed: {ex}"}, status=500)
            return

        try:
            body = self._read_json_body()
        except Exception as ex:
            self._send_json({"error": f"Invalid JSON: {ex}"}, status=400)
            return

        if path == "/api/templates":
            tpls = _load_json(TEMPLATES_FILE, None)
            if not isinstance(tpls, list) or not tpls:
                tpls = list(DEFAULT_BRAND_TEMPLATES)
            tpl = body.get("template") or body
            tid = str(tpl.get("id") or f"tpl_{uuid.uuid4().hex[:8]}")
            new_tpl = {
                "id": tid,
                "name": str(tpl.get("name") or "Custom Template").strip()[:40],
                "caption_style": str(tpl.get("caption_style") or "hormozi"),
                "edit_preset": str(tpl.get("edit_preset") or "hype"),
                "layout": str(tpl.get("layout") or "split"),
                "split_style": str(tpl.get("split_style") or "balanced"),
                "divider": str(tpl.get("divider") or "neon"),
                "position": str(tpl.get("position") or "middle"),
                "highlight_color": str(tpl.get("highlight_color") or "#22c55e"),
                "text_color": str(tpl.get("text_color") or "#ffffff"),
                "alt_word_color": str(tpl.get("alt_word_color") or "#38dfff"),
                "word_color_mode": str(tpl.get("word_color_mode") or "active_highlight"),
                "caption_animation": str(tpl.get("caption_animation") or "default"),
                "custom_font": str(tpl.get("custom_font") or ""),
                "caption_bg_opacity": int(float(tpl.get("caption_bg_opacity") or 75)),
                "caption_size": int(float(tpl.get("caption_size") or 100)),
                "uppercase": bool(tpl.get("uppercase", True)),
                "emojis": bool(tpl.get("emojis", True)),
                "watermark_path": str(tpl.get("watermark_path") or ""),
                "watermark_logo": str(tpl.get("watermark_logo") or "none"),
                "watermark_size": int(float(tpl.get("watermark_size") or 180)),
                "watermark_position": str(tpl.get("watermark_position") or "top-right"),
                "watermark_opacity": int(float(tpl.get("watermark_opacity") or 88)),
                "watermark_blend": str(tpl.get("watermark_blend") or "normal"),
                "is_default": bool(tpl.get("is_default", False)),
            }
            if new_tpl["is_default"]:
                for t in tpls:
                    t["is_default"] = False
            replaced = False
            for i, t in enumerate(tpls):
                if t.get("id") == tid:
                    tpls[i] = new_tpl
                    replaced = True
                    break
            if not replaced:
                tpls.append(new_tpl)
            TEMPLATES_FILE.write_text(json.dumps(tpls, indent=2), encoding="utf-8")
            self._send_json({"ok": True, "template": new_tpl, "templates": tpls})
            return

        if path == "/api/templates/delete":
            tid = str(body.get("id", "")).strip()
            tpls = _load_json(TEMPLATES_FILE, list(DEFAULT_BRAND_TEMPLATES))
            tpls = [t for t in tpls if t.get("id") != tid]
            if not tpls:
                tpls = list(DEFAULT_BRAND_TEMPLATES)
            TEMPLATES_FILE.write_text(json.dumps(tpls, indent=2), encoding="utf-8")
            self._send_json({"ok": True, "templates": tpls})
            return

        if path == "/api/calendar":
            events = _load_json(CALENDAR_FILE, [])
            if not isinstance(events, list):
                events = []
            ev = {
                "id": str(body.get("id") or f"cal_{uuid.uuid4().hex[:8]}"),
                "date": str(body.get("date") or time.strftime("%Y-%m-%d")),
                "time": str(body.get("time") or "18:00"),
                "platforms": body.get("platforms") if isinstance(body.get("platforms"), list) else ["tiktok", "shorts"],
                "clip_rel": str(body.get("clip_rel") or ""),
                "clip_name": str(body.get("clip_name") or ""),
                "title": str(body.get("title") or "Scheduled Viral Short"),
                "caption": str(body.get("caption") or ""),
                "status": str(body.get("status") or "scheduled"),
            }
            replaced = False
            for i, existing in enumerate(events):
                if existing.get("id") == ev["id"]:
                    events[i] = ev
                    replaced = True
                    break
            if not replaced:
                events.append(ev)
            events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
            CALENDAR_FILE.write_text(json.dumps(events, indent=2), encoding="utf-8")
            self._send_json({"ok": True, "event": ev, "events": events})
            return

        if path == "/api/calendar/delete":
            eid = str(body.get("id", "")).strip()
            events = _load_json(CALENDAR_FILE, [])
            events = [e for e in events if e.get("id") != eid]
            CALENDAR_FILE.write_text(json.dumps(events, indent=2), encoding="utf-8")
            self._send_json({"ok": True, "events": events})
            return

        if path == "/api/clips/import-asset":
            src_str = str(body.get("path", "") or "").strip()
            src_p = Path(src_str).resolve()
            if not src_p.exists() or not src_p.is_file():
                self._send_json({"error": "Video file not found"}, status=404)
                return
            imp_dir = CLIPS_DIR / "imported"
            imp_dir.mkdir(parents=True, exist_ok=True)
            dest = imp_dir / src_p.name
            if src_p != dest:
                shutil.copy2(src_p, dest)
            rel_p = str(dest.relative_to(CLIPS_DIR))
            self._send_json({
                "ok": True,
                "rel_path": rel_p,
                "media_url": f"/media/{urllib.parse.quote(rel_p)}",
                "name": dest.name,
            })
            return

        if path == "/api/clips/edit":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            trim_start = max(0.0, float(body.get("trim_start", 0) or 0))
            trim_end = max(0.0, float(body.get("trim_end", 0) or 0))
            speed = min(2.0, max(0.5, float(body.get("speed", 1.0) or 1.0)))
            volume = min(2.0, max(0.0, float(body.get("volume", 1.0) if body.get("volume") is not None else 1.0)))
            color_preset = str(body.get("color_preset", "none") or "none").strip()
            reframe = str(body.get("reframe", "keep") or "keep").strip()
            burn_captions = str(body.get("burn_captions", "none") or "none").strip()
            hook_text = str(body.get("hook_text", "") or "").strip()
            progress_bar = bool(body.get("progress_bar", False))
            progress_color = str(body.get("progress_color", "#22c55e") or "#22c55e").lstrip("#")
            if not re.match(r"^[0-9a-fA-F]{6}$", progress_color):
                progress_color = "22c55e"
            save_as_new = bool(body.get("save_as_new", True))

            if save_as_new:
                out_name = f"{src.stem}_edited_{int(time.time()) % 10000}{src.suffix}"
                out_path = src.parent / out_name
            else:
                out_path = src.parent / f".tmp_{src.stem}_{int(time.time())}{src.suffix}"

            vf_parts = []
            if reframe == "crop_916":
                vf_parts.append("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
            elif reframe == "blur_916":
                vf_parts.append(
                    "split[bg][fg];"
                    "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=24,eq=brightness=-0.12[bgb];"
                    "[fg]scale=1080:-2[fgs];"
                    "[bgb][fgs]overlay=(W-w)/2:(H-h)/2"
                )
            elif reframe == "landscape_169":
                vf_parts.append("scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1")
            elif reframe == "landscape_blur":
                vf_parts.append(
                    "split[bg][fg];"
                    "[bg]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=24,eq=brightness=-0.12[bgb];"
                    "[fg]scale=-2:1080:flags=lanczos[fgs];"
                    "[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1"
                )
            elif reframe == "split_916":
                def _parse_split_box_expr(box_raw: str, default_tuple: tuple[float, float, float, float]) -> tuple[str, str, str, str]:
                    s_raw = str(box_raw or "").strip()
                    ref_w, ref_h = 1080.0, 1920.0
                    if "@" in s_raw:
                        s_raw, ref_dim = s_raw.split("@", 1)
                        m_dim = re.match(r"(\d+)\s*[xX]\s*(\d+)", ref_dim.strip())
                        if m_dim:
                            ref_w = max(1.0, float(m_dim.group(1)))
                            ref_h = max(1.0, float(m_dim.group(2)))
                    parts_b = [p.strip() for p in s_raw.split(",") if p.strip()]
                    if len(parts_b) == 4:
                        try:
                            bx, by, bw, bh = [float(v) for v in parts_b]
                            rx = max(0.0, min(0.95, bx / ref_w))
                            ry = max(0.0, min(0.95, by / ref_h))
                            rw = max(0.05, min(1.0 - rx, bw / ref_w))
                            rh = max(0.05, min(1.0 - ry, bh / ref_h))
                            return (
                                f"'max(2,trunc(iw*{rw:.4f}/2)*2)'",
                                f"'max(2,trunc(ih*{rh:.4f}/2)*2)'",
                                f"'max(0,trunc(iw*{rx:.4f}))'",
                                f"'max(0,trunc(ih*{ry:.4f}))'",
                            )
                        except Exception:
                            pass
                    rx, ry, rw, rh = default_tuple
                    return (
                        f"'max(2,trunc(iw*{rw:.4f}/2)*2)'",
                        f"'max(2,trunc(ih*{rh:.4f}/2)*2)'",
                        f"'max(0,trunc(iw*{rx:.4f}))'",
                        f"'max(0,trunc(ih*{ry:.4f}))'",
                    )

                split_pct = max(20.0, min(80.0, float(body.get("split_ratio", 40) or 40)))
                top_h = max(240, min(1680, int(round((split_pct / 100.0) * 1920.0)) // 2 * 2))
                bot_h = 1920 - top_h
                tw_e, th_e, tx_e, ty_e = _parse_split_box_expr(body.get("split_top_box", ""), (0.06, 0.06, 0.88, 0.36))
                bw_e, bh_e, bx_e, by_e = _parse_split_box_expr(body.get("split_bottom_box", ""), (0.0, 0.42, 1.0, 0.54))
                vf_parts.append(
                    f"split=2[sptop][spbot];"
                    f"[sptop]crop={tw_e}:{th_e}:{tx_e}:{ty_e},scale=1080:{top_h}:force_original_aspect_ratio=increase,crop=1080:{top_h},setsar=1[sptop_s];"
                    f"[spbot]crop={bw_e}:{bh_e}:{bx_e}:{by_e},scale=1080:{bot_h}:force_original_aspect_ratio=increase,crop=1080:{bot_h},setsar=1[spbot_s];"
                    f"[sptop_s][spbot_s]vstack=inputs=2"
                )
            if abs(speed - 1.0) > 0.01:
                vf_parts.append(f"setpts={1.0 / speed:.4f}*PTS")
            cg_vf_map = {
                "dlss_ultra": "hqdn3d=1.2:1.2:3:3,cas=0.65,unsharp=5:5:0.50:3:3:0.0,eq=contrast=1.06:saturation=1.10",
                "hdr_oled": "eq=contrast=1.16:saturation=1.24:gamma=0.95:brightness=-0.01,cas=0.45,curves=m='0/0 0.22/0.17 0.5/0.52 0.82/0.88 1/1'",
                "esports_clarity": "hqdn3d=1.0:1.0:2.5:2.5,cas=0.75,eq=contrast=1.14:saturation=1.22:brightness=0.02",
                "teal_orange": "eq=contrast=1.12:saturation=1.16:gamma=0.97,colorbalance=rs=0.06:gs=-0.02:bs=-0.08:rm=0.04:bm=-0.04:rh=0.05:bh=-0.03,cas=0.30",
                "gta6_vice": "eq=contrast=1.14:saturation=1.34:gamma=0.98,colorbalance=rs=0.08:gs=0.01:bs=0.05:rh=0.09:gh=-0.02:bh=0.06,cas=0.40",
                "golden_hour": "eq=contrast=1.08:saturation=1.18:brightness=0.02,colorbalance=rs=0.09:gs=0.03:bs=-0.07:rh=0.08:gh=0.02:bh=-0.05",
                "cyber_cold": "eq=contrast=1.15:saturation=0.88:gamma=0.93,colorbalance=rs=-0.05:gs=0.01:bs=0.08:rh=-0.03:bh=0.06,cas=0.35",
                "vibrant": "eq=contrast=1.12:saturation=1.28:brightness=0.02",
                "cinematic": "eq=contrast=1.10:saturation=0.92:gamma=0.96,colorbalance=rs=0.04:bs=-0.04",
                "noir": "hue=s=0,eq=contrast=1.25",
                "neon": "eq=contrast=1.15:saturation=1.42,colorbalance=rs=0.05:bs=0.07",
            }
            if color_preset in cg_vf_map:
                vf_parts.append(cg_vf_map[color_preset])

            motion_fx = str(body.get("motion_fx", "none") or "none").strip().lower()
            trim_dur = (trim_end - trim_start) if (trim_end > trim_start + 0.4) else 0.0
            eff_dur = max(2.0, (trim_dur / speed) if trim_dur > 0.4 else 30.0)
            if motion_fx == "slow_push":
                vf_parts.append(
                    f"scale=w='trunc(iw*(1.0+0.06*min(t/{eff_dur:.2f},1))/2)*2':"
                    f"h='trunc(ih*(1.0+0.06*min(t/{eff_dur:.2f},1))/2)*2':eval=frame,"
                    f"crop='trunc(iw/(1.0+0.06*min(t/{eff_dur:.2f},1))/2)*2':"
                    f"'trunc(ih/(1.0+0.06*min(t/{eff_dur:.2f},1))/2)*2'"
                )
            elif motion_fx == "hook_punch":
                vf_parts.append(
                    "scale=w='trunc(iw*if(lt(t,2.0),1.16,1.0)/2)*2':"
                    "h='trunc(ih*if(lt(t,2.0),1.16,1.0)/2)*2':eval=frame,"
                    "crop='trunc(iw/if(lt(t,2.0),1.16,1.0)/2)*2':"
                    "'trunc(ih/if(lt(t,2.0),1.16,1.0)/2)*2'"
                )
            elif motion_fx == "vignette_cinema":
                vf_parts.append("vignette=PI/4.5")
            custom_caption_text = str(body.get("custom_caption_text", "") or "").strip()
            caption_position = str(body.get("caption_position", "bottom") or "bottom").strip().lower()
            caption_hi_hex = str(body.get("caption_hi_color", "#22c55e") or "#22c55e").lstrip("#")
            if not re.match(r"^[0-9a-fA-F]{6}$", caption_hi_hex):
                caption_hi_hex = "22c55e"
            ass_hi_color = f"&H00{caption_hi_hex[4:6]}{caption_hi_hex[2:4]}{caption_hi_hex[0:2]}&".upper()
            cap_emojis = bool(body.get("caption_emojis", True))

            if custom_caption_text and (not burn_captions or burn_captions == "none"):
                burn_captions = "hormozi"

            tmp_ass_path = None
            if burn_captions and burn_captions != "none":
                try:
                    from types import SimpleNamespace
                    import liveclip
                    out_clip_dur = (trim_dur / speed) if trim_dur > 0.4 else 30.0
                    ns_words = []
                    static_custom_banner = None

                    if custom_caption_text:
                        # Check if user wrote timed lines like "0.5-3.2: Custom line here"
                        timed_lines = []
                        for ln in custom_caption_text.splitlines():
                            m_tl = re.match(r"^\s*\[?\s*(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*\]?\s*:?\s*(.+)$", ln.strip(), flags=re.IGNORECASE)
                            if m_tl:
                                s_t, e_t, txt_t = float(m_tl.group(1)), float(m_tl.group(2)), m_tl.group(3).strip()
                                if e_t > s_t and txt_t:
                                    timed_lines.append((s_t, e_t, txt_t))
                        user_toks = [t for t in re.split(r"\s+", custom_caption_text) if t]
                        if timed_lines:
                            for s_t, e_t, txt_t in timed_lines:
                                toks = [t for t in txt_t.split() if t]
                                if not toks:
                                    continue
                                step_w = (e_t - s_t) / len(toks)
                                for idx_tok, tok_str in enumerate(toks):
                                    ws = round(s_t + idx_tok * step_w, 3)
                                    we = round(ws + max(0.08, step_w * 0.95), 3)
                                    ns_words.append(SimpleNamespace(word=tok_str, start=ws, end=we))
                        elif burn_captions in ("red_ribbon", "red_glow_bar", "smoke_ribbon", "cursive_gold") and len(user_toks) <= 16:
                            # Static full-phrase viral banner (e.g. "SAMAY RAINA\nNEVER HESITATES!! 🤣💀", "ROASTER GOT ROASTED", or "THE WAY YUNG PREDICTED THE\nwhole situation")
                            static_custom_banner = custom_caption_text
                        else:
                            # Plain custom text or edited transcript words
                            tr_data = transcribe_clip_words(src)
                            raw_words = tr_data.get("words") or []
                            t_end_eff = trim_end if trim_dur > 0.4 else float(tr_data.get("duration") or 30.0)
                            out_clip_dur = (trim_dur / speed) if trim_dur > 0.4 else float(tr_data.get("duration") or 30.0)
                            spoken_win = []
                            for w in raw_words:
                                ws, we = float(w["start"]), float(w["end"])
                                if we <= trim_start or ws >= t_end_eff:
                                    continue
                                adj_s = max(0.0, (ws - trim_start) / speed)
                                adj_e = max(adj_s + 0.05, (min(we, t_end_eff) - trim_start) / speed)
                                spoken_win.append((adj_s, adj_e))

                            if len(user_toks) == len(spoken_win) and spoken_win:
                                for tok_str, (adj_s, adj_e) in zip(user_toks, spoken_win):
                                    ns_words.append(SimpleNamespace(word=tok_str, start=adj_s, end=adj_e))
                            elif user_toks:
                                span_s = spoken_win[0][0] if spoken_win else 0.2
                                span_e = spoken_win[-1][1] if spoken_win else max(1.5, out_clip_dur - 0.2)
                                if span_e <= span_s + 0.3:
                                    span_s, span_e = 0.2, max(1.5, out_clip_dur - 0.2)
                                step_w = (span_e - span_s) / len(user_toks)
                                for idx_tok, tok_str in enumerate(user_toks):
                                    ws = round(span_s + idx_tok * step_w, 3)
                                    we = round(ws + max(0.08, step_w * 0.94), 3)
                                    ns_words.append(SimpleNamespace(word=tok_str, start=ws, end=we))
                    else:
                        tr_data = transcribe_clip_words(src)
                        raw_words = tr_data.get("words") or []
                        t_end_eff = trim_end if trim_dur > 0.4 else float(tr_data.get("duration") or 9999.0)
                        out_clip_dur = (trim_dur / speed) if trim_dur > 0.4 else float(tr_data.get("duration") or 30.0)
                        for w in raw_words:
                            ws, we = float(w["start"]), float(w["end"])
                            if we <= trim_start or ws >= t_end_eff:
                                continue
                            adj_s = max(0.0, (ws - trim_start) / speed)
                            adj_e = max(adj_s + 0.05, (min(we, t_end_eff) - trim_start) / speed)
                            ns_words.append(SimpleNamespace(word=w["word"], start=adj_s, end=adj_e))

                    if ns_words or static_custom_banner:
                        if reframe in ("landscape_169", "landscape_blur"):
                            ass_w, ass_h = 1920, 1080
                        elif reframe in ("crop_916", "blur_916", "split_916"):
                            ass_w, ass_h = 1080, 1920
                        else:
                            ass_w, ass_h = 1080, 1920
                            try:
                                pr_dim = subprocess.run(
                                    ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(src)],
                                    capture_output=True, text=True, timeout=6
                                )
                                if pr_dim.returncode == 0 and "x" in pr_dim.stdout:
                                    pw, ph = [int(v) for v in pr_dim.stdout.strip().splitlines()[0].split("x")[:2]]
                                    if pw > ph:
                                        ass_w, ass_h = 1920, 1080
                            except Exception:
                                pass
                        cp_str = caption_position.replace("%", "").strip()
                        if body.get("caption_y_pct") is not None:
                            y_pct = max(8.0, min(92.0, float(body.get("caption_y_pct"))))
                            margin_v = max(60, min(ass_h - 100, int(round((1.0 - (y_pct / 100.0)) * ass_h))))
                        elif cp_str.replace(".", "", 1).isdigit():
                            y_pct = max(8.0, min(92.0, float(cp_str)))
                            margin_v = max(60, min(ass_h - 100, int(round((1.0 - (y_pct / 100.0)) * ass_h))))
                        else:
                            if ass_w > ass_h:
                                margin_v = 900 if caption_position == "top" else (480 if caption_position == "middle" else 110)
                            else:
                                margin_v = 1520 if caption_position == "top" else (860 if caption_position == "middle" else 300)
                        tmp_ass_path = src.parent / f".tmp_cap_{int(time.time())}_{uuid.uuid4().hex[:6]}.ass"
                        ed_wcm = str(body.get("word_color_mode") or "active_highlight").strip()
                        ed_sp_mode = str(body.get("speaker_mode") or "off").strip().lower() or "off"
                        ed_sp1_col = str(body.get("speaker1_color") or "#00f5ff").strip() or "#00f5ff"
                        ed_sp2_col = str(body.get("speaker2_color") or "#facc15").strip() or "#facc15"
                        ed_sp1_name = str(body.get("speaker1_name") or "SPEAKER 1").strip() or "SPEAKER 1"
                        ed_sp2_name = str(body.get("speaker2_name") or "SPEAKER 2").strip() or "SPEAKER 2"
                        if ed_sp_mode not in ("off", "none") and ns_words:
                            liveclip.detect_word_speakers(
                                ns_words,
                                audio_path=str(src),
                                trim_start=trim_start,
                                speed=speed,
                            )
                        liveclip.create_highlighted_ass_subtitles(
                            ns_words,
                            str(tmp_ass_path),
                            video_width=ass_w,
                            video_height=ass_h,
                            margin_v=margin_v,
                            caption_style=burn_captions,
                            highlight_color=ass_hi_color,
                            auto_emojis=cap_emojis,
                            custom_caption=static_custom_banner,
                            clip_duration=out_clip_dur,
                            semantic_colors=(ed_wcm == "semantic_auto"),
                            custom_font=str(body.get("custom_font") or "").strip() or None,
                            caption_bg_opacity=float(body.get("caption_bg_opacity") or 75.0),
                            caption_size=float(body.get("caption_size") or 100.0),
                            caption_animation=str(body.get("caption_animation") or "default"),
                            word_color_mode=ed_wcm,
                            base_text_color=str(body.get("caption_base_color") or "#ffffff"),
                            alt_word_color=str(body.get("caption_alt_color") or "#38dfff"),
                            caption_bg_color=str(body.get("caption_bg_color") or "").strip() or None,
                            emoji_track=str(body.get("emoji_track") or "none").strip() or "none",
                            speaker_mode=ed_sp_mode,
                            speaker1_color=ed_sp1_col,
                            speaker2_color=ed_sp2_col,
                            speaker1_name=ed_sp1_name,
                            speaker2_name=ed_sp2_name,
                        )
                        esc_ass = str(tmp_ass_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
                        fdir = str((BASE_DIR / "assets" / "fonts").resolve()).replace("\\", "/").replace(":", "\\:")
                        # Burn captions in full 4:4:4 RGB (zero 4:2:0 chroma bleeding on red/white text) + micro-sharpen
                        vf_parts.append(f"format=rgb24,ass='{esc_ass}':fontsdir='{fdir}',unsharp=3:3:0.35:3:3:0.0")
                except Exception as cap_ex:
                    print(f"[Clip Editor] Caption burn warning: {cap_ex}")

            if hook_text:
                safe_hook = hook_text.replace("\\", "").replace("'", "").replace(":", " ").replace("%", "")[:70]
                vf_parts.append(
                    f"drawbox=x=60:y=110:w=iw-120:h=105:color=black@0.72:t=fill,"
                    f"drawtext=text='{safe_hook}':fontcolor=white:fontsize=44:x=(w-text_w)/2:y=142"
                )

            if progress_bar and trim_dur > 0.4:
                out_dur = trim_dur / speed
                vf_parts.append("drawbox=x=0:y=0:w=iw:h=10:color=black@0.45:t=fill")
                vf_parts.append(f"drawbox=x=0:y=0:w='iw*min(1,t/{out_dur:.3f})':h=10:color=0x{progress_color}:t=fill")

            af_parts = []
            if abs(speed - 1.0) > 0.01:
                af_parts.append(f"atempo={speed:.4f}")
            if volume == 0.0:
                af_parts.append("volume=0")
            elif abs(volume - 1.0) > 0.02:
                af_parts.append(f"volume={volume:.2f}")

            audio_master = str(body.get("audio_master", "none") or "none").strip().lower()
            if volume > 0.0:
                if audio_master == "loudnorm_shorts":
                    af_parts.append("loudnorm=I=-14:TP=-1.5:LRA=11")
                elif audio_master == "voice_clarity":
                    af_parts.append("highpass=f=85,equalizer=f=3200:t=q:w=1.2:g=3.5,acompressor=threshold=-18dB:ratio=3:attack=15:release=220")
                elif audio_master == "bass_boost":
                    af_parts.append("equalizer=f=75:t=q:w=1.0:g=5.0,acompressor=threshold=-16dB:ratio=2.5")

            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
            if trim_start > 0.05:
                cmd.extend(["-ss", f"{trim_start:.2f}"])
            cmd.extend(["-i", str(src)])

            wm_path_str = str(body.get("watermark_path") or "").strip()
            wm_size_val = int(float(body.get("watermark_size") or 180))
            wm_pos_val = str(body.get("watermark_position") or "top-right").strip()
            wm_op_val = float(body.get("watermark_opacity") or 88)
            wm_blend_val = str(body.get("watermark_blend") or "normal").strip()
            wm_items = []
            if wm_path_str:
                try:
                    import liveclip
                    wm_items, _ = liveclip._resolve_watermark_overlays(
                        wm_path_str,
                        "none",
                        default_size=wm_size_val,
                        default_pos=wm_pos_val,
                        default_opacity=wm_op_val,
                        default_blend=wm_blend_val,
                    )
                except Exception:
                    pass

            for w_it in wm_items:
                cmd.extend(["-i", w_it["path"]])

            emoji_png_items = []
            em_sidecar_path = Path(str(tmp_ass_path) + ".emojis.json") if tmp_ass_path else None
            if em_sidecar_path and em_sidecar_path.exists():
                try:
                    import liveclip
                    raw_em_list = json.loads(em_sidecar_path.read_text(encoding="utf-8")) or []
                    for em_spec in raw_em_list[:12]:
                        em_png = liveclip.render_apple_emoji_png(
                            str(em_spec.get("emoji") or ""),
                            size=128,
                            assets_dir=BASE_DIR / "assets",
                        )
                        if em_png and em_png.exists():
                            em_spec["png_path"] = str(em_png)
                            emoji_png_items.append(em_spec)
                            cmd.extend(["-i", str(em_png)])
                except Exception as em_ex:
                    print(f"[Clip Editor] Emoji PNG overlay warning: {em_ex}")

            if trim_dur > 0.4:
                cmd.extend(["-t", f"{trim_dur:.2f}"])

            voice_divider = str(body.get("voice_divider", "none") or "none").strip().lower()
            voice_divider_y_pct = max(5.0, min(95.0, float(body.get("voice_divider_y_pct", 40) or 40)))
            has_voice_divider = voice_divider not in ("none", "off", "")

            if wm_items or has_voice_divider or emoji_png_items:
                import liveclip
                fc_parts = []
                prev_lbl = "0:v"
                if vf_parts:
                    fc_parts.append(f"[0:v]{','.join(vf_parts)}[vbase]")
                    prev_lbl = "vbase"

                map_audio_lbl = "0:a?"
                if has_voice_divider:
                    # Probe clip dimensions & audio stream
                    vid_w, vid_h, has_aud = 1080, 1920, (volume > 0.0)
                    try:
                        pr_v = subprocess.run(
                            [
                                "ffprobe", "-v", "error",
                                "-show_entries", "stream=codec_type,width,height",
                                "-of", "json", str(src),
                            ],
                            capture_output=True, text=True, timeout=5,
                        )
                        if pr_v.returncode == 0 and pr_v.stdout.strip():
                            st_list = json.loads(pr_v.stdout).get("streams") or []
                            v_st = next((s for s in st_list if s.get("codec_type") == "video"), None)
                            a_st = next((s for s in st_list if s.get("codec_type") == "audio"), None)
                            if v_st and reframe == "keep":
                                vid_w = int(v_st.get("width") or 1080)
                                vid_h = int(v_st.get("height") or 1920)
                            has_aud = bool(a_st) and (volume > 0.0)
                    except Exception:
                        pass

                    div_y_px = max(8, min(vid_h - 8, int(round((voice_divider_y_pct / 100.0) * vid_h))))
                    aud_for_wave = "0:a"
                    if has_aud and voice_divider not in ("minimal_line", "on"):
                        af_chain = ",".join(af_parts) if af_parts else "anull"
                        fc_parts.append(f"[0:a]{af_chain},asplit=2[a_wave][aout]")
                        aud_for_wave = "a_wave"
                        map_audio_lbl = "[aout]"
                        af_parts = []
                    out_div_lbl = "vdiv" if (wm_items or emoji_png_items) else "vout"
                    div_flt = liveclip.build_voice_divider_filter(
                        style=voice_divider,
                        div_y=div_y_px,
                        has_audio=has_aud,
                        input_v_label=prev_lbl,
                        output_v_label=out_div_lbl,
                        audio_label=aud_for_wave,
                        width=vid_w,
                    )
                    fc_parts.append(div_flt)
                    prev_lbl = out_div_lbl

                pos_counts: dict[str, int] = {}
                for idx_w, w_it in enumerate(wm_items):
                    inp_idx = idx_w + 1
                    sz = liveclip._parse_watermark_size(w_it.get("size", wm_size_val), 180)
                    pos = w_it.get("pos") or wm_pos_val
                    slot = pos_counts.get(pos, 0)
                    pos_counts[pos] = slot + 1
                    ox, oy = liveclip._watermark_overlay_xy(pos, slot, sz)
                    wm_scale = liveclip._build_watermark_scale_filter(
                        w_it,
                        default_size=wm_size_val,
                        default_opacity=wm_op_val,
                        default_blend=wm_blend_val,
                    )
                    fc_parts.append(f"[{inp_idx}:v]{wm_scale}[wm{idx_w}]")
                    is_last = (idx_w == (len(wm_items) - 1)) and (not emoji_png_items)
                    out_lbl = "vout" if is_last else f"vw{idx_w}"
                    fc_parts.append(f"[{prev_lbl}][wm{idx_w}]overlay={ox}:{oy}[{out_lbl}]")
                    prev_lbl = out_lbl

                for idx_e, em_it in enumerate(emoji_png_items):
                    em_inp = 1 + len(wm_items) + idx_e
                    em_sz = max(36, min(200, int(em_it.get("size") or 72)))
                    em_x = int(em_it.get("x") or 480)
                    em_y = int(em_it.get("y") or 800)
                    em_s = max(0.0, float(em_it.get("start") or 0.0))
                    em_e = max(em_s + 0.1, float(em_it.get("end") or 999.0))
                    em_mode = str(em_it.get("mode") or "inline")
                    fc_parts.append(f"[{em_inp}:v]scale={em_sz}:{em_sz}:flags=lanczos,format=rgba[em{idx_e}]")
                    is_last_em = idx_e == (len(emoji_png_items) - 1)
                    out_lbl = "vout" if is_last_em else f"vem{idx_e}"
                    if em_mode == "inline":
                        fc_parts.append(
                            f"[{prev_lbl}][em{idx_e}]overlay=x={em_x}:y={em_y}:format=auto:enable='between(t,{em_s:.2f},{em_e:.2f})'[{out_lbl}]"
                        )
                    else:
                        # Subtle spring-float bounce for animated pop stickers above captions
                        y_expr = f"{em_y}+round(10*sin((t-{em_s:.2f})*6))"
                        fc_parts.append(
                            f"[{prev_lbl}][em{idx_e}]overlay=x={em_x}:y='{y_expr}':format=auto:enable='between(t,{em_s:.2f},{em_e:.2f})'[{out_lbl}]"
                        )
                    prev_lbl = out_lbl

                cmd.extend(["-filter_complex", ";".join(fc_parts), "-map", "[vout]", "-map", map_audio_lbl])
            elif vf_parts:
                cmd.extend(["-vf", ",".join(vf_parts)])
            if af_parts:
                cmd.extend(["-af", ",".join(af_parts)])
            import liveclip as _lc_enc
            cmd.extend(_lc_enc.get_video_encode_args(hw_accel=True, quality="high") + ["-c:a", "aac", "-b:a", "192k", str(out_path)])

            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                if tmp_ass_path and tmp_ass_path.exists():
                    tmp_ass_path.unlink(missing_ok=True)
                if em_sidecar_path and em_sidecar_path.exists():
                    em_sidecar_path.unlink(missing_ok=True)
                if res.returncode != 0 or not out_path.exists():
                    self._send_json({"error": f"FFmpeg edit failed: {res.stderr[-300:]}"}, status=500)
                    return

                intro_sfx = str(body.get("intro_sfx", "none") or "none").strip().lower()
                if intro_sfx in ("whoosh", "impact", "pop", "scratch") and volume > 0.0:
                    try:
                        import liveclip
                        sfx_map = liveclip.ensure_builtin_sfx(BASE_DIR / "assets")
                        sfx_tmp = out_path.parent / f".tmp_sfx_{out_path.name}"
                        if liveclip.apply_sfx_mix(out_path, [(intro_sfx, 0.05, 0.80)], sfx_tmp, sfx_map, master_volume=0.80):
                            shutil.move(str(sfx_tmp), str(out_path))
                        elif sfx_tmp.exists():
                            sfx_tmp.unlink(missing_ok=True)
                    except Exception:
                        pass

                if not save_as_new:
                    shutil.move(str(out_path), str(src))
                    out_path = src
                else:
                    if src.with_suffix(".txt").exists():
                        shutil.copy2(src.with_suffix(".txt"), out_path.with_suffix(".txt"))
                new_rel = str(out_path.relative_to(CLIPS_DIR))
                self._send_json({
                    "ok": True,
                    "rel_path": new_rel,
                    "media_url": f"/media/{urllib.parse.quote(new_rel)}",
                    "name": out_path.name,
                })
            except Exception as ex:
                self._send_json({"error": f"Edit error: {ex}"}, status=500)
            return

        if path == "/api/clips/save-meta":
            rel = str(body.get("rel_path", "")).strip()
            meta_text = str(body.get("meta_text", ""))
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            src.with_suffix(".txt").write_text(meta_text, encoding="utf-8")
            self._send_json({"ok": True})
            return

        if path == "/api/copy-style":
            target = str(body.get("target", "")).strip()
            cookies_browser = str(body.get("cookies_from_browser", "") or "").strip()
            if not target:
                self._send_json({"error": "Paste a reference short URL or select a local video first!"}, status=400)
                return
            try:
                res = analyze_reference_video_style(target, cookies_browser=cookies_browser)
                self._send_json(res)
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        if path == "/api/producer/transcribe":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            try:
                data = transcribe_clip_words(src)
                self._send_json({"ok": True, **data})
            except Exception as ex:
                self._send_json({"error": f"Transcription failed: {ex}"}, status=500)
            return

        if path == "/api/ytdlp/info":
            url = str(body.get("url") or "").strip()
            cookies_browser = str(body.get("cookies_browser") or "").strip().lower()
            if not url:
                self._send_json({"error": "Provide a video or stream URL"}, status=400)
                return
            try:
                import yt_dlp
                ydl_opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "skip_download": True,
                    "noplaylist": True,
                    "socket_timeout": 20,
                }
                if cookies_browser in ("chrome", "safari", "firefox", "brave", "edge"):
                    ydl_opts["cookiesfrombrowser"] = (cookies_browser,)
                elif (BASE_DIR / "cookies.txt").exists():
                    ydl_opts["cookiefile"] = str(BASE_DIR / "cookies.txt")
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if not isinstance(info, dict):
                    raise RuntimeError("No metadata returned by yt-dlp")
                # Extract top Most Replayed heatmap peaks (if available on YouTube)
                heatmap = info.get("heatmap") or []
                peaks = []
                if isinstance(heatmap, list) and heatmap:
                    sorted_hm = sorted(heatmap, key=lambda x: float(x.get("value") or 0), reverse=True)
                    for item in sorted_hm:
                        st = float(item.get("start_time") or 0)
                        en = float(item.get("end_time") or (st + 25))
                        if all(abs(st - p["start"]) >= 25.0 for p in peaks):
                            peaks.append({
                                "start": round(max(0.0, st - 4.0), 1),
                                "end": round(max(st + 20.0, en + 6.0), 1),
                                "score": int(round(float(item.get("value") or 0) * 100)),
                            })
                        if len(peaks) >= 6:
                            break
                    peaks.sort(key=lambda x: x["start"])
                chapters = [
                    {
                        "title": str(ch.get("title") or f"Chapter {i+1}")[:60],
                        "start": round(float(ch.get("start_time") or 0), 1),
                        "end": round(float(ch.get("end_time") or 0), 1),
                    }
                    for i, ch in enumerate((info.get("chapters") or [])[:20])
                ]
                self._send_json({
                    "ok": True,
                    "id": str(info.get("id") or ""),
                    "title": str(info.get("title") or "Untitled Video"),
                    "uploader": str(info.get("uploader") or info.get("channel") or ""),
                    "extractor": str(info.get("extractor_key") or info.get("extractor") or ""),
                    "duration": float(info.get("duration") or 0),
                    "is_live": bool(info.get("is_live")),
                    "thumbnail": str(info.get("thumbnail") or ""),
                    "view_count": int(info.get("view_count") or 0),
                    "heatmap_peaks": peaks,
                    "chapters": chapters,
                })
            except Exception as ex:
                self._send_json({"error": f"yt-dlp inspect failed: {ex}"}, status=500)
            return

        if path == "/api/ytdlp/download":
            url = str(body.get("url") or "").strip()
            quality = str(body.get("quality") or "1080p").strip().lower()
            cookies_browser = str(body.get("cookies_browser") or "").strip().lower()
            start_ts = str(body.get("start") or "").strip()
            end_ts = str(body.get("end") or "").strip()
            if not url:
                self._send_json({"error": "Provide a URL to download"}, status=400)
                return
            try:
                dl_dir = CLIPS_DIR / "ytdlp_downloads"
                dl_dir.mkdir(parents=True, exist_ok=True)
                stamp = int(time.time())
                out_tmpl = str(dl_dir / f"ytdlp_{stamp}_%(title).48s.%(ext)s")
                cookie_args = []
                if cookies_browser in ("chrome", "safari", "firefox", "brave", "edge"):
                    cookie_args = ["--cookies-from-browser", cookies_browser]
                elif (BASE_DIR / "cookies.txt").exists():
                    cookie_args = ["--cookies", str(BASE_DIR / "cookies.txt")]
                js_args = ["-4", "--js-runtimes", "node", "--remote-components", "ejs:github"] if shutil.which("node") else ["-4"]

                cmd = ["yt-dlp", "--no-playlist", "--restrict-filenames"]
                if quality == "mp3":
                    cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
                elif quality == "720p":
                    cmd += ["-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best", "--merge-output-format", "mp4"]
                elif quality == "best":
                    cmd += ["-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "--merge-output-format", "mp4"]
                else:
                    cmd += ["-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best", "--merge-output-format", "mp4"]

                if start_ts and end_ts:
                    cmd += ["--download-sections", f"*{start_ts}-{end_ts}", "--force-keyframes-at-cuts"]

                cmd += cookie_args + js_args + ["-o", out_tmpl, url]
                res_dl = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
                if res_dl.returncode != 0:
                    err_ln = (res_dl.stderr or res_dl.stdout or "yt-dlp failed").strip().splitlines()[-1]
                    self._send_json({"error": f"yt-dlp download failed: {err_ln[:220]}"}, status=500)
                    return

                created = sorted(dl_dir.glob(f"ytdlp_{stamp}_*"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not created:
                    self._send_json({"error": "Download finished but output file was not found"}, status=500)
                    return
                out_f = created[0]
                rel_path = str(out_f.resolve().relative_to(CLIPS_DIR.resolve()))
                self._send_json({
                    "ok": True,
                    "name": out_f.name,
                    "rel_path": rel_path,
                    "size_mb": round(out_f.stat().st_size / (1024 * 1024), 2),
                    "media_url": f"/media/{urllib.parse.quote(rel_path)}",
                })
            except subprocess.TimeoutExpired:
                self._send_json({"error": "yt-dlp download timed out (try a shorter section or 720p)"}, status=504)
            except Exception as ex:
                self._send_json({"error": f"yt-dlp download error: {ex}"}, status=500)
            return

        if path == "/api/ytdlp/update":
            try:
                r_up = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"],
                    capture_output=True, text=True, timeout=90
                )
                r_ver = subprocess.run(["yt-dlp", "--version"], capture_output=True, text=True, timeout=5)
                new_ver = r_ver.stdout.strip() if r_ver.returncode == 0 else "updated"
                self._send_json({"ok": r_up.returncode == 0, "version": new_ver, "output": (r_up.stdout or r_up.stderr or "")[-300:]})
            except Exception as ex:
                self._send_json({"error": f"Update failed: {ex}"}, status=500)
            return

        if path == "/api/watermark/badge":
            platform = str(body.get("platform") or "youtube").strip().lower()
            handle = str(body.get("handle") or "").strip() or None
            try:
                import liveclip
                badge_path = liveclip.build_watermark_badge_png(platform, handle=handle, assets_dir=str(BASE_DIR / "assets"))
                if not badge_path or not Path(badge_path).exists():
                    self._send_json({"error": f"Could not generate badge for platform '{platform}'"}, status=400)
                    return
                rel_p = str(Path(badge_path).resolve().relative_to(BASE_DIR.resolve()))
                self._send_json({
                    "ok": True,
                    "path": rel_p,
                    "name": Path(badge_path).name,
                    "preview_url": f"/api/frame/{urllib.parse.quote(Path(badge_path).name)}",
                })
            except Exception as ex:
                self._send_json({"error": f"Badge generation failed: {ex}"}, status=500)
            return

        if path == "/api/clips/diarize":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            try:
                from types import SimpleNamespace
                import liveclip
                tr_data = transcribe_clip_words(src)
                raw_words = tr_data.get("words") or []
                trim_s = float(body.get("trim_start") or 0.0)
                trim_e = float(body.get("trim_end") or 0.0)
                t_end_eff = trim_e if trim_e > trim_s + 0.4 else float(tr_data.get("duration") or 9999.0)
                ns_w = []
                for w in raw_words:
                    ws, we = float(w["start"]), float(w["end"])
                    if we <= trim_s or ws >= t_end_eff:
                        continue
                    ns_w.append(SimpleNamespace(
                        word=str(w["word"]).strip(),
                        start=max(0.0, ws - trim_s),
                        end=max(0.05, min(we, t_end_eff) - trim_s),
                    ))
                speakers = liveclip.detect_word_speakers(ns_w, audio_path=str(src), trim_start=trim_s, speed=1.0)
                tagged_parts = []
                c1 = c2 = 0
                for w_obj, sp in zip(ns_w, speakers):
                    if sp == 2:
                        c2 += 1
                    else:
                        c1 += 1
                    tagged_parts.append(f"[S{sp}]{w_obj.word}")
                self._send_json({
                    "ok": True,
                    "tagged_text": " ".join(tagged_parts),
                    "speaker_counts": {"1": c1, "2": c2},
                    "word_count": len(ns_w),
                })
            except Exception as ex:
                self._send_json({"error": f"Speaker detection failed: {ex}"}, status=500)
            return

        if path == "/api/producer/render":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            keep_segments = body.get("keep_segments") or []
            try:
                out_path = render_producer_cut(src, keep_segments, body)
                new_rel = str(out_path.relative_to(CLIPS_DIR))
                self._send_json({
                    "ok": True,
                    "rel_path": new_rel,
                    "media_url": f"/media/{urllib.parse.quote(new_rel)}",
                    "name": out_path.name,
                })
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=500)
            return

        if path == "/api/settings/gemini":
            key = str(body.get("api_key", "") or "").strip()
            cfg = _load_json(CONFIG_FILE, {})
            if key:
                cfg["gemini_api_key"] = key
            else:
                cfg.pop("gemini_api_key", None)
            CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            self._send_json({"ok": True, "has_gemini_key": bool(_get_gemini_api_key())})
            return

        if path == "/api/gemini/analyze-clip":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            try:
                api_key = _get_gemini_api_key(str(body.get("api_key", "") or ""))
                tr = transcribe_clip_words(src)
                transcript = " ".join(w["word"] for w in tr.get("words", []))[:4500]
                if not transcript.strip():
                    transcript = f"(Mostly visual/gaming action clip named {src.name}, duration {tr.get('duration', 30)}s)"
                prompt = (
                    "You are OpusClip's viral short-form video strategist. Analyze this short clip transcript and return STRICT JSON with keys:\n"
                    "- virality_score (integer 65-99)\n"
                    "- hook_score (integer 60-99)\n"
                    "- flow_score (integer 60-99)\n"
                    "- engagement_score (integer 60-99)\n"
                    "- shareability_score (integer 60-99)\n"
                    "- why_viral (2 crisp sentences explaining why viewers will watch/share and 1 tip)\n"
                    "- titles (array of 3 scroll-stopping viral titles under 65 chars)\n"
                    "- hook_banner (1 punchy 3-6 word ALL CAPS on-screen hook banner)\n"
                    "- caption (ready-to-post TikTok/Shorts/Reels caption with 5 relevant hashtags)\n\n"
                    f"Clip filename: {src.name}\nDuration: {tr.get('duration', 30)}s\nTranscript:\n{transcript}"
                )
                analysis = _call_gemini_json(prompt, api_key)
                self._send_json({"ok": True, "analysis": analysis, "transcript": transcript})
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        if path == "/api/gemini/suggest-cuts":
            rel = str(body.get("rel_path", "")).strip()
            src = (CLIPS_DIR / rel).resolve()
            try:
                src.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if not src.exists():
                self._send_json({"error": "Clip not found"}, status=404)
                return
            try:
                api_key = _get_gemini_api_key(str(body.get("api_key", "") or ""))
                tr = transcribe_clip_words(src)
                words = tr.get("words", [])
                if not words:
                    self._send_json({"ok": True, "cut_ids": [], "reason": "No spoken words found."})
                    return
                indexed = " ".join(f"[{w['id']}]{w['word']}" for w in words[:450])
                prompt = (
                    "You are an expert short-form retention editor (like OpusClip AI Producer). "
                    "Review this indexed word transcript where each word is prefixed with [id]. "
                    "Identify ONLY filler words, false starts, stutters, or boring low-retention intro/outro fluff that can be cleanly cut without breaking sentences. "
                    "Return STRICT JSON with keys:\n"
                    "- cut_ids (array of integer word IDs to remove)\n"
                    "- reason (1 short sentence summarizing what you tightened)\n\n"
                    f"Transcript:\n{indexed}"
                )
                res = _call_gemini_json(prompt, api_key)
                cut_ids = [int(x) for x in (res.get("cut_ids") or []) if isinstance(x, (int, float, str)) and str(x).isdigit()]
                self._send_json({"ok": True, "cut_ids": cut_ids, "reason": str(res.get("reason") or "Tightened pacing with Gemini AI.")})
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        if path == "/api/studio/generate-script":
            idea = str(body.get("idea", "") or "").strip()
            if not idea:
                self._send_json({"error": "Describe your video idea first!"}, status=400)
                return
            try:
                api_key = _get_gemini_api_key()
                if api_key:
                    prompt = (
                        "You are an expert short-form motion-graphics video director (like Opus Video Studio). "
                        "Write a punchy 4-scene launch/promo/hook video script for this idea. "
                        "Return STRICT JSON with keys:\n"
                        "- title (short slug title)\n"
                        "- scenes (array of 4 objects, each with: badge [max 18 chars], headline [max 28 chars, punchy], subtext [max 44 chars], duration [number 2.5 to 4.5])\n\n"
                        f"Idea: {idea}"
                    )
                    res = _call_gemini_json(prompt, api_key)
                    self._send_json({"ok": True, "title": res.get("title") or "studio_promo", "scenes": res.get("scenes") or []})
                else:
                    short_idea = idea[:32]
                    self._send_json({
                        "ok": True,
                        "title": "studio_promo",
                        "scenes": [
                            {"badge": "COMING SOON", "headline": short_idea.upper(), "subtext": "You do not want to miss this.", "duration": 3.0},
                            {"badge": "THE HOOK", "headline": "BIGGER & FASTER", "subtext": "Built for non-stop viral moments.", "duration": 3.0},
                            {"badge": "LIVE ACTION", "headline": "BEST CLIPS ONLY", "subtext": "Zero filler. Pure highlights.", "duration": 3.0},
                            {"badge": "SUBSCRIBE NOW", "headline": "WATCH IT LIVE", "subtext": "Turn on notifications today.", "duration": 3.5},
                        ],
                    })
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        if path == "/api/studio/render":
            try:
                out_path = render_studio_video(body)
                new_rel = str(out_path.relative_to(CLIPS_DIR))
                self._send_json({
                    "ok": True,
                    "rel_path": new_rel,
                    "media_url": f"/media/{urllib.parse.quote(new_rel)}",
                    "name": out_path.name,
                })
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=500)
            return

        if path == "/api/check-history":
            target = str(body.get("target", "")).strip()
            tid = _parse_target_id(target)
            hist = _load_json(HISTORY_FILE, {})
            cnt = len(hist.get(tid, [])) if tid else 0
            scores_p = CLIPS_DIR / tid / "scores.json" if tid else None
            if cnt == 0 and scores_p and scores_p.exists():
                sc = _load_json(scores_p, [])
                cnt = len(sc) if isinstance(sc, list) else 0
            self._send_json({"target_id": tid, "previous_clips": cnt})
            return

        if path == "/api/grab-frame":
            target = str(body.get("target", "")).strip()
            cookies_browser = str(body.get("cookies_from_browser", "") or "").strip()
            seek_time = str(body.get("seek_time", "") or "").strip()
            if not target:
                self._send_json({"error": "Paste a YouTube, Twitch, or local video link first!"}, status=400)
                return
            try:
                img_path, w, h = grab_snapshot_frame(target, cookies_browser=cookies_browser, seek_time=seek_time)
                tid = _parse_target_id(target)
                boxes = _load_json(BASE_DIR / "facecam_boxes.json", {})
                saved_box = boxes.get(tid)
                self._send_json({
                    "ok": True,
                    "image_url": f"/api/frame/{urllib.parse.quote(img_path.name)}?t={int(time.time())}",
                    "width": w,
                    "height": h,
                    "target_id": tid,
                    "saved_facecam_box": saved_box,
                })
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        if path == "/api/save-facecam-box":
            tid = str(body.get("target_id", "")).strip()
            box = body.get("box")
            if tid and isinstance(box, list) and len(box) == 4:
                boxes = _load_json(BASE_DIR / "facecam_boxes.json", {})
                boxes[tid] = [int(v) for v in box]
                (BASE_DIR / "facecam_boxes.json").write_text(json.dumps(boxes, indent=2), encoding="utf-8")
                self._send_json({"ok": True})
            else:
                self._send_json({"error": "Invalid target_id or box"}, status=400)
            return

        if path == "/api/upload-watermark":
            fname = Path(str(body.get("filename", "logo.png"))).name
            b64 = str(body.get("data_base64", ""))
            ext = Path(fname).suffix.lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                self._send_json({"error": "Only .png, .jpg, .jpeg, or .webp images are supported."}, status=400)
                return
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            try:
                raw = base64.b64decode(b64)
            except Exception:
                self._send_json({"error": "Invalid image upload data."}, status=400)
                return
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", fname)
            dest = UPLOADS_DIR / safe_name
            dest.write_bytes(raw)
            self._send_json({"ok": True, "path": str(dest), "filename": safe_name})
            return

        if path == "/api/jobs/start":
            try:
                job = start_clip_job(body)
                self._send_json({"ok": True, "job": job})
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)
            return

        m_stop = re.match(r"^/api/jobs/([a-f0-9]+)/stop$", path)
        if m_stop:
            ok = stop_clip_job(m_stop.group(1))
            self._send_json({"ok": ok})
            return

        if path == "/api/clips/favorite":
            rel = str(body.get("rel_path", ""))
            favs = _load_favorites()
            if rel in favs:
                favs.remove(rel)
                state = False
            else:
                favs.add(rel)
                state = True
            _save_favorites(favs)
            self._send_json({"ok": True, "favorite": state})
            return

        if path == "/api/clips/delete":
            rel = str(body.get("rel_path", ""))
            target_file = (CLIPS_DIR / rel).resolve()
            try:
                target_file.relative_to(CLIPS_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return
            if target_file.exists():
                target_file.unlink()
            txt_p = target_file.with_suffix(".txt")
            if txt_p.exists():
                txt_p.unlink()
            favs = _load_favorites()
            if rel in favs:
                favs.discard(rel)
                _save_favorites(favs)
            self._send_json({"ok": True})
            return

        if path == "/api/clips/export-favorites":
            favs = _load_favorites()
            out_dir = CLIPS_DIR / "upload_ready"
            out_dir.mkdir(parents=True, exist_ok=True)
            exported = 0
            for rel in sorted(favs):
                src = (CLIPS_DIR / rel).resolve()
                try:
                    src.relative_to(CLIPS_DIR.resolve())
                except ValueError:
                    continue
                if src.exists():
                    shutil.copy2(src, out_dir / src.name)
                    if src.with_suffix(".txt").exists():
                        shutil.copy2(src.with_suffix(".txt"), out_dir / src.with_suffix(".txt").name)
                    exported += 1
            self._send_json({"ok": True, "exported": exported, "folder": str(out_dir)})
            return

        if path == "/api/clips/action":
            action = str(body.get("action", "")).strip()
            folder = str(body.get("folder", "")).strip()
            folder_path = (CLIPS_DIR / folder).resolve() if folder and folder != "all" else CLIPS_DIR.resolve()
            cmd = [PYTHON_BIN, "-u", str(BASE_DIR / "liveclip.py")]
            if action == "montage":
                cmd.extend(["--montage", str(folder_path), "--montage-duration", str(int(body.get("duration", 45) or 45))])
            elif action == "compile":
                cmd.extend(["--compile", str(folder_path), "--compile-top", str(int(body.get("top", 8) or 8))])
            else:
                self._send_json({"error": "Unknown action"}, status=400)
                return
            jid = uuid.uuid4().hex[:10]
            job = {
                "id": jid,
                "target": f"{action.title()}: {folder or 'clips'}",
                "target_id": folder or "clips",
                "mode": action,
                "workflow": action,
                "layout": "vertical",
                "status": "running",
                "started_at": time.time(),
                "ended_at": None,
                "returncode": None,
                "pid": None,
                "cmd_preview": " ".join(cmd[2:]),
                "logs": [f"[Web Studio] Starting {action} for {folder_path}..."],
                "proc": None,
            }
            with JOBS_LOCK:
                JOBS[jid] = job
            threading.Thread(target=_run_job_thread, args=(jid, cmd), daemon=True).start()
            self._send_json({"ok": True, "job": {k: v for k, v in job.items() if k != "proc"}})
            return

        self.send_error(404, "Not found")


def run_web_studio(port: int = 8765, open_browser: bool = True):
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), LiveClipWebHandler)
    url = f"http://127.0.0.1:{port}"
    print("=" * 60)
    print(f"  LiveClip Web Studio running at: {url}")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 60)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Web Studio] Shutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="LiveClip Web Studio Server")
    ap.add_argument("--port", type=int, default=8765, help="Port to serve on (default: 8765)")
    ap.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    ns = ap.parse_args()
    run_web_studio(port=ns.port, open_browser=not ns.no_browser)
