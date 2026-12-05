"""Realistic Vietnamese mock data generators for end-to-end verification."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def get_mock_onboarding_bundle() -> dict:
    """Mock initial 'Mục tiêu hiện tại' configuration."""
    return {
        "goals": [
            {
                "title": "Ôn thi Giải tích cuối kỳ",
                "description": "Làm đề cương và luyện giải tích phân, chuỗi số",
                "priority": 5,
                "keywords": "giải tích, toán, đề cương, tích phân",
            },
            {
                "title": "Hoàn thành đồ án Python",
                "description": "Code API và viết báo cáo đồ án",
                "priority": 4,
                "keywords": "python, đồ án, báo cáo, code",
            },
        ],
        "fixed_routines": [
            {"title": "Ngủ đêm", "start_time": "23:00", "end_time": "06:30", "days_of_week": "daily", "category": "sleep"},
            {"title": "Nghỉ ăn trưa", "start_time": "12:00", "end_time": "13:00", "days_of_week": "daily", "category": "meal"},
            {"title": "Chạy bộ thể dục", "start_time": "17:30", "end_time": "18:15", "days_of_week": "daily", "category": "health"},
        ],
        "free_time_activities": [
            {
                "title": "Giải 5 bài tập Giải tích trọng tâm",
                "goal_title": "Ôn thi Giải tích cuối kỳ",
                "est_minutes": 45,
                "priority": 5,
            },
            {
                "title": "Viết unit test cho đồ án Python",
                "goal_title": "Hoàn thành đồ án Python",
                "est_minutes": 30,
                "priority": 4,
            },
        ],
        "replace_existing": True,
    }


def get_mock_portal_html(target_date: str | None = None) -> str:
    """Mock student portal HTML containing schedule & exam tables."""
    d_str = target_date or date.today().isoformat()
    next_d = (date.fromisoformat(d_str) + timedelta(days=1)).strftime("%d/%m/%Y")
    d_vn = date.fromisoformat(d_str).strftime("%d/%m/%Y")
    return f"""
    <html>
      <head><title>Cổng thông tin Sinh viên - Lịch học & Lịch thi</title></head>
      <body>
        <h2>Lịch học và Lịch thi chính thức</h2>
        <table>
          <tr>
            <th>Môn học</th>
            <th>Ngày</th>
            <th>Giờ</th>
            <th>Phòng thi</th>
          </tr>
          <tr>
            <td>Giải tích 2 (Lịch thi cuối kỳ)</td>
            <td>{next_d}</td>
            <td>08:00 - 10:00</td>
            <td>Phòng B204</td>
          </tr>
          <tr>
            <td>Thực hành Lập trình Python (Lịch học)</td>
            <td>{d_vn}</td>
            <td>09:00 - 11:00</td>
            <td>Phòng Lab-3</td>
          </tr>
        </table>
      </body>
    </html>
    """


def create_mock_capture_image(dest_path: Path, lines: list[str]) -> Path:
    """Create a high-contrast synthetic screenshot PNG for offline OCR testing."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (920, 340), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 28)
    except Exception:
        font = ImageFont.load_default()

    y = 32
    for ln in lines:
        draw.text((32, y), ln, fill=(15, 23, 42), font=font)
        y += 54
    img.save(dest_path, format="PNG")
    return dest_path
