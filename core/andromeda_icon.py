"""Andromeda Galaxy (M31) icon synchronization for Desktop (.ico/Tray/Web) and Mobile PWA (192x192 / 512x512).

Reads `andromeda_icon.png` at the project root if present; otherwise generates a high-DPI supersampled
Andromeda Galaxy PNG + vector SVG fallback and synchronizes all desktop & mobile icon assets.
"""

from __future__ import annotations

import base64
import io
import math
import random
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ANDROMEDA_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <radialGradient id="bgSpace" cx="50%" cy="48%" r="72%">
      <stop offset="0%" stop-color="#131b42"/>
      <stop offset="55%" stop-color="#090d24"/>
      <stop offset="100%" stop-color="#040611"/>
    </radialGradient>
    <radialGradient id="nebulaHalo" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#a855f7" stop-opacity="0.55"/>
      <stop offset="45%" stop-color="#38bdf8" stop-opacity="0.32"/>
      <stop offset="80%" stop-color="#4338ca" stop-opacity="0.12"/>
      <stop offset="100%" stop-color="#040611" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="galacticCore" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="28%" stop-color="#fef08a"/>
      <stop offset="62%" stop-color="#f472b6" stop-opacity="0.72"/>
      <stop offset="100%" stop-color="#6366f1" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="armCyan" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.9"/>
      <stop offset="50%" stop-color="#c084fc" stop-opacity="0.82"/>
      <stop offset="100%" stop-color="#ec4899" stop-opacity="0.2"/>
    </linearGradient>
    <linearGradient id="borderGlow" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.55"/>
      <stop offset="50%" stop-color="#8b5cf6" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="#ec4899" stop-opacity="0.55"/>
    </linearGradient>
  </defs>
  <rect x="12" y="12" width="488" height="488" rx="108" fill="url(#bgSpace)" stroke="url(#borderGlow)" stroke-width="6"/>
  <g transform="translate(256 256) rotate(-32)">
    <ellipse cx="0" cy="0" rx="220" ry="92" fill="url(#nebulaHalo)"/>
    <ellipse cx="0" cy="0" rx="184" ry="70" fill="none" stroke="url(#armCyan)" stroke-width="16" stroke-dasharray="290 90" opacity="0.78"/>
    <ellipse cx="0" cy="0" rx="142" ry="52" fill="none" stroke="#60a5fa" stroke-width="12" stroke-dasharray="220 70" opacity="0.86"/>
    <ellipse cx="0" cy="0" rx="102" ry="37" fill="none" stroke="#e879f9" stroke-width="10" opacity="0.82"/>
    <ellipse cx="0" cy="0" rx="88" ry="38" fill="url(#galacticCore)"/>
    <ellipse cx="0" cy="0" rx="34" ry="18" fill="#ffffff" opacity="0.96"/>
  </g>
  <circle cx="118" cy="116" r="14" fill="url(#galacticCore)" opacity="0.75"/>
  <circle cx="392" cy="112" r="3" fill="#e0f2fe" opacity="0.9"/>
  <circle cx="96" cy="368" r="2.6" fill="#fae8ff" opacity="0.85"/>
  <circle cx="408" cy="382" r="3.4" fill="#bae6fd" opacity="0.9"/>
  <circle cx="152" cy="418" r="2" fill="#ffffff" opacity="0.75"/>
  <circle cx="348" cy="88" r="2.2" fill="#fde68a" opacity="0.8"/>
