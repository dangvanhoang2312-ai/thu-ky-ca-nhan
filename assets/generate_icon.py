"""Generate futuristic minimalist geometric icon assets (PNG + multi-size ICO)."""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw


def draw_futuristic_icon(size: int = 512) -> Image.Image:
    """Render an abstract geometric cyan/indigo icon on obsidian background (no human figures)."""
    s = size
    cx = cy = s / 2.0
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded obsidian squircle
    pad = int(s * 0.045)
    radius = int(s * 0.22)
    draw.rounded_rectangle((pad, pad, s - pad, s - pad), radius=radius, fill=(11, 17, 32, 255), outline=(30, 41, 59, 255), width=max(2, s // 64))

    # Subtle radial glow layer
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    for r_factor, alpha in ((0.36, 20), (0.28, 28), (0.20, 38)):
        r = s * r_factor
        gdraw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(34, 211, 238, alpha))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Outer orbital circle
    r_outer = s * 0.32
    draw.ellipse(
        (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
        outline=(99, 102, 241, 150),
        width=max(2, s // 54),
    )

    # Tilted orbital ellipse drawn via sampled polygon for smooth rotation
    rx, ry = s * 0.36, s * 0.145
    angle = math.radians(-32)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    orbit_pts = []
    for deg in range(0, 365, 5):
        t = math.radians(deg)
        ox = rx * math.cos(t)
        oy = ry * math.sin(t)
        px = cx + ox * cos_a - oy * sin_a
        py = cy + ox * sin_a + oy * cos_a
        orbit_pts.append((px, py))
    draw.line(orbit_pts, fill=(34, 211, 238, 205), width=max(2, s // 62))

    # Central hexagonal geometric prism
    hex_r = s * 0.23
    hex_pts = []
    for i in range(6):
        ang = math.radians(i * 60 - 90)
        hex_pts.append((cx + hex_r * math.cos(ang), cy + hex_r * math.sin(ang)))
    draw.polygon(hex_pts, fill=(30, 58, 138, 135), outline=(56, 189, 248, 255), width=max(2, s // 48))

    # Inner prism facet lines (cube projection)
    draw.line([hex_pts[5], (cx, cy), hex_pts[1]], fill=(165, 243, 252, 220), width=max(2, s // 72))
    draw.line([(cx, cy), hex_pts[3]], fill=(165, 243, 252, 220), width=max(2, s // 72))

    # Photon core node
    core_r = s * 0.042
    draw.ellipse((cx - core_r, cy - core_r, cx + core_r, cy + core_r), fill=(224, 242, 254, 255))
    inner_r = s * 0.022
    draw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), fill=(34, 211, 238, 255))

    # Orbital satellite dot
    sat_t = math.radians(-35)
    sx = cx + (rx * math.cos(sat_t)) * cos_a - (ry * math.sin(sat_t)) * sin_a
    sy = cy + (rx * math.cos(sat_t)) * sin_a + (ry * math.sin(sat_t)) * cos_a
    sat_r = s * 0.026
    draw.ellipse((sx - sat_r, sy - sat_r, sx + sat_r, sy + sat_r), fill=(34, 211, 238, 255))

    return img


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    hi_res = draw_futuristic_icon(512)
    png_256 = hi_res.resize((256, 256), Image.Resampling.LANCZOS)
    png_256.save(out_dir / "icon.png", format="PNG")
    hi_res.save(
        out_dir / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Generated:", out_dir / "icon.png", "and", out_dir / "icon.ico")


if __name__ == "__main__":
    main()
