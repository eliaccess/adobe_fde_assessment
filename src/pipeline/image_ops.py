from __future__ import annotations

from io import BytesIO
import textwrap

from PIL import Image, ImageDraw, ImageFont, ImageOps

DEFAULT_RATIO_DIMENSIONS: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "9:16": (1024, 1792),
    "16:9": (1792, 1024),
}


def render_final_image(
    image_bytes: bytes,
    message: str,
    ratio: str,
    ratio_dimensions: dict[str, tuple[int, int]] | None = None,
) -> bytes:
    """Transforms source image to target ratio and overlays campaign message."""

    dimensions = ratio_dimensions or DEFAULT_RATIO_DIMENSIONS

    if ratio not in dimensions:
        raise ValueError(f"Unsupported ratio: {ratio}")

    target_width, target_height = dimensions[ratio]

    with Image.open(BytesIO(image_bytes)) as source_image:
        canvas = ImageOps.fit(source_image.convert("RGB"), (target_width, target_height), method=Image.Resampling.LANCZOS)

    draw = ImageDraw.Draw(canvas, "RGBA")

    font_size = max(36, int(target_width * 0.045))
    font = _load_font(font_size)
    max_text_width_px = int(target_width * 0.82)

    wrapped = _wrap_text(draw, message, font, max_text_width_px)

    text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=10)
    text_width = text_bbox[2] - text_bbox[0]
    text_height = text_bbox[3] - text_bbox[1]

    padding_x = int(target_width * 0.04)
    padding_y = int(target_height * 0.025)

    box_width = text_width + (padding_x * 2)
    box_height = text_height + (padding_y * 2)

    box_x = (target_width - box_width) // 2
    box_y = target_height - box_height - int(target_height * 0.06)

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_width, box_y + box_height],
        radius=18,
        fill=(0, 0, 0, 140),
    )

    text_x = box_x + padding_x
    text_y = box_y + padding_y
    draw.multiline_text((text_x, text_y), wrapped, fill=(255, 255, 255, 255), font=font, spacing=10, align="center")

    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()


def _wrap_text(draw: ImageDraw.ImageDraw, message: str, font: ImageFont.ImageFont, max_width: int) -> str:
    """Wraps text based on pixel width for stable rendering across ratios."""

    words = message.split()
    if not words:
        return ""

    current_line: list[str] = []
    lines: list[str] = []

    for word in words:
        trial = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), trial, font=font)
        trial_width = bbox[2] - bbox[0]

        if trial_width <= max_width or not current_line:
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]

    if current_line:
        lines.append(" ".join(current_line))

    if len(lines) > 4:
        truncated = " ".join(words)
        compact = textwrap.shorten(truncated, width=120, placeholder="...")
        return compact

    return "\n".join(lines)


def _load_font(size: int) -> ImageFont.ImageFont:
    """Loads a TrueType font when available, otherwise falls back to PIL default."""

    for candidate in ["DejaVuSans-Bold.ttf", "Arial.ttf"]:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()
