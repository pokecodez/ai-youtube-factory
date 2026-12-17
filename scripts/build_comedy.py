import os
import json
import base64
import wave
import struct
import math
import requests
import subprocess
import io
import re
import random
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
from faster_whisper import WhisperModel
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
key = os.environ["GEMINI_API_KEY"]
enable_ai_images = os.environ.get("ENABLE_AI_IMAGES", "true").lower() == "true"
max_ai_images = max(0, min(20, int(os.environ.get("MAX_AI_IMAGES_PER_VIDEO", "14"))))
slot = os.environ.get("PUBLISH_SLOT", "private").strip().lower()
out = Path("output")
images = out / "images"
images.mkdir(parents=True, exist_ok=True)
def gemini_post(model, payload, timeout=(20, 180)):
url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
retry_delays =
last_err = None
for attempt in range(len(retry_delays) + 1):
try:
res = requests.post(
url,
headers={"x-goog-api-key": key, "Content-Type": "application/json"},
json=payload,
timeout=timeout,
)
if res.status_code not in (408, 429, 500, 502, 503, 504):
return res
last_err = f"HTTP {res.status_code}: {res.text[:400]}"
if attempt == len(retry_delays):
res.raise_for_status()
wait = retry_delays[attempt]
print(f"Gemini {model} returned {res.status_code}; retrying in {wait}s...")
time.sleep(wait)
except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
last_err = str(exc)
if attempt == len(retry_delays):
raise RuntimeError(f"Gemini failed after retries: {last_err}") from exc
time.sleep(retry_delays[attempt])
raise RuntimeError(f"Gemini failed: {last_err}")
history_path = Path("topic-history.json")
try:
history_data = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {"topics": []}
except Exception:
history_data = {"topics": []}
previous_topics = [str(x) for x in history_data.get("topics", [])]
slot_modes = {
"morning": "How-To Tutorial (absurd fake step-by-step survival or animal guide)",
"noon": "What-If Scenario (ridiculous physics, everyday object, or human body what-if)",
"afternoon": "How-To Tutorial (terrible life advice or social interaction guide)",
"evening": "What-If Scenario (chaotic historical, animal, or superpower what-if)",
"night": "How-To Tutorial (unhinged guide to dealing with nature, ghosts, or wildlife)",
"private": "How-To Tutorial (absurd fake animal or survival guide)",
}
mode_desc = slot_modes.get(slot, slot_modes["private"])
seed_ideas = [
"How to Tame a Wild Crow",
"How to Establish Dominance Over a Goose",
"What If Humans Shed Their Skin Like Lizards",
"How to Survive a Bear Attack Using Pure Confidence",
"What If Gravity Turned Off for 15 Seconds Every Tuesday",
"How to Win an Argument With a Squirrel",
"What If Animals Could File Tax Returns",
"How to Befriend a Raccoon Without Losing Your Fingers",
"How to Parallel Park Using Basic Geometry and Panic",
"What If Every Time You Lied Your Shoes Got Slightly Bigger",
"How to Convince a Pigeon You Are Its King",
"What If Mosquitos Were the Size of Golden Retrievers",
"How to Fall Asleep in 10 Seconds by Outsmarting Your Brain",
"What If the Sun Took a Sick Day",
"How to Safely Pet a Wild Porcupine",
"What If You Never Had to Blink Again",
]
idea_prompt = f"""You are the head writer for a viral comedic stick-figure YouTube channel (like Sam O'Nella Academy meets Casually Explained meets absurd MS-Paint comedy).
Target format for this slot: {mode_desc}.
Do NOT repeat any previously uploaded topics: {json.dumps(previous_topics[-300:])}
Inspiration seeds (pick one if unused, or invent an even funnier original one in the exact same style): {json.dumps(seed_ideas)}
CRITICAL COMEDY RULES:
• If it is a "How-To", NEVER give real, sensible advice. Deliver deadpan, confident narration while describing completely unhinged, hilarious stick-figure actions (e.g., for "How to Tame a Wild Crow": Step 1 is aggressively praying to the crow on your knees; Step 2 is stomping on a cardboard decoy crow in front of the real crow to establish dominance; Step 3 is offering it your credit card).
• If it is a "What-If", escalate from a semi-logical premise into total absurd stick-figure chaos.
• Target 650 to 850 spoken words (around 4 to 5 minutes of fast-paced comedy).
• Break the video into 18 to 26 punchy visual scenes.
• Every scene MUST include:
	• "narration": exact spoken lines for that scene (clean spoken English, no stage directions inside narration).
	• "visual_action": vivid description of what the stick figure is doing in MS-Paint / black-and-white stick-figure comic style with minimal accent color.
	• "pose": one of ["praying", "stomping", "pointing", "running", "tpose", "confused", "holding_item", "exploding", "crying", "triumph"]
	• "caption_badge": short 2-4 word comic label shown in the corner (e.g., "STEP 1: SUBMIT", "DOMINANCE ASSERTED", "BAD IDEA").
	• "sfx": one of ["none", "boom", "boing", "slap", "stomp", "scratch", "ding", "drumroll"]
Return ONLY valid JSON:
{{
"topic": "short canonical topic name",
"title": "catchy YouTube title under 70 chars (e.g. How to Tame a Wild Crow)",
"description": "2 funny sentences describing the video",
"hashtags": ["#animation", "#stickfigure", "#comedy"],
"tags": ["how to tame a crow", "stick figure animation", "funny tutorial", "what if", "comedy animation"],
"scenes": [
{{
"index": 1,
"narration": "...",
"visual_action": "...",
"pose": "pointing",
"caption_badge": "STEP 1",
"sfx": "ding"
}}
]
}}"""
res = gemini_post(
"gemini-2.5-flash",
{
"contents": [{"parts": [{"text": idea_prompt}]}],
"generationConfig": {
"temperature": 0.9,
"maxOutputTokens": 6500,
"responseMimeType": "application/json",
},
},
)
res.raise_for_status()
raw_json = "".join(p.get("text", "") for p in res.json()["candidates"]["content"]["parts"]).strip()
raw_json = re.sub(r"^(?:json)?\s*|\s*$", "", raw_json)
plan = json.loads(raw_json)
topic = re.sub(r"\s+", " ", str(plan.get("topic") or plan.get("title") or "How to Tame a Wild Crow")).strip()[:100]
video_title = re.sub(r"\s+", " ", str(plan.get("title") or topic)).strip()[:95]
scenes_data = plan.get("scenes") or []
if len(scenes_data) < 8:
raise SystemExit(f"Script planner returned too few scenes ({len(scenes_data)}).")
for idx, sc in enumerate(scenes_data, start=1):
sc["index"] = idx
sc["narration"] = re.sub(r"[^]]|[^])", "", str(sc.get("narration", ""))).strip()
scenes_data = [sc for sc in scenes_data if len(sc["narration"].split()) >= 4]
full_script = "\n\n".join(sc["narration"] for sc in scenes_data)
print(f"Generated comedy script: '{video_title}' ({len(full_script.split())} words across {len(scenes_data)} scenes)")

