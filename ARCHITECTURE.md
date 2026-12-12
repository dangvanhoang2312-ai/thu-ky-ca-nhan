# ARCHITECTURE — Thư ký của Hoàng (Local-Only Personal Assistant)

## 1. Mục tiêu & Nguyên tắc Thiết kế
- **100% Local-Only & Zero External Exposure:**
  - Server web cục bộ (FastAPI + Uvicorn) **chỉ được phép bind `127.0.0.1`** (tuyệt đối không bind `0.0.0.0`, không mở cổng LAN/Internet).
  - Giao diện Web UI sử dụng tài nguyên tĩnh cục bộ (`web/`), **không phụ thuộc CDN bên ngoài**.
  - Toàn bộ dữ liệu (mục tiêu, lịch cố định, công việc, lịch thi/deadline, ghi chú, ảnh chụp tạm, cấu hình PIN) được lưu hoàn toàn cục bộ trong thư mục `data/` bằng **SQLite** (`data/assistant.db`) và thư mục ảnh tạm `data/captures/`.
- **Bảo mật truy cập cục bộ:**
  - Tùy chọn khóa ứng dụng bằng **mã PIN / mật khẩu cục bộ** (băm bằng `PBKDF2-HMAC-SHA256` + muối ngẫu nhiên 16-byte cho từng máy, phiên đăng nhập ký bằng `HMAC-SHA256` trong cookie `HttpOnly` + `SameSite=Strict`).
  - Middleware kiểm tra địa chỉ client (`127.0.0.1` / `::1`) trên mọi request.
- **Suy luận chỉ dựa trên "Mục tiêu hiện tại" (Strict Current-Goals Grounding):**
  - Mọi gợi ý tối ưu thời gian rảnh, sắp xếp thứ tự ưu tiên từ giọng nói, hay nhắc việc đều **chỉ đối chiếu** với các bản ghi đang kích hoạt (`is_active = 1`) trong bảng `goals`, `fixed_routines`, `free_time_activities` và dữ liệu mới người dùng vừa cung cấp. Không tự suy diễn từ dữ liệu cũ đã lưu trữ/vô hiệu hóa.
- **Kiến trúc Mô-đun (Modular / Plugin Architecture):**
  - `core/` chứa phần lõi ổn định (cấu hình, SQLite, bảo mật, hệ thống đăng ký module, FastAPI shell).
  - `modules/` chứa các tính năng độc lập kế thừa `BaseModule`. Để thêm tính năng mới, chỉ cần tạo gói mới trong `modules/` và đăng ký vào `modules/__init__.py` (`MODULES_REGISTRY`) mà không cần sửa lõi.

---

## 2. Cấu trúc Thư mục Dự án

