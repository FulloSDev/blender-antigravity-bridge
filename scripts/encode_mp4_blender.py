"""Encode composited 1920x1080 PNG sequence into H.264 MP4 using Blender 5.1 VSE."""

from __future__ import annotations

from pathlib import Path
import bpy

ROOT = Path(__file__).resolve().parent.parent / "store_assets"
FRAMES_DIR = ROOT / "_tmp_video_frames"
OUT_MP4 = ROOT / "FoS_Bridge_Demo_1080p.mp4"

frames = sorted(FRAMES_DIR.glob("frame_*.png"))
assert frames, f"No frames found in {FRAMES_DIR}"

scene = bpy.context.scene
scene.render.resolution_x = 1920
scene.render.resolution_y = 1080
scene.render.resolution_percentage = 100
scene.render.fps = 24
scene.frame_start = 1
scene.frame_end = len(frames)

# Configure H.264 MP4 output (Blender 5.x media_type + ffmpeg)
img = scene.render.image_settings
if hasattr(img, "media_type"):
    img.media_type = "VIDEO"
else:
    img.file_format = "FFMPEG"

scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"
scene.render.ffmpeg.constant_rate_factor = "HIGH"
scene.render.ffmpeg.ffmpeg_preset = "GOOD"
scene.render.ffmpeg.gopsize = 12
scene.render.filepath = str(OUT_MP4)

# Use Standard color transform so composited sRGB UI colors stay 100% faithful
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.view_settings.exposure = 0.0

# Create VSE image sequence strip (avoid `or` because empty bpy collection is falsy)
scene.sequence_editor_create()
seq_editor = scene.sequence_editor
strips = seq_editor.strips if hasattr(seq_editor, "strips") else seq_editor.sequences

strip = strips.new_image(
    name="PromoFrames",
    filepath=str(frames[0]),
    channel=1,
    frame_start=1,
)
for frame_path in frames[1:]:
    strip.elements.append(frame_path.name)

bpy.ops.render.render(animation=True)
print(f"ENCODED MP4: {OUT_MP4} ({OUT_MP4.stat().st_size} bytes)")