Generate Gemini TTS Narration

tts_res = gemini_post(
"gemini-2.5-flash-preview-tts",
{
"contents": [{"parts": [{"text": full_script}]}],
"generationConfig": {
"responseModalities": ["AUDIO"],
"speechConfig": {
"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Charon"}}
},
},
},
timeout=(20, 300),
)
if not tts_res.ok:
print(tts_res.text[:1500])
tts_res.raise_for_status()
audio_b64 = None
mime_type = ""
for part in tts_res.json().get("candidates", [{}]).get("content", {}).get("parts", []):
inline = part.get("inlineData") or part.get("inline_data") or {}
if inline.get("data"):
audio_b64 = inline["data"]
mime_type = inline.get("mimeType") or inline.get("mime_type") or ""
break
if not audio_b64:
raise SystemExit("Gemini TTS returned no audio.")
audio_bytes = base64.b64decode(audio_b64)
raw_wav = out / "narration-raw.wav"
if audio_bytes.startswith(b"RIFF"):
raw_wav.write_bytes(audio_bytes)
else:
sr_match = re.search(r"rate=(\d+)", mime_type)
sr = int(sr_match.group(1)) if sr_match else 24000
with wave.open(str(raw_wav), "wb") as wf:
wf.setnchannels(1)
wf.setsampwidth(2)
wf.setframerate(sr)
wf.writeframes(audio_bytes)
subprocess.run(
[
"ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
"-i", str(raw_wav), "-af", "atempo=1.03",
"-ar", "24000", "-ac", "1", str(out / "narration.wav"),
],
check=True,
)
duration = float(
subprocess.check_output(
["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out / "narration.wav")],
text=True,
).strip()
)
print(f"Narration ready: {duration:.1f}s")
def draw_stick_scene(path, scene_idx, pose, action_text, badge_text):
W, H = 1920, 1080
canvas = Image.new("RGB", (W, H), (250, 249, 245))
draw = ImageDraw.Draw(canvas)
for gy in range(80, H, 65):
draw.line((0, gy, W, gy), fill=(232, 238, 245), width=2)
draw.line((150, 0, 150, H), fill=(245, 210, 210), width=3)
ground_y = 840
draw.line((180, ground_y, 1740, ground_y), fill=(30, 30, 30), width=7)
try:
badge_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
sub_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
except OSError:
badge_font = ImageFont.load_default()
sub_font = ImageFont.load_default()
badge = (badge_text or f"SCENE {scene_idx}").upper()[:28]
draw.rounded_rectangle((180, 55, 180 + max(260, len(badge) * 23), 120), radius=12, fill=(255, 224, 66), outline=(20, 20, 20), width=5)
draw.text((205, 68), badge, font=badge_font, fill=(20, 20, 20))
cx, hip_y = 660, 650
head_r = 56
ink = (20, 20, 20)
lw = 11
if pose == "praying":
kx, ky = cx + 20, ground_y - 15
draw.line((kx - 70, ky, kx, ky), fill=ink, width=lw)
draw.line((kx, ky, kx + 10, hip_y + 40), fill=ink, width=lw)
neck = (kx + 55, hip_y - 120)
draw.line((kx + 10, hip_y + 40, neck[0], neck[1]), fill=ink, width=lw)
draw.ellipse((neck[0] + 15 - head_r, neck[1] - 75 - head_r, neck[0] + 15 + head_r, neck[1] - 75 + head_r), outline=ink, width=lw, fill=(255, 255, 255))
elbow = (neck[0] + 65, neck[1] + 45)
hands = (neck[0] + 110, neck[1] - 10)
draw.line((neck[0], neck[1] + 25, elbow[0], elbow[1], hands[0], hands[1]), fill=ink, width=lw)
for ray in range(-2, 3):
draw.line((hands[0] + 35, hands[1] + ray * 18, hands[0] + 75, hands[1] + ray * 28), fill=(245, 180, 0), width=5)
elif pose == "stomping":
neck = (cx, hip_y - 190)
draw.line((cx, hip_y, neck[0], neck[1]), fill=ink, width=lw)
draw.ellipse((neck[0] - head_r, neck[1] - head_r - 10, neck[0] + head_r, neck[1] + head_r - 10), outline=ink, width=lw, fill=(255, 255, 255))
draw.line((neck[0] - 25, neck[1] - 25, neck[0] - 5, neck[1] - 12), fill=(220, 30, 30), width=6)
draw.line((neck[0] + 25, neck[1] - 25, neck[0] + 5, neck[1] - 12), fill=(220, 30, 30), width=6)
draw.line((cx, hip_y, cx - 55, ground_y), fill=ink, width=lw)
knee = (cx + 95, hip_y - 30)
foot = (cx + 105, ground_y - 25)
draw.line((cx, hip_y, knee[0], knee[1], foot[0], foot[1]), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 35, cx - 80, neck[1] - 10), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 35, cx + 85, neck[1] - 15), fill=ink, width=lw)
for ang in range(0, 180, 30):
rad = math.radians(ang)
draw.line((foot[0] + math.cos(rad) * 35, ground_y - math.sin(rad) * 20, foot[0] + math.cos(rad) * 85, ground_y - math.sin(rad) * 55), fill=(230, 45, 45), width=6)
elif pose == "tpose":
neck = (cx, hip_y - 195)
draw.line((cx, hip_y, neck[0], neck[1]), fill=ink, width=lw)
draw.ellipse((neck[0] - head_r, neck[1] - head_r - 10, neck[0] + head_r, neck[1] + head_r - 10), outline=ink, width=lw, fill=(255, 255, 255))
draw.line((cx - 175, neck[1] + 35, cx + 175, neck[1] + 35), fill=ink, width=lw)
draw.line((cx, hip_y, cx - 50, ground_y), fill=ink, width=lw)
draw.line((cx, hip_y, cx + 50, ground_y), fill=ink, width=lw)
elif pose == "running":
neck = (cx + 45, hip_y - 180)
draw.line((cx, hip_y, neck[0], neck[1]), fill=ink, width=lw)
draw.ellipse((neck[0] - head_r, neck[1] - head_r - 10, neck[0] + head_r, neck[1] + head_r - 10), outline=ink, width=lw, fill=(255, 255, 255))
draw.line((cx, hip_y, cx - 105, ground_y - 35), fill=ink, width=lw)
draw.line((cx, hip_y, cx + 115, ground_y), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 30, neck[0] - 95, neck[1] + 75), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 30, neck[0] + 105, neck[1] - 10), fill=ink, width=lw)
for sy in (-40, 0, 40):
draw.line((cx - 180, hip_y + sy, cx - 110, hip_y + sy), fill=(120, 140, 170), width=5)
else:
neck = (cx, hip_y - 195)
draw.line((cx, hip_y, neck[0], neck[1]), fill=ink, width=lw)
draw.ellipse((neck[0] - head_r, neck[1] - head_r - 10, neck[0] + head_r, neck[1] + head_r - 10), outline=ink, width=lw, fill=(255, 255, 255))
draw.ellipse((neck[0] + 10, neck[1] - 25, neck[0] + 22, neck[1] - 13), fill=ink)
draw.ellipse((neck[0] + 32, neck[1] - 25, neck[0] + 44, neck[1] - 13), fill=ink)
draw.line((cx, hip_y, cx - 60, ground_y), fill=ink, width=lw)
draw.line((cx, hip_y, cx + 65, ground_y), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 40, cx - 75, hip_y - 30), fill=ink, width=lw)
draw.line((neck[0], neck[1] + 40, cx + 165, neck[1] + 15), fill=ink, width=lw)
tx, ty = 1320, ground_y - 55
draw.ellipse((tx - 65, ty - 45, tx + 65, ty + 35), fill=(35, 38, 45))
draw.ellipse((tx - 95, ty - 80, tx - 35, ty - 20), fill=(35, 38, 45))
draw.polygon([(tx - 95, ty - 55), (tx - 140, ty - 45), (tx - 95, ty - 35)], fill=(245, 175, 30))
draw.ellipse((tx - 75, ty - 62, tx - 61, ty - 48), fill=(255, 255, 255))
draw.ellipse((tx - 72, ty - 59, tx - 64, ty - 51), fill=(15, 15, 15))
draw.line((tx - 15, ty + 35, tx - 20, ground_y), fill=(245, 175, 30), width=6)
draw.line((tx + 20, ty + 35, tx + 15, ground_y), fill=(245, 175, 30), width=6)
short_action = (action_text or "")[:110]
if short_action:
draw.rounded_rectangle((960, 170, 1740, 320), radius=18, fill=(255, 255, 255), outline=(25, 25, 25), width=5)
words_a = short_action.split()
lines_a, cur = [], ""
for w in words_a:
if len(cur + " " + w) <= 36:
cur = (cur + " " + w).strip()
else:
lines_a.append(cur)
cur = w
if cur:
lines_a.append(cur)
ay = 192
for line in lines_a[:3]:
draw.text((990, ay), line, font=sub_font, fill=(25, 25, 25))
ay += 38
canvas.save(path, "JPEG", quality=90)
def generate_ai_stick_panel(path, scene):
prompt = (
"Simple funny MS Paint stick figure webcomic panel on a clean off-white paper background, "
"thick black hand-drawn marker lines, expressive comedic stick figure character, minimal flat accent colors, "
"Sam O'Nella Academy and Casually Explained comedy animation style, 16:9 widescreen, NO text or speech bubbles. "
f"Video topic: {topic}. Scene action: {scene.get('visual_action', '')}"
)
try:
res = requests.post(
"googleapis.com",
headers={"x-goog-api-key": key, "Content-Type": "application/json"},
json={
"contents": [{"parts": [{"text": prompt}]}],
"generationConfig": {"responseModalities": ["IMAGE"]},
},
timeout=(20, 120),
)
if not res.ok:
print(f"Gemini image API status {res.status_code}: {res.text[:300]}")
return False
parts = res.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
encoded = next(
(p.get("inlineData", p.get("inline_data", {})).get("data") for p in parts if p.get("inlineData", p.get("inline_data", {})).get("data")),
None,
)
if not encoded:
return False
img = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")
img = ImageOps.fit(img, (1920, 1080), method=Image.Resampling.LANCZOS)
img.save(path, "JPEG", quality=90)
return True
except Exception as exc:
print(f"AI panel fallback triggered: {exc}")
return False
ai_used = 0
stride = max(1, len(scenes_data) // max(1, max_ai_images))
for idx, sc in enumerate(scenes_data, start=1):
img_path = images / f"image-{idx}.jpg"
use_ai = enable_ai_images and ai_used < max_ai_images and ((idx - 1) % stride == 0)
ok = False
if use_ai:
ok = generate_ai_stick_panel(img_path, sc)
if ok:
ai_used += 1
print(f"Scene {idx:02d}: generated Gemini stick-figure panel.")
if not ok:
draw_stick_scene(
img_path,
idx,
sc.get("pose", "pointing"),
sc.get("visual_action", ""),
sc.get("caption_badge", f"PART {idx}"),
)
print(f"Scene {idx:02d}: rendered procedural stick-figure panel ({sc.get('pose')}).")

Align Subtitles with Whisper

print("Running Whisper word-level alignment...")
whisper = WhisperModel("base", device="cpu", compute_type="int8")
segments, _ = whisper.transcribe(str(out / "narration.wav"), word_timestamps=True, vad_filter=True)
spoken_words = []
for seg in segments:
for w in (seg.words or []):
tok = w.word.strip()
if tok and w.end > w.start:
spoken_words.append({"text": tok, "start": float(w.start), "end": float(w.end)})
def srt_stamp(sec):
ms = int(max(0.0, sec) * 1000)
h, ms = divmod(ms, 3600000)
m, ms = divmod(ms, 60000)
s, ms = divmod(ms, 1000)
return f"{h:02}:{m:02}:{s:02},{ms:03}"
if len(spoken_words) >= 20:
groups, cur, g_start, g_end = [], [], None, None
for w in spoken_words:
if cur and (len(cur) >= 6 or w["end"] - g_start >= 2.8 or w["start"] - g_end >= 0.55):
groups.append((g_start, g_end, " ".join(x["text"] for x in cur)))
cur, g_start = [], None
if not cur:
g_start = w["start"]
cur.append(w)
g_end = w["end"]
if cur:
groups.append((g_start, g_end, " ".join(x["text"] for x in cur)))
else:
all_w = full_script.split()
groups = []
for i in range(0, len(all_w), 6):
s_t = duration * (i / len(all_w))
e_t = duration * (min(len(all_w), i + 6) / len(all_w))
groups.append((s_t, e_t, " ".join(all_w[i:i + 6])))
with open(out / "captions.srt", "w", encoding="utf-8") as cf:
for idx, (st, en, txt) in enumerate(groups, start=1):
cf.write(f"{idx}\n{srt_stamp(st)} --> {srt_stamp(max(st + 0.25, en))}\n{txt}\n\n")

Compute scene timings

total_words = sum(max(1, len(sc["narration"].split())) for sc in scenes_data)
cursor = 0.0
scene_timings = []
for sc in scenes_data:
wc = max(1, len(sc["narration"].split()))
seg_dur = max(1.2, duration * (wc / total_words))
scene_timings.append(
{
"index": sc["index"],
"file": f"image-{sc['index']}.jpg",
"start": cursor,
"duration": seg_dur,
"sfx": sc.get("sfx", "none"),
}
)
cursor += seg_dur
scale_factor = duration / max(0.1, cursor)
cursor = 0.0
for st in scene_timings:
st["start"] = cursor
st["duration"] *= scale_factor
cursor += st["duration"]

Synthesize Cartoon SFX Track

sr = 24000
total_samples = int((duration + 2.0) * sr)
sfx_mix = [0.0] * total_samples
def add_sfx(kind, start_sec):
idx0 = int(start_sec * sr)
if kind == "boom":
length = int(0.85 * sr)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
freq = 110.0 * math.exp(-3.2 * t) + 36.0
env = math.exp(-3.5 * t)
sfx_mix[idx0 + i] += math.sin(2 * math.pi * freq * t) * env * 0.75
elif kind == "boing":
length = int(0.55 * sr)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
freq = 260.0 + 180.0 * math.sin(2 * math.pi * 14.0 * t) * math.exp(-3.0 * t)
env = math.exp(-4.5 * t)
sfx_mix[idx0 + i] += math.sin(2 * math.pi * freq * t) * env * 0.55
elif kind in ("slap", "stomp"):
length = int(0.28 * sr)
rng = random.Random(42)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
noise = rng.uniform(-1.0, 1.0) * math.exp(-18.0 * t)
thump = math.sin(2 * math.pi * 95.0 * math.exp(-10 * t) * t) * math.exp(-10 * t)
sfx_mix[idx0 + i] += (noise * 0.5 + thump * 0.7) * 0.7
elif kind == "ding":
length = int(0.6 * sr)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
env = math.exp(-5.0 * t)
sfx_mix[idx0 + i] += (math.sin(2 * math.pi * 1318.5 * t) + 0.4 * math.sin(2 * math.pi * 2637.0 * t)) * env * 0.45
elif kind == "scratch":
length = int(0.42 * sr)
rng = random.Random(99)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
freq = 900.0 - 700.0 * (t / 0.42)
env = math.sin(math.pi * (t / 0.42))
sfx_mix[idx0 + i] += (math.sin(2 * math.pi * freq * t) * 0.4 + rng.uniform(-0.4, 0.4)) * env * 0.5
elif kind == "drumroll":
length = int(0.9 * sr)
rng = random.Random(7)
for i in range(length):
if idx0 + i >= total_samples:
break
t = i / sr
hit = abs(math.sin(2 * math.pi * 16.0 * t)) ** 3
sfx_mix[idx0 + i] += rng.uniform(-1.0, 1.0) * hit * (t / 0.9) * 0.45
for st in scene_timings:
if st["sfx"] and st["sfx"] != "none":
add_sfx(st["sfx"], st["start"] + 0.15)
with wave.open(str(out / "sfx-track.wav"), "wb") as wf:
wf.setnchannels(1)
wf.setsampwidth(2)
wf.setframerate(sr)
buf = bytearray()
for sample in sfx_mix:
clamped = max(-0.9, min(0.9, sample))
buf.extend(struct.pack("<h", int(clamped * 32767)))
wf.writeframes(buf)

Generate upbeat comedic background music

music_dur = duration + 3.0
music_sr = 22050
music_samples = int(music_dur * music_sr)
notes = [261.63, 329.63, 392.00, 329.63, 293.66, 349.23, 440.00, 349.23]
beat_len = 0.28
with wave.open(str(out / "background-music.wav"), "wb") as wf:
wf.setnchannels(2)
wf.setsampwidth(2)
wf.setframerate(music_sr)
buf = bytearray()
for start in range(0, music_samples, 4096):
for n in range(start, min(start + 4096, music_samples)):
t = n / music_sr
beat_idx = int(t / beat_len)
beat_t = t - beat_idx * beat_len
freq = notes[beat_idx % len(notes)]
env = math.exp(-11.0 * beat_t) * min(1.0, t / 1.5) * min(1.0, max(0.0, (music_dur - t) / 2.0))
pluck = (math.sin(2 * math.pi * freq * beat_t) + 0.35 * math.sin(4 * math.pi * freq * beat_t)) * env * 0.22
bass = math.sin(2 * math.pi * (freq / 2.0) * beat_t) * math.exp(-7.0 * beat_t) * 0.18
val = max(-0.7, min(0.7, pluck + bass))
sample = int(val * 32767)
buf.extend(struct.pack("<hh", sample, sample))
wf.writeframesraw(buf)
buf.clear()

Create thumbnail

first_img = out / "images" / "image-1.jpg"
thumb = ImageOps.fit(Image.open(first_img).convert("RGB"), (1280, 720), method=Image.Resampling.LANCZOS)
tdraw = ImageDraw.Draw(thumb)
tdraw.rectangle((0, 0, 1279, 719), outline=(255, 224, 66), width=16)
tdraw.rectangle((0, 520, 1280, 720), fill=(18, 20, 26))
font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
tsize = 64
tfont = ImageFont.truetype(font_bold, tsize)
tclean = re.sub(r"\s+", " ", video_title).strip().upper()
while tdraw.textbbox((0, 0), tclean, font=tfont)[2] > 1180 and tsize > 34:
tsize -= 4
tfont = ImageFont.truetype(font_bold, tsize)
bbox = tdraw.textbbox((0, 0), tclean, font=tfont)
tx = max(40, (1280 - (bbox[2] - bbox[0])) // 2)
tdraw.text((tx, 585), tclean, font=tfont, fill=(255, 230, 80), stroke_width=3, stroke_fill=(0, 0, 0))
thumb.save(out / "thumbnail.jpg", quality=92)

Assemble MP4

fps = 24
clips = out / "render-parts"
clips.mkdir(parents=True, exist_ok=True)
concat_lines = ["ffconcat version 1.0"]
elapsed = 0.0
prev_frame = 0
for idx, sc in enumerate(scene_timings, start=1):
elapsed += float(sc["duration"])
next_frame = round(elapsed * fps)
n_frames = max(1, next_frame - prev_frame)
prev_frame = next_frame
clip_path = clips / f"scene-{idx:03d}.mp4"
img_path = out / "images" / sc["file"]
subprocess.run(
[
"ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
"-loop", "1", "-framerate", str(fps), "-i", str(img_path),
"-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1,format=yuv420p",
"-frames:v", str(n_frames), "-an",
"-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
"-r", str(fps), "-pix_fmt", "yuv420p", str(clip_path),
],
check=True,
)
concat_lines.append(f"file 'render-parts/{clip_path.name}'")
concat_file = out / "scene-clips.ffconcat"
concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
fade_start = max(0.0, duration - 2.5)
filters = (
"[0:v]subtitles=output/captions.srt:"
"force_style='FontName=DejaVu Sans,FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Shadow=1,Alignment=2,MarginV=42'[video];"
"[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.05[narration];"
"[2:a]aformat=sample_fmts=fltp:channel_layouts=stereo,volume=0.85[sfx];"
f"[3:a]aformat=sample_fmts=fltp:channel_layouts=stereo,volume=0.18,afade=t=out:st={fade_start:.3f}:d=2.5[music];"
"[narration][sfx][music]amix=inputs=3:duration=first:normalize=0[audio]"
)
subprocess.run(
[
"ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
"-f", "concat", "-safe", "0", "-i", str(concat_file),
"-i", str(out / "narration.wav"),
"-i", str(out / "sfx-track.wav"),
"-i", str(out / "background-music.wav"),
"-filter_complex", filters,
"-map", "[video]", "-map", "[audio]",
"-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
"-r", str(fps), "-pix_fmt", "yuv420p",
"-c:a", "aac", "-b:a", "160k",
"-t", f"{duration:.3f}", "-movflags", "+faststart",
str(out / "final-video.mp4"),
],
check=True,
)

Upload to YouTube

safe_tags = []
for tag in plan.get("tags", []):
if len(",".join(safe_tags + [tag]).encode("utf-8")) > 440:
break
safe_tags.append(tag)
description = "\n".join([
str(plan.get("description", ""))[:600],
"",
" ".join([str(h) for h in (plan.get("hashtags") or ["#animation", "#comedy", "#stickfigure"])[:3]]),
"",
"DISCLAIMER: Satirical comedy animation. Do not actually try to establish dominance over wild animals.",
])
credentials = Credentials(
token=None,
refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
token_uri="googleapis.com",
client_id=os.environ["YOUTUBE_CLIENT_ID"],
client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
scopes=["googleapis.com"],
)
youtube = build("youtube", "v3", credentials=credentials)
status_body = {
"privacyStatus": "private",
"selfDeclaredMadeForKids": False,
"containsSyntheticMedia": bool(ai_used),
}
slot_to_hour = {"morning": 10, "noon": 13, "afternoon": 16, "evening": 19, "night": 22}
if slot in slot_to_hour:
london = ZoneInfo("Europe/London")
now_london = datetime.now(london)
publish_local = now_london.replace(hour=slot_to_hour[slot], minute=0, second=0, microsecond=0)
if publish_local <= now_london + timedelta(minutes=15):
publish_local += timedelta(days=1)
status_body["publishAt"] = publish_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
request = youtube.videos().insert(
part="snippet,status",
body={
"snippet": {
"title": video_title,
"description": description,
"tags": safe_tags,
"categoryId": "23",
"defaultLanguage": "en-GB",
},
"status": status_body,
},
media_body=MediaFileUpload(str(out / "final-video.mp4"), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True),
)
response = None
while response is None:
status, response = request.next_chunk()
if status:
print(f"Upload progress: {int(status.progress() * 100)}%")
video_id = response["id"]
print("UPLOADED: youtube.com" + video_id + "/edit")
try:
youtube.thumbnails().set(
videoId=video_id,
media_body=MediaFileUpload(str(out / "thumbnail.jpg"), mimetype="image/jpeg"),
).execute()
print("Thumbnail uploaded.")
except Exception as exc:
print(f"WARNING: Thumbnail upload failed: {exc}")
if topic and topic.casefold() not in {str(v).casefold() for v in previous_topics}:
previous_topics.append(topic)
history_path.write_text(json.dumps({"topics": previous_topics[-500:]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@github.com"], check=True)
subprocess.run(["git", "add", "topic-history.json"], check=True)
if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 1:
subprocess.run(["git", "commit", "-m", "Track uploaded comedy topic"], check=True)
subprocess.run(["git", "push"], check=False)