```text
local-personal-assistant/
├── .agent/
│   ├── rules/project-rules.md  # Quy chuẩn bảo mật cục bộ, UI 1 cột 3 tab, ẩn scrollbar & Ctrl+Z
│   └── workflows/update.md     # Workflow /update 4 bước (Commit trước -> Sửa -> Kiểm thử -> Cập nhật ARCHITECTURE & Commit)
├── main.py                     # Điểm khởi chạy chính (Server 127.0.0.1 + cửa sổ Desktop pywebview 1050x700 + Tray + Hotkey)
├── launch_silent.vbs           # Script chạy ngầm pythonw.exe (0 cửa sổ CMD)
├── create_shortcuts.py         # Script tự tạo shortcut "Thư ký của Hoàng" ngoài Desktop & Start Menu gắn assets/icon.ico
├── ThuKyCuaHoang.lnk           # Shortcut Windows "Thư ký của Hoàng" gắn icon assets/icon.ico
├── Thư ký của Hoàng.lnk        # Shortcut Windows tên tiếng Việt gắn icon assets/icon.ico
├── requirements.txt            # Danh sách thư viện Python
├── ARCHITECTURE.md             # Tài liệu kiến trúc hệ thống (file này)
├── MOBILE_GUIDE.md             # Hướng dẫn 3 bước cài PWA lên iPhone/Android & tải file .apk (< 30 dòng)
├── README.md                   # Hướng dẫn khởi động nhanh & tích hợp Gemini/Antigravity
├── .github/
│   └── workflows/build-android-apk.yml # GitHub Actions tự động đóng gói Capacitor xuất file .apk Android miễn phí
├── .gitignore                  # Loại trừ venv, data/, __pycache__, logs, mobile/node_modules, mobile/www, mobile/android
├── assets/                     # Bộ biểu tượng Thiên hà Andromeda đồng bộ (SVG/PNG/ICO/192/512)
│   ├── icon.svg
│   ├── icon.png
│   ├── icon-192.png
│   ├── icon-512.png
│   └── icon.ico
├── core/
│   ├── __init__.py
│   ├── andromeda_icon.py       # Đọc andromeda_icon.png gốc (cắt từ ảnh Thiên hà Andromeda đính kèm) & đồng bộ .ico (16–256px), apple-touch-icon 180x180, 192/512 cho Desktop/Tray/Mobile
│   ├── config.py               # Cấu hình cục bộ 127.0.0.1, đường dẫn DB & ngày sinh ứng dụng
│   ├── database.py             # Quản lý SQLite, schema, migrations & kết nối an toàn
│   ├── preferences.py          # Quản lý bảng user_preferences, Backup/Restore JSON quan hệ & Auto-Backup xoay vòng 5 bản
│   ├── search.py               # Tìm kiếm toàn cục không dấu tiếng Việt (Global Search) xuyên 4 tab
│   ├── security.py             # Mã hóa PIN (PBKDF2), session token (HMAC), IP guard middleware
│   ├── startup.py              # Bật/tắt shortcut Startup của user (chạy ngầm --start-minimized, không cần Admin)
│   ├── plugin_manager.py       # BaseModule interface & ModuleRegistry
│   ├── win_icon.py             # Gắn AppUserModelID & icon.ico chuẩn Windows Taskbar/Window
│   └── server.py               # FastAPI app shell, gắn router từ các module, /api/system/startup & static web UI
├── modules/
│   ├── __init__.py             # Đăng ký danh sách module hoạt động (MODULES_REGISTRY)
│   ├── goals/                  # Module 1: Onboarding & Tab "Mục tiêu hiện tại"
│   │   ├── __init__.py
│   │   ├── service.py          # CRUD mục tiêu, khung giờ cố định, việc rảnh & phân tích giọng nói (/voice-update)
│   │   └── router.py           # API /api/goals/*
│   ├── scheduler/              # Module 2: Bộ lập lịch, Timeline, Next Action & Phát hiện xung đột
│   │   ├── __init__.py
│   │   ├── engine.py           # Thuật toán dựng timeline ngày, phát hiện trùng giờ, tối ưu khoảng trống
│   │   └── router.py           # API /api/scheduler/*
│   ├── voice/                  # Module 3: Voice-to-Plan (tiếng Việt)
│   │   ├── __init__.py
│   │   ├── parser.py           # Trích xuất đầu việc & ràng buộc thời gian tiếng Việt, đối chiếu mục tiêu
│   │   └── router.py           # API /api/voice/*
│   ├── capture/                # Module 4: Phân tích ảnh dán Ctrl+V (Gemini Vision / OCR) & Kho ghi chú
│   │   ├── __init__.py
│   │   ├── ocr_engine.py       # OCR cục bộ (RapidOCR / Windows OCR fallback) & bóc tách văn bản
│   │   ├── gemini_client.py    # Lưu API Key cục bộ (gitignored), 404 fallback & GeminiVisionAnalyzer
│   │   ├── analyzer.py         # Cơ chế tự suy luận ngữ cảnh, cô đặc ghi chú & fallback an toàn về local OCR
│   │   └── router.py           # API /api/capture/* (xóa ảnh tạm ngay lập tức) & /api/capture/gemini-config
│   ├── qa/                     # Module 5: Hỏi nhanh tra Google/Web (kèm ảnh, tự chẩn đoán lỗi) & phân loại bản chất
│   │   ├── __init__.py         # QAService, /api/qa/* (ask, ask-with-image, image) & QAModule
│   │   ├── search_client.py    # Google Search Grounding (Gemini + inlineData) + Direct Web Search + OCR fallback
│   │   ├── classifier.py       # Phân tích bản chất lĩnh vực (Gemini Semantic + Local Domain Ontology)
│   │   └── diagnostics.py      # Tự chẩn đoán nguyên nhân lỗi & bảng phương án khắc phục từng bước
│   ├── journal/                # Module 6: Lưu tiến trình hàng ngày, Hiệu suất Thực tế Ngày/Tuần/Tháng & Tổng kết cuối ngày
│   │   └── __init__.py         # JournalService, event hooks (activity_recorded), /api/journal/* & JournalModule
│   ├── finance/                # Module 9: Quản lý Tài chính cá nhân 100% SQLite (Ví, Tài sản, Cổ phiếu VN, Sổ Nợ, 3 giỏ chi & Ngân sách trần)
│   │   ├── __init__.py         # FinanceModule đăng ký vào MODULES_REGISTRY
│   │   ├── service.py          # FinanceService: NAV chuẩn, 3 giỏ chi, Sổ Nợ, Ngân sách trần 80%/100%, Undo snapshot
│   │   ├── stock_api.py        # Gọi API giá cổ phiếu VN công khai nhẹ qua urllib stdlib (fallback an toàn khi offline)
│   │   ├── parser.py           # Bóc tách giao dịch tài chính từ Mic/Chat tiếng Việt (tách câu ghép lịch trình + tài chính)
│   │   └── router.py           # API /api/finance/* (dashboard, accounts, transactions, debts, stocks/refresh, parse)
│   ├── proactive/              # Module 7: Trợ lý chủ động theo nhịp Flow động, Plan vs Actual, Idle Gap, Cảm xúc & Hỏi đáp cá nhân
│   │   ├── __init__.py         # ProactiveModule đăng ký vào MODULES_REGISTRY
│   │   ├── service.py          # Nhịp Flow động (0.5x khi học, 1.2x khi chơi), Idle/vắng mặt, đẩy việc lệch kế hoạch, nhắc tổng kết tối đa 2 lần
│   │   └── router.py           # API /api/proactive/* (poll, respond, toast-action 3 nút, resolve-gap, task-check, mood, ask-self)
│   ├── notifier/               # Module 8: System Tray & Windows Toast Notification (hỗ trợ nút tương tác in-process)
│   │   ├── __init__.py
│   │   ├── toast.py            # Gửi thông báo Windows Toast in-process (windows-toasts / WinRT on_activated, 0 mở trình duyệt)
│   │   ├── tray.py             # Biểu tượng System Tray (pystray) với menu nhanh
│   │   └── service.py          # Vòng lặp nền kiểm tra lịch, xử lý callback RAM -> SQLite & đồng bộ UI (/api/notifier/ui-sync)
│   ├── plans/                  # Module 11: Kế hoạch phân cấp (Năm -> Tháng -> Tuần -> Bước hành động) & liên thông 4 chiều (Ghi chú <-> Kế hoạch <-> Lịch trình <-> Hiệu suất)
│   │   ├── __init__.py         # PlansModule đăng ký vào MODULES_REGISTRY
│   │   ├── service.py          # PlanService: cây mục tiêu 4 cấp, % tiến độ đồng bộ 2 chiều với schedule_items, phát hiện ý định kế hoạch từ Ghi chú
│   │   └── router.py           # API /api/plans/* (tree, nodes, steps, push-schedule, from-note)
│   └── portal/                 # Module 10: Đồng bộ Portal 2 tầng (nút "Quét Portal đang mở" trên cửa sổ chính -> DOM+iframe -> Gemini Vision RAM, 0 tiêm DOM, chống trùng 100%)
│       ├── __init__.py         # PortalModule đăng ký vào MODULES_REGISTRY
│       ├── parser.py           # Bóc tách DOM bảng lịch học (bảng dòng & ma trận TKB 7 thứ, phòng số vs E-learning), lịch thi, thông báo & học phí
│       ├── service.py          # PortalService: quét 2 tầng (Tầng 1 DOM+iframe, Tầng 2 chụp RAM -> Gemini Vision), chống trùng 100% & thẻ Ôkê/Vứt
│       └── router.py           # API /api/portal/* (config GET/POST, open, scan-dom, scan-vision-ram, pending, apply, dismiss)
├── web/                        # Giao diện Dashboard Desktop thuần cục bộ 1 cột chia 4 Tab (Lịch trình | Hiệu suất | Ghi chú | Tài chính)
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── mobile/                     # Bản Mobile PWA độc lập (iPhone & Android) + Khung Capacitor xuất .apk (tách sạch khỏi bản Desktop)
│   ├── index.html              # Giao diện dọc 4 Tab (Lịch trình | Hiệu suất | Ghi chú | Tài chính) tối ưu iOS/Android safe-area
│   ├── styles.css              # Giao diện tối Thiên hà Andromeda ẩn thanh cuộn, responsive màn hình dọc
│   ├── db.js                   # Lớp lưu trữ cục bộ IndexedDB 23 bảng + Export/Import JSON đồng bộ 2 chiều với Laptop SQLite
│   ├── app.js                  # Gọi thẳng Gemini REST API bằng key cục bộ, phân tích tiếng Việt, hoàn tác Ctrl+Z & 4 tab
│   ├── manifest.json           # Cấu hình PWA standalone gắn icon Andromeda 192x192 / 512x512
│   ├── service-worker.js       # Offline-first App Shell Service Worker
│   ├── capacitor.config.json   # Cấu hình Capacitor đóng gói Android APK (com.hoang.thuky)
│   ├── package.json            # Script npm build & Capacitor CLI
│   ├── scripts/prepare-www.mjs # Script đóng gói sạch tài nguyên tĩnh vào www/ cho Capacitor
│   └── icons/                  # Bộ icon Thiên hà Andromeda cho iOS & Android (icon-192.png, icon-512.png, apple-touch-icon.png)
├── data/                       # Dữ liệu cục bộ runtime (gitignored)
│   ├── assistant.db            # Cơ sở dữ liệu SQLite
│   └── captures/               # Ảnh chụp vùng màn hình tạm thời
└── tests/                      # Bộ kiểm thử tự động & Mock Data sát thực tế
    ├── mock_data.py            # Dữ liệu giả lập: Mục tiêu, Portal HTML, Voice transcript, Ảnh chụp giả lập
    └── test_end_to_end.py      # Kiểm thử đơn vị & tích hợp toàn bộ luồng (DB, bảo mật, scheduler, voice, capture, API)
```