</svg>
"""

ICO_SIZES: tuple[tuple[int, int], ...] = (
    (16, 16),
    (24, 24),
    (32, 32),
    (48, 48),
    (64, 64),
    (128, 128),
    (256, 256),
)


def render_fallback_andromeda_png(size: int = 512) -> Image.Image:
    """Render a high-DPI supersampled Andromeda Galaxy (M31) RGBA icon completely in memory."""
    ss = 1024  # 2x supersampling canvas for silky anti-aliased spiral arms
    cx, cy = ss / 2.0, ss / 2.0
    tilt = math.radians(-32.0)
    cos_t, sin_t = math.cos(tilt), math.sin(tilt)
    rng = random.Random(31031)

    def _proj(gx: float, gy: float) -> tuple[float, float]:
        # Project galactic-plane coordinates onto inclined ellipse (-32 deg, 0.41 minor/major ratio)
        y_flat = gy * 0.41
        sx = cx + gx * cos_t - y_flat * sin_t
        sy = cy + gx * sin_t + y_flat * cos_t
        return sx, sy

    # 1. Deep cosmic space base
    base = Image.new("RGBA", (ss, ss), (5, 8, 22, 255))
    bg_draw = ImageDraw.Draw(base)
    for step in range(28, 0, -1):
        frac = step / 28.0
        r = int(ss * 0.68 * frac)
        col = (
            int(6 + (24 - 6) * (1.0 - frac)),
            int(9 + (31 - 9) * (1.0 - frac)),
            int(24 + (74 - 24) * (1.0 - frac)),
            255,
        )
        bg_draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)

    # 2. Soft galactic nebula halo & outer disc glow
    nebula = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    neb_draw = ImageDraw.Draw(nebula)
    halo_specs = [
        (430, (79, 70, 229, 72)),
        (360, (56, 189, 248, 86)),
        (290, (168, 85, 247, 108)),
        (215, (236, 72, 153, 118)),
        (145, (253, 224, 71, 145)),
    ]
    for rad, rgba in halo_specs:
        pts = [_proj(rad * math.cos(math.radians(a)), rad * math.sin(math.radians(a))) for a in range(0, 360, 6)]
        neb_draw.polygon(pts, fill=rgba)
    nebula = nebula.filter(ImageFilter.GaussianBlur(radius=42))
    base = Image.alpha_composite(base, nebula)

    # 3. Logarithmic spiral arms & luminous star-forming ribbons
    arms_glow = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    arms_sharp = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    ag_draw = ImageDraw.Draw(arms_glow)
    as_draw = ImageDraw.Draw(arms_sharp)

    arm_palettes = [
        ((56, 189, 248), (129, 140, 248)),   # Electric cyan -> indigo
        ((192, 132, 252), (244, 114, 182)),  # Violet -> rose magenta
        ((96, 165, 250), (167, 139, 250)),   # Azure -> lavender
        ((251, 191, 36), (244, 114, 182)),   # Warm gold -> pink inner arm
    ]

    for arm_idx in range(4):
        base_angle = arm_idx * (math.pi / 2.0)
        c_start, c_end = arm_palettes[arm_idx]
        steps = 220
        for i in range(steps):
            t = i / float(steps)
            theta = base_angle + t * 2.55 * math.pi
            radius = 28.0 + (t ** 1.12) * 415.0
            spread = 8.0 + t * 26.0
            jx = rng.gauss(0.0, spread * 0.45)
            jy = rng.gauss(0.0, spread * 0.45)
            gx = radius * math.cos(theta) + jx
            gy = radius * math.sin(theta) + jy
            px, py = _proj(gx, gy)

            mix = t
            cr = int(c_start[0] * (1 - mix) + c_end[0] * mix)
            cg = int(c_start[1] * (1 - mix) + c_end[1] * mix)
            cb = int(c_start[2] * (1 - mix) + c_end[2] * mix)
            alpha_glow = int(175 * (1.0 - 0.62 * t))
            blob_r = max(4.0, (1.0 - 0.55 * t) * 20.0)
            ag_draw.ellipse((px - blob_r, py - blob_r, px + blob_r, py + blob_r), fill=(cr, cg, cb, alpha_glow))

            if i % 2 == 0:
                star_r = rng.uniform(1.6, 4.4) * (1.15 - 0.5 * t)
                sx_j, sy_j = _proj(gx + rng.uniform(-10, 10), gy + rng.uniform(-10, 10))
                as_draw.ellipse(
                    (sx_j - star_r, sy_j - star_r, sx_j + star_r, sy_j + star_r),
                    fill=(min(255, cr + 55), min(255, cg + 55), min(255, cb + 55), int(230 * (1.0 - 0.45 * t))),
                )

    arms_glow = arms_glow.filter(ImageFilter.GaussianBlur(radius=14))
    arms_sharp = arms_sharp.filter(ImageFilter.GaussianBlur(radius=1.2))
    base = Image.alpha_composite(base, arms_glow)
    base = Image.alpha_composite(base, arms_sharp)

    # 4. Radiant golden-white Andromeda galactic core + M110 companion galaxy
    core = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    c_draw = ImageDraw.Draw(core)
    for rad, col in (
        (135, (251, 146, 60, 110)),
        (92, (254, 240, 138, 180)),
        (58, (255, 251, 235, 235)),
        (30, (255, 255, 255, 255)),
    ):
        pts = [_proj(rad * math.cos(math.radians(a)), rad * 1.15 * math.sin(math.radians(a))) for a in range(0, 360, 8)]
        c_draw.polygon(pts, fill=col)

    # Companion satellite galaxy M110 (upper-left cosmic glow)
    m110_x, m110_y = ss * 0.23, ss * 0.24
    c_draw.ellipse((m110_x - 34, m110_y - 22, m110_x + 34, m110_y + 22), fill=(186, 230, 253, 145))
    c_draw.ellipse((m110_x - 14, m110_y - 10, m110_x + 14, m110_y + 10), fill=(255, 255, 255, 230))
    core_blur = core.filter(ImageFilter.GaussianBlur(radius=16))
    base = Image.alpha_composite(base, core_blur)

    # Crisp central nucleus pinpoint
    pin = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    p_draw = ImageDraw.Draw(pin)
    p_draw.ellipse((cx - 24, cy - 15, cx + 24, cy + 15), fill=(255, 255, 255, 248))

    # 5. Background cosmic starfield
    for _ in range(95):
        sx = rng.uniform(54, ss - 54)
        sy = rng.uniform(54, ss - 54)
        sr = rng.choice([1.4, 1.8, 2.3, 3.0, 4.2])
        tint = rng.choice([(255, 255, 255), (186, 230, 253), (245, 208, 254), (254, 243, 199)])
        alpha = rng.randint(145, 245)
        p_draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(*tint, alpha))
        if sr >= 3.8:
            # Subtle 4-point star sparkle on bright foreground stars
            p_draw.line((sx - sr * 3.2, sy, sx + sr * 3.2, sy), fill=(*tint, 170), width=2)
            p_draw.line((sx, sy - sr * 3.2, sx, sy + sr * 3.2), fill=(*tint, 170), width=2)

    base = Image.alpha_composite(base, pin)

    # 6. Rounded-square modern icon mask + subtle luminous border
    mask = Image.new("L", (ss, ss), 0)
    m_draw = ImageDraw.Draw(mask)
    pad = 20
    radius = 216
    m_draw.rounded_rectangle((pad, pad, ss - pad, ss - pad), radius=radius, fill=255)

    out = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    r_ch, g_ch, b_ch, a_ch = base.split()
    out = Image.merge("RGBA", (r_ch, g_ch, b_ch, ImageChops.multiply(a_ch, mask)))

    b_draw = ImageDraw.Draw(out)
    b_draw.rounded_rectangle(
        (pad, pad, ss - pad, ss - pad),
        radius=radius,
        outline=(99, 179, 237, 130),
        width=8,
    )

    if size != ss:
        return out.resize((size, size), Image.Resampling.LANCZOS)
    return out


def _apply_rounded_squircle_mask(img: Image.Image, radius_ratio: float = 0.215) -> Image.Image:
    """Apply smooth rounded-square alpha mask matching the uploaded Andromeda icon border."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    radius = max(4, int(round(min(w, h) * radius_ratio)))
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    r_ch, g_ch, b_ch, a_ch = rgba.split()
    return Image.merge("RGBA", (r_ch, g_ch, b_ch, ImageChops.multiply(a_ch, mask)))


