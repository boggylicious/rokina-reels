"""Minimalist gradient vignette + tracked typography overlay renderer (1080x1920)."""

from __future__ import annotations

import io
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


WIDTH = 1080
HEIGHT = 1920

_USER_FONTS = Path.home() / "Library" / "Fonts"

FONT_CANDIDATES = {
    "semibold": [
        "/usr/share/fonts/julietaula-montserrat-fonts/Montserrat-SemiBold.otf",
        "/usr/share/fonts/open-sans/OpenSans-Semibold.ttf",
        "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
        "/usr/share/fonts/google-droid-sans-fonts/DroidSans-Bold.ttf",
        str(_USER_FONTS / "Montserrat-SemiBold.ttf"),
        str(_USER_FONTS / "Montserrat-SemiBold.otf"),
        "/Library/Fonts/Montserrat-SemiBold.ttf",
        "/Library/Fonts/Montserrat-SemiBold.otf",
        str(_USER_FONTS / "Montserrat-Bold.ttf"),
        "/Library/Fonts/Montserrat-Bold.otf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ],
    "bold": [
        "/usr/share/fonts/julietaula-montserrat-fonts/Montserrat-Bold.otf",
        "/usr/share/fonts/open-sans/OpenSans-Bold.ttf",
        "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
        str(_USER_FONTS / "Montserrat-Bold.ttf"),
        str(_USER_FONTS / "Montserrat-Bold.otf"),
        "/Library/Fonts/Montserrat-Bold.ttf",
        "/Library/Fonts/Montserrat-Bold.otf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ],
    "medium": [
        "/usr/share/fonts/julietaula-montserrat-fonts/Montserrat-Medium.otf",
        "/usr/share/fonts/open-sans/OpenSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
        str(_USER_FONTS / "Montserrat-Medium.ttf"),
        str(_USER_FONTS / "Montserrat-Medium.otf"),
        "/Library/Fonts/Montserrat-Medium.ttf",
        "/Library/Fonts/Montserrat-Medium.otf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ],
    "regular": [
        "/usr/share/fonts/julietaula-montserrat-fonts/Montserrat-Regular.otf",
        "/usr/share/fonts/open-sans/OpenSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
        str(_USER_FONTS / "Montserrat-Regular.ttf"),
        str(_USER_FONTS / "Montserrat-Regular.otf"),
        "/Library/Fonts/Montserrat-Regular.ttf",
        "/Library/Fonts/Montserrat-Regular.otf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ],
}


@dataclass
class ExtraTextConfig:
    text: str = ""
    start_sec: float = 0.0
    end_sec: float = 0.0
    y_pct: float = 50.0  # % from top (10..88)
    font_size: int = 42
    letter_spacing: int = 8


@dataclass
class OverlayConfig:
    top_text: str = "ROKINA MUSIC"
    top_font_size: int = 38
    top_letter_spacing: int = 12
    top_margin_pct: float = 12.0  # % from top
    bottom_text: str = "FULL 1H MIX ON YOUTUBE"
    bottom_font_size: int = 32
    bottom_letter_spacing: int = 6
    bottom_margin_pct: float = 22.0  # % from bottom
    append_session_title: bool = False
    session_title_font_size: int = 24
    vignette_strength: float = 0.65  # 0.0 to 1.0
    uppercase: bool = True


def _load_font(weight: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES.get(weight, FONT_CANDIDATES["semibold"]):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def clean_session_title(audio_filename: str) -> str:
    """Turn 'Afro_House_Sunset_Mix_01.mp3' into 'Afro House Sunset Mix 01'."""
    stem = Path(audio_filename).stem
    cleaned = re.sub(r"[_\-]+", " ", stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _measure_tracked_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    letter_spacing: int,
) -> tuple[int, int]:
    if not text:
        return 0, 0
    total_w = 0
    max_h = 0
    for idx, ch in enumerate(text):
        bbox = draw.textbbox((0, 0), ch, font=font)
        ch_w = bbox[2] - bbox[0]
        ch_h = bbox[3] - bbox[1]
        # Fallback advance for spaces
        if ch == " ":
            sp_bbox = draw.textbbox((0, 0), "a a", font=font)
            a_bbox = draw.textbbox((0, 0), "a", font=font)
            ch_w = max(8, (sp_bbox[2] - sp_bbox[0]) - 2 * (a_bbox[2] - a_bbox[0]))
        total_w += ch_w
        if idx < len(text) - 1:
            total_w += letter_spacing
        max_h = max(max_h, ch_h)
    return total_w, max_h


def _draw_tracked_centered(
    layer: Image.Image,
    text: str,
    y_center: int,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    letter_spacing: int,
    fill: tuple[int, int, int, int] = (255, 255, 255, 245),
    shadow_alpha: int = 135,
) -> int:
    """Draw horizontally centered text with custom letter spacing and soft drop shadow."""
    if not text:
        return 0

    draw = ImageDraw.Draw(layer)
    total_w, text_h = _measure_tracked_text(draw, text, font, letter_spacing)
    start_x = (WIDTH - total_w) // 2

    # Measure vertical baseline offset using a representative string
    ref_bbox = draw.textbbox((0, 0), "Ag", font=font)
    ref_h = ref_bbox[3] - ref_bbox[1]
    y_top = int(y_center - ref_h / 2 - ref_bbox[1])

    # Render soft shadow on a separate layer for ultra-clean readability
    if shadow_alpha > 0:
        shadow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(shadow_layer)
        cx = start_x
        for ch in text:
            bbox = s_draw.textbbox((0, 0), ch, font=font)
            ch_w = bbox[2] - bbox[0]
            if ch == " ":
                sp_bbox = s_draw.textbbox((0, 0), "a a", font=font)
                a_bbox = s_draw.textbbox((0, 0), "a", font=font)
                ch_w = max(8, (sp_bbox[2] - sp_bbox[0]) - 2 * (a_bbox[2] - a_bbox[0]))
            else:
                s_draw.text((cx - bbox[0], y_top + 3), ch, font=font, fill=(0, 0, 0, shadow_alpha))
            cx += ch_w + letter_spacing
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6))
        layer.alpha_composite(shadow_layer)

    # Render crisp foreground glyphs
    draw = ImageDraw.Draw(layer)
    cx = start_x
    for ch in text:
        bbox = draw.textbbox((0, 0), ch, font=font)
        ch_w = bbox[2] - bbox[0]
        if ch == " ":
            sp_bbox = draw.textbbox((0, 0), "a a", font=font)
            a_bbox = draw.textbbox((0, 0), "a", font=font)
            ch_w = max(8, (sp_bbox[2] - sp_bbox[0]) - 2 * (a_bbox[2] - a_bbox[0]))
        else:
            draw.text((cx - bbox[0], y_top), ch, font=font, fill=fill)
        cx += ch_w + letter_spacing

    return ref_h


def _wrap_tracked_text(
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    letter_spacing: int,
    max_width: int = 860,
) -> list[str]:
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        w, _ = _measure_tracked_text(dummy, candidate, font, letter_spacing)
        if w <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines[:3]  # Keep clean minimalist max 3 lines


def _create_vignette_layer(strength: float) -> Image.Image:
    """Create smooth top & bottom dark gradient vignette (1080x1920 RGBA)."""
    strength = float(np.clip(strength, 0.0, 1.0))
    alpha = np.zeros((HEIGHT, 1), dtype=np.float32)

    # Top gradient: 0 -> 540px (~28% height)
    top_h = 540
    t_top = np.linspace(1.0, 0.0, top_h, dtype=np.float32)
    # Smooth ease-out curve
    alpha[:top_h, 0] = np.maximum(alpha[:top_h, 0], (t_top ** 1.7) * (175.0 * strength))

    # Bottom gradient: bottom 760px (~40% height)
    bot_h = 760
    t_bot = np.linspace(0.0, 1.0, bot_h, dtype=np.float32)
    alpha[HEIGHT - bot_h :, 0] = np.maximum(
        alpha[HEIGHT - bot_h :, 0], (t_bot ** 1.65) * (205.0 * strength)
    )

    alpha_u8 = np.clip(alpha, 0, 255).astype(np.uint8)
    alpha_2d = np.repeat(alpha_u8, WIDTH, axis=1)

    rgba = np.zeros((HEIGHT, WIDTH, 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha_2d
    return Image.fromarray(rgba, mode="RGBA")


def render_vignette_image(config: OverlayConfig) -> Image.Image:
    """Render only the 1080x1920 RGBA top/bottom dark gradient vignette."""
    return _create_vignette_layer(config.vignette_strength)


def render_text_layers(
    config: OverlayConfig,
    session_title: Optional[str] = None,
) -> tuple[Image.Image, Image.Image]:
    """Render separate transparent 1080x1920 RGBA layers for top watermark and bottom CTA."""
    top_canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    bot_canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))

    # 1. Top Watermark (~12% from top)
    top_str = (config.top_text or "").strip()
    if top_str:
        if config.uppercase:
            top_str = top_str.upper()
        top_font = _load_font("semibold", config.top_font_size)
        top_y = int(HEIGHT * (config.top_margin_pct / 100.0))
        lines = _wrap_tracked_text(top_str, top_font, config.top_letter_spacing, max_width=880)
        line_gap = int(config.top_font_size * 1.45)
        start_y = top_y - int(((len(lines) - 1) * line_gap) / 2)
        for i, line in enumerate(lines):
            _draw_tracked_centered(
                top_canvas,
                line,
                y_center=start_y + i * line_gap,
                font=top_font,
                letter_spacing=config.top_letter_spacing,
                fill=(255, 255, 255, 238),
                shadow_alpha=130,
            )

    # 2. Bottom CTA + Optional Session Title (~22% from bottom)
    bottom_str = (config.bottom_text or "").strip()
    title_str = ""
    if config.append_session_title and session_title:
        title_str = clean_session_title(session_title)

    if config.uppercase:
        bottom_str = bottom_str.upper()
        title_str = title_str.upper()

    bottom_y = int(HEIGHT * (1.0 - config.bottom_margin_pct / 100.0))

    if bottom_str:
        bot_font = _load_font("medium", config.bottom_font_size)
        bot_lines = _wrap_tracked_text(
            bottom_str, bot_font, config.bottom_letter_spacing, max_width=860
        )
        line_gap = int(config.bottom_font_size * 1.45)
        offset_up = int(config.session_title_font_size * 0.9) if title_str else 0
        start_y = bottom_y - offset_up - int(((len(bot_lines) - 1) * line_gap) / 2)
        last_y = start_y
        for i, line in enumerate(bot_lines):
            cy = start_y + i * line_gap
            _draw_tracked_centered(
                bot_canvas,
                line,
                y_center=cy,
                font=bot_font,
                letter_spacing=config.bottom_letter_spacing,
                fill=(255, 255, 255, 245),
                shadow_alpha=145,
            )
            last_y = cy
    else:
        last_y = bottom_y - int(config.session_title_font_size * 1.2)

    if title_str:
        title_font = _load_font("regular", config.session_title_font_size)
        title_spacing = max(2, config.bottom_letter_spacing // 2)
        title_lines = _wrap_tracked_text(title_str, title_font, title_spacing, max_width=820)
        t_gap = int(config.session_title_font_size * 1.4)
        base_y = last_y + int(config.bottom_font_size * 1.35)
        for i, line in enumerate(title_lines[:2]):
            _draw_tracked_centered(
                bot_canvas,
                line,
                y_center=base_y + i * t_gap,
                font=title_font,
                letter_spacing=title_spacing,
                fill=(235, 238, 245, 195),
                shadow_alpha=120,
            )

    return top_canvas, bot_canvas


def render_single_text_layer(
    item: ExtraTextConfig,
    uppercase: bool = True,
) -> Image.Image:
    """Render a single transparent 1080x1920 RGBA layer for an extra timed text cue."""
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    txt = (item.text or "").strip()
    if not txt:
        return canvas
    if uppercase:
        txt = txt.upper()

    font = _load_font("bold", max(16, min(96, int(item.font_size))))
    spacing = max(0, min(32, int(item.letter_spacing)))
    y_pct = max(8.0, min(90.0, float(item.y_pct)))
    center_y = int(HEIGHT * (y_pct / 100.0))

    lines = _wrap_tracked_text(txt, font, spacing, max_width=880)
    line_gap = int(item.font_size * 1.42)
    start_y = center_y - int(((len(lines) - 1) * line_gap) / 2)
    for i, line in enumerate(lines):
        _draw_tracked_centered(
            canvas,
            line,
            y_center=start_y + i * line_gap,
            font=font,
            letter_spacing=spacing,
            fill=(255, 255, 255, 248),
            shadow_alpha=155,
        )
    return canvas


def render_overlay_image(
    config: OverlayConfig,
    session_title: Optional[str] = None,
    extra_texts: Optional[list[ExtraTextConfig]] = None,
) -> Image.Image:
    """Render the complete 1080x1920 RGBA vignette + typography overlay."""
    canvas = render_vignette_image(config)
    top_layer, bot_layer = render_text_layers(config, session_title=session_title)
    canvas.alpha_composite(top_layer)
    canvas.alpha_composite(bot_layer)
    for item in extra_texts or []:
        if (item.text or "").strip():
            canvas.alpha_composite(render_single_text_layer(item, uppercase=config.uppercase))
    return canvas


def extract_video_frame(video_path: str | Path) -> Image.Image:
    """Extract a 1080x1920 cropped frame from a video clip using FFmpeg."""
    cmd = [
        "ffmpeg",
        "-v", "error",
        "-ss", "1.0",
        "-i", str(video_path),
        "-frames:v", "1",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
        "-f", "image2pipe",
        "-vcodec", "png",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        # Retry at t=0 for very short clips
        cmd[3] = "0.0"
        proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode == 0 and proc.stdout:
        return Image.open(io.BytesIO(proc.stdout)).convert("RGBA")
    return _create_fallback_background()


def _create_fallback_background() -> Image.Image:
    """Create a rich dark moody ambient background when no video clip is selected yet."""
    y = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
    x = np.linspace(0.0, 1.0, WIDTH, dtype=np.float32)[None, :]
    # Subtle warm-indigo atmospheric gradient
    glow1 = np.exp(-((x - 0.35) ** 2 + (y - 0.38) ** 2) / 0.14)
    glow2 = np.exp(-((x - 0.72) ** 2 + (y - 0.62) ** 2) / 0.18)

    r = np.clip(18 + glow1 * 92 + glow2 * 45, 0, 255).astype(np.uint8)
    g = np.clip(20 + glow1 * 48 + glow2 * 78, 0, 255).astype(np.uint8)
    b = np.clip(32 + glow1 * 110 + glow2 * 125, 0, 255).astype(np.uint8)
    a = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
    arr = np.stack([r, g, b, a], axis=-1)
    return Image.fromarray(arr, mode="RGBA")


def _draw_safe_zone_guides(img: Image.Image) -> Image.Image:
    """Draw non-destructive Shorts/Reels/TikTok UI safe-zone guides for preview only."""
    guide = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    d = ImageDraw.Draw(guide)
    line_color = (56, 189, 248, 130)
    fill_color = (56, 189, 248, 28)

    # Top status bar zone (~8%)
    d.rectangle([0, 0, WIDTH, 150], fill=fill_color)
    d.line([(0, 150), (WIDTH, 150)], fill=line_color, width=2)

    # Bottom Reels/Shorts caption & nav zone (~18%)
    d.rectangle([0, HEIGHT - 345, WIDTH, HEIGHT], fill=fill_color)
    d.line([(0, HEIGHT - 345), (WIDTH, HEIGHT - 345)], fill=line_color, width=2)

    # Right-side Like/Comment/Share buttons zone
    d.rectangle([WIDTH - 155, HEIGHT - 920, WIDTH, HEIGHT - 345], fill=fill_color)
    d.line([(WIDTH - 155, HEIGHT - 920), (WIDTH - 155, HEIGHT - 345)], fill=line_color, width=2)

    img.alpha_composite(guide)
    return img


def render_preview_jpeg(
    config: OverlayConfig,
    video_path: Optional[str | Path] = None,
    session_title: Optional[str] = None,
    show_safe_zones: bool = False,
    preview_width: int = 540,
    extra_texts: Optional[list[ExtraTextConfig]] = None,
) -> bytes:
    """Render a WYSIWYG live preview JPEG (scaled down to preview_width for fast UI updates)."""
    if video_path and Path(video_path).exists():
        bg = extract_video_frame(video_path)
    else:
        bg = _create_fallback_background()

    overlay = render_overlay_image(config, session_title=session_title, extra_texts=extra_texts)
    composed = Image.alpha_composite(bg, overlay)
    if show_safe_zones:
        composed = _draw_safe_zone_guides(composed)

    preview_height = int(round(preview_width * (HEIGHT / WIDTH)))
    resized = composed.convert("RGB").resize((preview_width, preview_height), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def render_preview_layers(
    config: OverlayConfig,
    video_path: Optional[str | Path] = None,
    session_title: Optional[str] = None,
    show_safe_zones: bool = False,
    preview_width: int = 540,
    extra_texts: Optional[list[ExtraTextConfig]] = None,
) -> dict:
    """Return base64 data URLs for background+vignette JPEG and separate top/bottom/extra text PNGs."""
    import base64

    if video_path and Path(video_path).exists():
        bg = extract_video_frame(video_path)
    else:
        bg = _create_fallback_background()

    vignette = render_vignette_image(config)
    bg_comp = Image.alpha_composite(bg, vignette)
    if show_safe_zones:
        bg_comp = _draw_safe_zone_guides(bg_comp)

    top_layer, bot_layer = render_text_layers(config, session_title=session_title)
    preview_height = int(round(preview_width * (HEIGHT / WIDTH)))
    size = (preview_width, preview_height)

    bg_buf = io.BytesIO()
    bg_comp.convert("RGB").resize(size, Image.Resampling.LANCZOS).save(bg_buf, format="JPEG", quality=86)

    top_buf = io.BytesIO()
    top_layer.resize(size, Image.Resampling.LANCZOS).save(top_buf, format="PNG")

    bot_buf = io.BytesIO()
    bot_layer.resize(size, Image.Resampling.LANCZOS).save(bot_buf, format="PNG")

    extras_out = []
    for item in extra_texts or []:
        if not (item.text or "").strip():
            continue
        ex_img = render_single_text_layer(item, uppercase=config.uppercase)
        ex_buf = io.BytesIO()
        ex_img.resize(size, Image.Resampling.LANCZOS).save(ex_buf, format="PNG")
        extras_out.append(
            {
                "img": "data:image/png;base64," + base64.b64encode(ex_buf.getvalue()).decode("ascii"),
                "start_sec": float(item.start_sec or 0.0),
                "end_sec": float(item.end_sec or 0.0),
            }
        )

    return {
        "bg": "data:image/jpeg;base64," + base64.b64encode(bg_buf.getvalue()).decode("ascii"),
        "top": "data:image/png;base64," + base64.b64encode(top_buf.getvalue()).decode("ascii"),
        "bot": "data:image/png;base64," + base64.b64encode(bot_buf.getvalue()).decode("ascii"),
        "extras": extras_out,
    }