---

## 3. Sơ đồ Cơ sở dữ liệu SQLite (`data/assistant.db`)

```mermaid
erDiagram
    app_settings {
        TEXT key PK
        TEXT value
        TEXT updated_at
    }
    goals {
        INTEGER id PK
        TEXT title
        TEXT description
        INTEGER priority
        TEXT keywords
        INTEGER is_active
        TEXT created_at
        TEXT updated_at
    }
    fixed_routines {
        INTEGER id PK
        TEXT title
        TEXT start_time
        TEXT end_time
        TEXT days_of_week
        TEXT category
        INTEGER is_active
        TEXT created_at
    }
    free_time_activities {
        INTEGER id PK
        TEXT title
        INTEGER goal_id FK
        INTEGER est_minutes
        INTEGER priority
        INTEGER is_active
        TEXT created_at
    }
    schedule_items {
        INTEGER id PK
        TEXT title
        TEXT item_type
        TEXT target_date
        TEXT start_time
        TEXT end_time
        INTEGER duration_minutes
        INTEGER priority
        TEXT status
        TEXT source
        INTEGER goal_id FK
        TEXT location
        TEXT notes
        TEXT fingerprint
        TEXT created_at
        TEXT updated_at
    }
    notes {
        INTEGER id PK
        TEXT title
        TEXT content
        TEXT summary
        TEXT tags
        TEXT source_type
        INTEGER capture_id FK
        TEXT created_at
    }
    captures {
        INTEGER id PK
        TEXT input_type
        TEXT file_path
        TEXT raw_text
        TEXT user_prompt
        TEXT inferred_category
        TEXT analysis_json
        TEXT status
        TEXT created_at
    }
    notification_log {
        INTEGER id PK
        TEXT dedup_key UK
        TEXT title
        TEXT sent_at
    }
    qa_categories {
        INTEGER id PK
        TEXT name UK
        TEXT essence_summary
        TEXT domain_key
        TEXT created_at
        TEXT updated_at
    }
    qa_items {
        INTEGER id PK
        INTEGER category_id FK
        TEXT subtopic
        TEXT question
        TEXT answer
        TEXT image_path
        TEXT sources_json
        TEXT classification_reason
        TEXT search_engine
        TEXT created_at
    }
    activity_logs {
        INTEGER id PK
        TEXT log_date
        TEXT event_type
        TEXT title
        TEXT details
        TEXT created_at
    }
    daily_summaries {
        INTEGER id PK
        TEXT summary_date UK
        INTEGER completed_count
        INTEGER pending_count
        INTEGER total_completed_minutes
        TEXT summary_text
        TEXT summary_json
        TEXT created_at
        TEXT updated_at
    }
    daily_knowledge_reviews {
        INTEGER id PK
        TEXT review_date UK
        TEXT raw_input
        TEXT core_points_json
        TEXT condensed_text
        TEXT source_engine
        TEXT updated_at
        INTEGER is_locked
    }
    daily_routine_overrides {
        INTEGER id PK
        TEXT override_date
        TEXT routine_key
        TEXT title
        TEXT start_time
        TEXT end_time
        TEXT category
        TEXT updated_at
    }
    user_preferences {
        TEXT pref_key PK
        TEXT pref_json
        TEXT updated_at
    }
    voice_lexicon {
        INTEGER id PK
        TEXT wrong_phrase UK
        TEXT correct_phrase
        TEXT category
        INTEGER hit_count
        TEXT updated_at
    }

    mood_entries {
        INTEGER id PK
        TEXT entry_date
        TEXT entry_time
        TEXT mood_label
        INTEGER score
        TEXT compact_note
        TEXT mood_words
        TEXT mood_groups
        TEXT intensity
        TEXT created_at
    }
    daily_notes {
        INTEGER id PK
        TEXT note_date
        TEXT content
        TEXT created_at
        TEXT updated_at
    }
    finance_accounts {
        INTEGER id PK
        TEXT name UK
        TEXT account_group
        TEXT asset_subtype
        REAL balance
        TEXT stock_symbol
        REAL quantity
        REAL cost_price
        REAL current_price
        INTEGER is_active
    }
    finance_debts {
        INTEGER id PK
        TEXT debt_type
        TEXT counterparty
        REAL principal
        REAL remaining
        INTEGER account_id FK
        TEXT debt_date
        TEXT status
    }
    finance_transactions {
        INTEGER id PK
        TEXT tx_date
        TEXT tx_type
        REAL amount
        INTEGER account_id FK
        INTEGER target_account_id FK
        INTEGER debt_id FK
        TEXT description
        TEXT undo_meta_json
    }
    finance_nav_snapshots {
        TEXT snapshot_date PK
        REAL total_assets
        REAL total_receivables
        REAL total_liabilities
        REAL nav
    }
    finance_reports {
        INTEGER id PK
        TEXT period_type
        TEXT period_key UK
        TEXT start_date
        TEXT end_date
        REAL total_income
        REAL expense_consumption
        REAL expense_liability
        REAL expense_asset
        REAL real_spend
        REAL net_cashflow
        REAL accumulation_rate_pct
        REAL nav_start
        REAL nav_end
        REAL nav_delta
        REAL nav_delta_pct
        TEXT ai_commentary
        TEXT source_engine
    }
    plan_steps {
        INTEGER id PK
        INTEGER goal_id FK
        TEXT title
        TEXT target_date
        TEXT start_time
        TEXT end_time
        INTEGER duration_minutes
        TEXT status
        INTEGER schedule_item_id FK
        INTEGER sort_order
    }
    goals ||--o{ free_time_activities : "links"
    goals ||--o{ schedule_items : "aligns_with"
    captures ||--o{ notes : "generates"
    qa_categories ||--o{ qa_items : "groups"
```