def _prepare_master_from_source(src_path: Path, target_size: int = 512) -> Image.Image:
    """Load user-provided `andromeda_icon.png` and normalize to square RGBA `target_size x target_size`."""
    with Image.open(src_path) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
        if w != h:
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            rgba = rgba.crop((left, top, left + side, top + side))
        resized = rgba.resize((target_size, target_size), Image.Resampling.LANCZOS)
        return _apply_rounded_squircle_mask(resized)


def _embed_png_as_svg(png_img: Image.Image, size: int = 192) -> str:
    """Embed the exact raster icon inside a clean SVG wrapper so SVG references match 100%."""
    buf = io.BytesIO()
    png_img.resize((size, size), Image.Resampling.LANCZOS).save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}">'
        f'<image href="data:image/png;base64,{b64}" width="{size}" height="{size}" />'
        "</svg>\n"
    )


def sync_andromeda_icons(
    project_dir: Path | None = None,
    *,
    only_if_needed: bool = False,
    write_mobile_icons: bool = True,
) -> dict[str, Any]:
    """Generate & synchronize Andromeda icons across Desktop (.ico/PNG/SVG) and Mobile PWA (192/512)."""
    proj = (project_dir or Path(__file__).resolve().parent.parent).resolve()
    assets_dir = proj / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    root_png = proj / "andromeda_icon.png"
    ico_out = assets_dir / "icon.ico"
    png_out = assets_dir / "icon.png"
    png_192_out = assets_dir / "icon-192.png"
    png_512_out = assets_dir / "icon-512.png"
    apple_out = assets_dir / "apple-touch-icon.png"
    svg_out = assets_dir / "icon.svg"

    mobile_icons_dir = proj / "mobile" / "icons"
    mob_192 = mobile_icons_dir / "icon-192.png"
    mob_512 = mobile_icons_dir / "icon-512.png"
    mob_apple = mobile_icons_dir / "apple-touch-icon.png"

    if only_if_needed and ico_out.exists() and png_out.exists() and apple_out.exists():
        if not root_png.exists() or ico_out.stat().st_mtime >= root_png.stat().st_mtime:
            if not write_mobile_icons or (mob_192.exists() and mob_512.exists() and mob_apple.exists()):
                return {
                    "ok": True,
                    "skipped": True,
                    "source": "andromeda_icon.png" if root_png.exists() else "andromeda_fallback",
                    "icon_ico": str(ico_out),
                    "icon_png": str(png_out),
                }

    used_source = "andromeda_fallback"
    opaque_source: Image.Image | None = None
    if root_png.exists() and root_png.stat().st_size > 0:
        try:
            with Image.open(root_png) as src_im:
                sq = src_im.convert("RGBA")
                w, h = sq.size
                if w != h:
                    side = min(w, h)
                    sq = sq.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
                opaque_source = sq.resize((512, 512), Image.Resampling.LANCZOS)
            master = _apply_rounded_squircle_mask(opaque_source)
            used_source = "andromeda_icon.png"
        except Exception:
            master = render_fallback_andromeda_png(size=512)
    else:
        master = render_fallback_andromeda_png(size=512)

    img_192 = master.resize((192, 192), Image.Resampling.LANCZOS)
    svg_out.write_text(
        _embed_png_as_svg(master, size=192) if used_source == "andromeda_icon.png" else ANDROMEDA_SVG,
        encoding="utf-8",
    )
    master.save(png_out, format="PNG", optimize=True)
    master.save(png_512_out, format="PNG", optimize=True)
    img_192.save(png_192_out, format="PNG", optimize=True)

    # Opaque 180x180 RGB apple-touch-icon for iPhone home screen (iOS fills transparent areas with black)
    apple_base = Image.new("RGB", (512, 512), (11, 15, 23))
    if opaque_source is not None:
        apple_base.paste(opaque_source.convert("RGB"), (0, 0))
    else:
        apple_base.paste(master.convert("RGB"), (0, 0))
    img_apple = apple_base.resize((180, 180), Image.Resampling.LANCZOS)
    img_apple.save(apple_out, format="PNG", optimize=True)

    # Save multi-resolution Windows .ico (16..256) for Desktop Shortcut, Taskbar & pywebview Titlebar
    master.save(ico_out, format="ICO", sizes=list(ICO_SIZES))

    written_mobile: list[str] = []
    if write_mobile_icons:
        mobile_icons_dir.mkdir(parents=True, exist_ok=True)
        img_192.save(mob_192, format="PNG", optimize=True)
        master.save(mob_512, format="PNG", optimize=True)
        img_apple.save(mob_apple, format="PNG", optimize=True)
        written_mobile = [str(mob_192), str(mob_512), str(mob_apple)]

    return {
        "ok": True,
        "skipped": False,
        "source": used_source,
        "icon_ico": str(ico_out),
        "icon_png": str(png_out),
        "icon_svg": str(svg_out),
        "icon_192": str(png_192_out),
        "icon_512": str(png_512_out),
        "apple_touch_icon": str(apple_out),
        "mobile_icons": written_mobile,
    }


if __name__ == "__main__":
    info = sync_andromeda_icons()
    print(f"SYNCED_ANDROMEDA_ICONS: {info}")