### Mô tả các bảng chính:
- `app_settings`: Lưu cấu hình hệ thống (`onboarding_completed`, `pin_hash`, `pin_salt`, `pin_enabled`, `session_secret`, `ai_provider_mode`).
- `goals`: Danh sách mục tiêu ưu tiên hiện tại (`priority` 1-5, `is_active` 1/0).
- `fixed_routines`: Khung giờ sinh hoạt cố định (ngủ, ăn, tập thể dục, lịch lặp lại theo thứ `mon,tue,...` hoặc `daily`).
- `free_time_activities`: Các việc muốn làm khi có thời gian rảnh, gắn với `goal_id` hiện tại.
- `schedule_items`: Lịch trình cụ thể theo ngày (`item_type`: `fixed_class`, `deadline`, `exam`, `task`, `voice_plan`), nhóm 24h (`time_category`: `sleep` | `work` | `free`, tự phân loại qua `classify_time_group` và cho phép ghi đè thủ công), trạng thái (`pending`, `in_progress`, `done`, `cancelled`), và `fingerprint` để chống lưu trùng lặp khi bóc tách lịch từ portal/ảnh.
- `notes`: Kho ghi chú (tóm tắt tài liệu, thông tin cần nhớ).
- `captures`: Lịch sử chụp vùng màn hình (`Ctrl+Shift+S`) hoặc kéo-thả HTML/Text, kết quả suy luận JSON và trạng thái xác nhận (`pending_review`, `confirmed`, `dismissed`).
- `notification_log`: Chống gửi trùng thông báo Windows Toast cho cùng một sự kiện/khung giờ trong ngày.
- `actual_time_logs`: Lớp **Thực tế (Actual)** tách bạch khỏi Kế hoạch (`schedule_items`), lưu các khoảng thời gian xác nhận thực làm/ngủ/rảnh theo 2 lần check-in liên tiếp, chia khung vắng mặt 15p hoặc hoàn thành việc (`plan_conflict` đánh dấu xung đột Thực tế vs Kế hoạch).
- `discipline_events`: Ghi nhận số lần **lười / sai lầm / lệch kế hoạch** (`laziness`, `plan_conflict`) và phản hồi hoàn thành việc (`task_done`, `task_partial`).
- `mood_entries`: Lưu ghi nhận trạng thái/cảm xúc ngắn dạng Markdown siêu gọn (`compact_note`) kèm 5 nhóm – 29 từ sắc thái tiếng Việt (`mood_words`, `mood_groups`, ghép chéo `"Vừa [A] vừa [B]"`) và 4 mức độ (`intensity`: `thoáng qua`, `âm ỉ`, `trào dâng`, `dữ dội`) phục vụ hỏi đáp bản thân.
- `daily_notes`: Bảng ghi chú tối giản theo ngày (`note_date`, `content`, không tự động xóa) hiển thị tại Tab 3 `Ghi chú`.
- `proactive_pings`: Nhật ký các lượt hỏi thăm trong app và Windows Toast 3 nút để đo nhịp Flow động và phát hiện khoảng vắng mặt (Idle).

---

## 4. Kết nối Giữa `core/` và `modules/`

Mỗi module phải cài đặt lớp con của `core.plugin_manager.BaseModule`:

```python
class BaseModule(ABC):
    name: str            # Tên định danh duy nhất (vd: "goals", "scheduler", "voice", "capture", "notifier")
    version: str         # Phiên bản module
    description: str     # Mô tả ngắn

    def on_register(self, app_context: AppContext) -> None: ...
    def get_router(self) -> Optional[APIRouter]: ...
    def start_background(self) -> None: ...
    def stop_background(self) -> None: ...
```

- `GET/PATCH /api/preferences`, `POST /api/preferences/reset`, `GET /api/first-run-status`, `GET /api/backup/export`, `POST /api/backup/restore`, `GET /api/backup/auto-list`, `POST /api/backup/auto-now`, `POST /api/backup/auto-restore/{filename}`, `GET /api/search`, `GET/POST /api/system/startup`, `GET /api/system/storage`, `POST /api/system/vacuum` (`core/database.py`, `core/preferences.py`, `core/search.py`, `core/startup.py`, bảng `user_preferences`): Cho phép tùy chỉnh toàn diện và áp dụng trực tiếp không cần khởi động lại (`profile.user_name` & `profile.pronoun` chọn sẵn `anh/chị/cô/dì/chú/bác/bạn` hoặc tự gõ bất kỳ danh xưng nào như `ông chủ`, `sếp`, `ký chủ` → đồng bộ tức thì tiêu đề cửa sổ `pywebview` `"Thư ký của [Tên]"`, thanh đỉnh, lời thoại AI & Windows Toast; URL Portal trường `portal.url` mặc định `https://portal.ut.edu.vn`; 4 mức gấp & 2 nhóm `Hàng ngày`/`Deadline`; quy chuẩn 8-8-8; bậc chia trục 24h `5 / 15 / 30 / 60 phút`; Camera Zoom `75%–150%`; xung đột `carve / shift / split`; `run_on_windows_startup`; backup/restore gộp 2 chiều với Mobile PWA `IndexedDB` bao gồm cả `finance_reports` & `plan_steps`). Khi DB mới trống chưa có cấu hình cá nhân hoặc Gemini key, `/api/first-run-status` trả `needs_setup: true` để hiển thị màn hình nhập Tên, Xưng hô & Gemini API Key lần đầu (cả Desktop lẫn Mobile PWA).
- **Đóng gói & Xuất bản sạch (`release/`, `.github/workflows/`):** `core/config.py` hỗ trợ `sys.frozen` / `sys._MEIPASS` để bản PyInstaller đóng gói (`release/windows/ThuKyCaNhan/ThuKyCaNhan.exe` → `release/ThuKyCaNhan_Windows.zip`) tự tạo `data/assistant.db` & `data/gemini_secret.json` sạch kế bên file `.exe` mà không kèm dữ liệu cá nhân (`release/` bị chặn trong `.gitignore`). Thư mục `mobile/` sạch dữ liệu cá nhân, đồng bộ icon Thiên hà Andromeda (`CACHE_NAME = "thuky-andromeda-pwa-v3"`), tự động xuất bản lên GitHub Pages qua `.github/workflows/deploy-pages.yml` và build `ThuKyCaNhan_Android.apk` qua `.github/workflows/build-android-apk.yml` (chi tiết tại `HUONG_DAN_GUI_BAN_BE.md`).
- `POST /api/auth/setup`, `POST /api/auth/login`, `POST /api/auth/lock`, `POST /api/auth/disable`: Bảo mật mã PIN cục bộ (`boot_nonce` xoay vòng mỗi lần khởi động app; cấp session qua `HttpOnly` cookie lẫn `X-Session-Token` RAM cho WebView2; ẩn `#app-shell` cho tới khi mở khóa).
- `GET/POST /api/voice/plan`, `POST /api/voice/apply`, `POST /api/voice/transcribe-ram`, `GET/POST/DELETE /api/voice/lexicon`: Xử lý âm thanh micro thuần trên **RAM** kèm lọc tạp âm/cắt khoảng lặng; **luồng nhập text trên thanh chat dùng chung bộ phân tích ngữ cảnh AI + ngữ cảnh ngày hiện tại + từ điển cá nhân (`voice_lexicon`)** để tách câu ghép nhiều việc, hiểu mốc giờ tự nhiên (`8 rưỡi`, `chiều 2h đến 4h`), nhận diện ngày đích (`Hôm nay` / mặc định `Ngày mai`) và phân vào 3 nhóm. Việc có giờ vào Trục 24h & Lịch trình; việc chưa có giờ hoặc phòng `E-learning` lưu vào Lịch trình và hiển thị trực tiếp trên **Sơ đồ lộ trình trong ngày** (gắn nhãn `E-learning`, không lên trục 24h, không cộng 25p di chuyển).
- `GET/POST /api/proactive/*` (`cadence`, `heartbeat`, `poll`, `respond`, `toast-action`, `dispatch-toast`, `resolve-gap`, `undo-bundle`, `nap-suggestion`, `shutdown-sleep`, `task-check`, `task-push-tomorrow/{id}`, `summary-reminder`, `expense-reminder`, `expense-checkin`, `mood-catalog`, `mood`, `ask-self`, `wake-anchor`, `actual` POST/PATCH/DELETE) & `GET /api/notifier/ui-sync`: Trợ lý chủ động chỉ chạy khi máy đang mở (**Single Source of Truth** trong SQLite `proactive_runtime_state` dùng **1 mốc `next_prompt_at` duy nhất** đồng bộ cho cả thẻ in-app lẫn Windows Toast; nhãn 3 nút hỏi thăm gọn **`Đang ngủ` | `Không rảnh` | `Rảnh`** giữ nguyên nhịp Flow 2x/1.2x; khi chọn *Không rảnh*, **khóa cứng 20p Flow**). **Lịch nhắc chi tiêu cuối ngày (`21:00` và `22:00`, tự động bỏ qua nếu trong ngày Tab `Tài chính` đã có giao dịch chi tiêu, tối đa 2 lần/ngày, tự dừng ngay khi đã trả lời)** hỏi `"[Xưng hô] [Tên] hôm nay đã chi tiêu những gì rồi?"` đồng thời trên thẻ góc dưới-trái lẫn **Windows Toast có ô nhập chữ trực tiếp (`<input type="text">` / `ToastInputTextBox`) kèm 3 nút `Gửi ghi nhận` / `"[Xưng hô] nhập rồi em ạ"` / `Hôm nay không chi`**, nhận callback Python thuần trong RAM (0 nháy trình duyệt) và đồng bộ tức thì vào Tab `Tài chính`. Giữ nguyên toàn bộ xử lý ngủ xuyên đêm `D-1 → D`, làm tròn 5 phút, cảm xúc 5 nhóm 29 từ, và `Ctrl + Z` / `Ctrl + Y`.
- `GET /api/journal/performance?scope=day|week|month`: Tính **`% Hiệu suất` bắt buộc theo thời gian thực sự làm (Actual)** (không tính giờ xếp lịch ảo) cho 3 chế độ **Ngày | Tuần | Tháng**, hiển thị tổng giờ thực làm, tiến độ mục tiêu và số lần lười/lệch kế hoạch; bổ sung ô mặc định linh hoạt 15p `"Tổng kết hôm nay & Lên kế hoạch ngày mai"` (`daily-summary-15m`).
- `GET/POST /api/scheduler/period` (`scope=week|month|year`), `GET /api/scheduler/timeline`, `POST/PATCH /api/scheduler/items`, `POST/DELETE /api/scheduler/routine-override`: Trả lịch trình thực tế trong ngày sắp xếp tăng dần liên tục từ `00:00` kèm `is_locked` (**khóa cứng chỉnh sửa các ngày đã quá 5 ngày — trả HTTP `403`, chỉ xem kèm biểu tượng ổ khóa**) và ngăn kéo thu gọn `overdue_pending`. **Tự động phân loại 3 nhóm 24h (`classify_time_group` -> `sleep` / `work` / `free`), tự gán tên gọn theo nhóm nếu để trống trên trục, phân biệt phòng số thực tế (vd `B101` — lên trục 24h & cộng `25p` di chuyển) vs. `E-learning` (chỉ hiện Sơ đồ lộ trình & Lịch trình, không lên trục, 0p di chuyển)** và làm sạch hậu tố giờ cũ (`strip_stale_time_range`). Bộ **Smart Conflict Auto-Resolver** tự động xử lý êm ái mọi va chạm theo cấu hình `carve` / `shift` / `split`, trả về gói `resolved_changes` hỗ trợ `Ctrl + Z` / `Ctrl + Y`. Mã xóa tự động cũ (`core/cleanup.py`) đã bị gỡ bỏ hoàn toàn khỏi dự án.
- `POST/PATCH /api/goals/items`, `GET /api/goals/context`: Lưu danh sách mục tiêu và tự động tổng hợp tiến độ định lượng (`done_tasks`, `total_tasks`, `done_minutes`, `progress_pct`) cho từng **Mục tiêu trong tuần** dựa trên các đầu việc đã gắn `goal_id`.
- `POST /api/journal/checkin`, `DELETE /api/journal/checkin/{id}`, `POST /api/journal/sleep-hours`, `POST /api/journal/time-allocation`, `GET /api/journal/analytics-history`, `POST /api/journal/summary`: **Cộng dồn tự động theo thời gian thực trực tiếp từ 1440 slot phút trên `Trục 00:00 – 24:00`** (không tính đúp chồng lấn, chính xác từng bậc 15 phút = `0.25h`, tổng luôn = `24.0h`), đồng bộ tức thì Biểu đồ tròn 24h, 3 ô giờ cân đối bên trái (`step="0.25"`), và `Lịch sử hiệu suất các ngày` (liệt kê rõ từng việc đã hoàn thành + thời lượng + mục tiêu tuần tương ứng) cùng thẻ **Đóng góp vào Mục tiêu** trong bảng Tổng kết ngày.
- `GET /api/journal/knowledge-review`, `GET /api/journal/knowledge-reviews`, `POST/PATCH/DELETE /api/journal/knowledge-review*`, `POST /api/journal/knowledge-review/restore`: Hỗ trợ Mic RAM (chuẩn hóa chính tả trước khi lưu) + Gemini chắt lọc 3 ý 5W1H lưu **Markdown siêu gọn** (`- **Cốt lõi:**`, `- **Ứng dụng:**`, `- **Xem lại:**`) trong `daily_knowledge_reviews` (không lưu lặp transcript thô vào `raw_input` để tiết kiệm dung lượng SQLite); cho phép **Sửa** và **Xóa** (kèm `Ctrl+Z` hoàn tác) trong vòng 3 ngày, **tự khóa vĩnh viễn sau 3 ngày** (`is_locked=1`, HTTP `403`).
- `POST /api/capture/upload` & `POST /api/qa/ask-with-image`: Hỗ trợ dán/gửi **nhiều ảnh (`Ctrl+V` nối tiếp)** qua `files`, xử lý thuần RAM / xóa tệp tạm tức thì, nén câu trả lời AI bằng `compact_markdown` trước khi lưu `qa_items`.
- `GET/POST/PATCH/DELETE /api/journal/daily-notes`: Lưu & xem danh sách ghi chú tối giản theo ngày vào bảng `daily_notes` (tự động gắn ngày ghi, hỗ trợ lọc theo ngày, tuyệt đối không tự ý xóa).
- `GET /api/finance/dashboard`, `GET/POST/PATCH/DELETE /api/finance/accounts`, `GET/POST/PATCH/DELETE /api/finance/transactions`, `GET/POST /api/finance/reports*`, `GET/POST /api/finance/debts*`, `POST /api/finance/stocks/refresh`, `POST /api/finance/parse` (`modules/finance/`): Quản lý Ví & Tài sản, cổ phiếu Việt Nam, Sổ Nợ, dòng tiền 3 giỏ tối giản, **chỉnh sửa giao dịch quá khứ (`PATCH /api/finance/transactions/{tx_id}` tính lại chuẩn số dư ví & NAV theo delta + `Ctrl+Z`)**, **Báo cáo Tài chính Tháng & Quý (`POST /api/finance/reports/generate`, `GET /api/finance/reports`, lưu lịch sử `finance_reports`)** kèm nhận xét thẳng thắn từ AI, công thức `NAV = Tổng Tiền & Tài sản + Khoản cho vay - Nợ đi vay`, cảnh báo trần chi tiêu `80%`/`100%`.
- `GET /api/plans/tree`, `POST/PATCH/DELETE /api/plans/nodes*`, `POST/PATCH/DELETE /api/plans/steps*`, `POST /api/plans/steps/{id}/push-schedule`, `POST /api/plans/from-note` (`modules/plans/`): Tab 5 **`Kế hoạch`** chuẩn *Sunsama / Notion* phân cấp **Năm → Tháng → Tuần → Bước hành động (`plan_steps`)** kèm thanh `%`, liên thông 4 chiều **`Ghi chú ↔ Kế hoạch ↔ Lịch trình ↔ Hiệu suất`**, cùng gợi ý khi thiếu mục tiêu Tuần / Tháng / Năm.
- `GET/POST /api/portal/config`, `GET /api/portal/status`, `POST /api/portal/open`, `POST /api/portal/scan-open`, `POST /api/portal/scan-dom`, `POST /api/portal/scan-vision-ram`, `GET /api/portal/pending`, `POST /api/portal/apply`, `POST /api/portal/dismiss` (`modules/portal/`): Không tiêm DOM vào trang Portal trường; khi cửa sổ Portal đang mở, nút **`Quét Portal đang mở`** hiện ngay trên cửa sổ chính của Thư ký để chạy 2 tầng (DOM+iframe → Vision RAM), chống trùng 100%, thẻ duyệt `Ôkê`/`Vứt`.
- **Giao diện 1 cột chia 5 Tab (`Lịch trình | Hiệu suất | Ghi chú | Tài chính | Kế hoạch`, phím tắt `Ctrl+1..5`) & bản `mobile/` PWA tối ưu cho iPhone Safari iOS (`viewport-fit=cover`, `env(safe-area-inset-*)`, `apple-touch-icon` 180x180 ảnh Andromeda, nút chạm `44px`, input `16px`).**
  1. `Lịch trình` (mặc định): Khung trên cùng chia tỷ lệ **2/3 – 1/3** giữa **Việc cần làm ngay bây giờ** và **Mục tiêu trong tuần** (hiển thị tiến độ định lượng `xong/tổng việc`, số phút đã học và thanh tiến độ); ô thêm nhanh hỗ trợ chọn **Mục tiêu trong tuần**; ngăn kéo thu gọn `Việc tồn đọng trước hôm nay`; hỗ trợ **Sửa chữ trực tiếp** (nút bút chì `.tl-btn-edit-text` hoặc double-click, kèm chọn lại nhóm 24h, `Enter` lưu / `Esc` hủy) và click trực tiếp khung giờ trên mọi thẻ việc lẫn khung `Giờ ngủ` kèm `Ctrl+Z`/`Ctrl+Y`.
  2. `Hiệu suất`: Bố cục 4 cột tỷ lệ **`20% – 30% – 30% – 20%`** (`Phân bổ 24h` 20% | `Trục 00:00 – 24:00` 30% | `Sơ đồ lộ trình` 30% | `Lịch sử hiệu suất` 20%), hỗ trợ **Camera Zoom tại tọa độ con trỏ chuột** (`Ctrl + lăn chuột` / `Ctrl + +` / `-` / `0` thu phóng **`75% – 150%`** trong `#camera-viewport`/`#camera-stage` cố định vừa khít màn hình, không làm lệch tọa độ kéo-thả trục 24h). `Trục 00:00 – 24:00` hiển thị **1 làn duy nhất theo bậc 5 phút (288 mốc)** tối ưu 60fps (tách `.ruler-ticks-layer` tĩnh, fingerprint `.ruler-dynamic-layer`, cache `dragPreviewEl`), tự động gộp liền khối cùng nhóm (`_merge_adjacent_ruler_blocks`), mở rộng vùng nắm kéo giãn `ns-resize` vô hình `8–10px` kèm thanh nắm khi rê chuột, nút `Lưu lịch` luôn hiển thị trạng thái lưu + toast kết quả + xóa khung chọn thừa ngay lập tức; các ngày quá 5 ngày tự khóa cứng (chỉ xem + biểu tượng ổ khóa).
  3. `Ghi chú` (đổi tên từ `Phản hồi AI`): Chia 3 cột gọn gàng gồm **Lịch sử lưu lịch** (giữ nguyên toàn bộ dữ liệu & nút `Làm mới` cũ), **Ghi chú** tối giản (tự động lưu kèm ngày ghi vào `daily_notes`, tìm kiếm không dấu real-time `#quick-note-search`, sửa qua `#quick-edit-modal`, hoàn tác `Ctrl+Z`/`Ctrl+Y`, bật `user-select: text`), và **Review kiến thức trong ngày** (5W1H Markdown gọn, tìm kiếm không dấu `#kr-search-input`, click ngày cũ để nhảy nhanh, Mic RAM chuẩn hóa chính tả, khóa vĩnh viễn sau 3 ngày). Sinh nhật Thư ký lưu ngầm tại `core.config.app_birthday` (`05/12/2026`).
  4. `Tài chính`: Giao diện chuẩn **Báo cáo Tài chính (Balance Sheet + Asset Allocation + Cash Flow)** nền tối 100% SQLite với nút bảo mật `👁️ Ẩn/Hiện số tiền`, bộ lọc `Ngày | Tuần | Tháng`, nút `Làm mới` cổ phiếu VN (`F5`), cảnh báo trần chi tiêu tháng `80%`/`100%`, khối **Bảng Cân đối Tài sản (2 vế Tổng Tài sản vs. Nợ phải trả → NAV nổi bật)**, **Biểu đồ Tỷ trọng Tài sản (`%` và giá trị)**, **Khung Ghi nhanh giao dịch to rõ chống trùng bấm đúp**, thẻ KPI dòng tiền, biểu đồ 3 giỏ chi & biến động NAV, danh sách Ví & Tài sản, Sổ Nợ (`Đi vay` / `Cho vay`), và Dòng tiền trong kỳ hỗ trợ `Ctrl+Z`/`Ctrl+Y`. Tab 4 trong Cài đặt cho phép thêm/xóa Ví & Tài sản và cài đặt trần chi tiêu tháng.
1. `core.config` xác thực `HOST == "127.0.0.1"` (từ chối chạy nếu khác).
2. `core.database.init_db()` khởi tạo SQLite và bảng chuẩn.
3. `core.plugin_manager.ModuleRegistry` nạp tất cả module từ `modules.MODULES_REGISTRY`, gọi `on_register(context)` và gắn từng `APIRouter` vào FastAPI app (`core.server`).
4. Khởi động Uvicorn ở luồng nền chỉ trên `127.0.0.1:<port>` (mặc định `8765`, tự động tìm cổng trống trên `127.0.0.1` nếu bận).
5. Khởi chạy background services (`notifier` chạy System Tray & Toast Scheduler; `journal` ghi nhận tiến trình; `qa` phục vụ Hỏi nhanh Google Search Grounding).
6. Thiết lập `core.win_icon.set_process_app_user_model_id("hoang.local.assistant.v2")`, gắn `Form.Icon` + `WM_SETICON` + `SetClassLongPtrW` + `SHGetPropertyStoreForWindow` và mở cửa sổ desktop độc lập `pywebview` ở trạng thái **phóng to sẵn (`maximized=True`, gọi thêm `window.maximize()` khi `shown`, hỗ trợ `--start-minimized` ẩn xuống khay hệ thống khi chạy cùng Windows)** với icon `assets/icon.ico` trỏ về `http://127.0.0.1:<port>`; khi bấm đóng `[X]`, cửa sổ ẩn xuống System Tray (nhấp đúp mở bung `maximized`, chuột phải: *Mở Thư ký* / *Thoát hẳn*) để tiếp tục chạy ngầm. Shortcut Desktop & Start Menu cũng được gắn `AppUserModelID` đồng nhất trong `create_shortcuts.py`.

### Luồng mở rộng với Gemini / Antigravity:
- `modules/capture/analyzer.py` và `modules/voice/parser.py` được thiết kế theo mô hình **Strategy / Provider Adapter** (`BaseAIAnalyzer`).
- Mặc định chạy `LocalHeuristicAnalyzer` (100% offline, dùng OCR cục bộ + BeautifulSoup + NLP quy tắc tiếng Việt).
- Để nâng cấp dùng **Gemini trong Antigravity** (hoặc local bridge qua stdin/local API do người dùng chủ động bật), chỉ cần cài đặt lớp `GeminiAntigravityAdapter(BaseAIAnalyzer)` và cấu hình qua `app_settings` mà không cần sửa đổi UI hay database.
