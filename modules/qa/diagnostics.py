"""Error diagnosis and step-by-step self-healing action builder for Quick Q&A."""

from __future__ import annotations

from typing import Any


class QAError(RuntimeError):
    """Typed exception carrying failure stage and diagnostic code."""

    def __init__(self, code: str, stage: str, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.detail = detail


def diagnose_qa_failure(exc: Exception, stage: str = "unknown", context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Produce specific root cause, step-by-step fix instructions, and 1-click recovery actions."""
    ctx = context or {}
    raw_msg = str(exc)
    low = raw_msg.lower()
    code = getattr(exc, "code", None)
    eff_stage = getattr(exc, "stage", stage)

    if not code:
        if "401" in low or "403" in low or "api key" in low or "permission_denied" in low:
            code = "invalid_api_key"
        elif "429" in low or "quota" in low or "resource_exhausted" in low or "rate limit" in low:
            code = "quota_or_rate_limit"
        elif "404" in low or "model" in low and "not found" in low:
            code = "model_not_found"
        elif "timeout" in low or "connect" in low or "dns" in low or "network" in low or "name or service" in low:
            code = "network_error"
        elif "sqlite" in low or "database" in low:
            code = "storage_error"
        elif "json" in low or "classif" in low:
            code = "classification_error"
        elif "trống" in low or "ngắn" in low or "định dạng" in low:
            code = "invalid_input"
        else:
            code = "search_or_api_error"

    gemini_enabled = bool(ctx.get("gemini_enabled"))
    current_model = str(ctx.get("model") or "gemini-3.5-flash-lite")
    fallback_model = "gemini-3.8-flash" if current_model == "gemini-3.5-flash-lite" else "gemini-3.5-flash-lite"

    if code == "invalid_input":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": raw_msg or "Nội dung câu hỏi hoặc tệp ảnh đầu vào chưa hợp lệ.",
            "steps": [
                {"step": 1, "title": "Kiểm tra câu hỏi hoặc ảnh", "detail": "Nhập ít nhất 2 ký tự hoặc đính kèm ảnh PNG/JPG/WEBP hợp lệ."},
                {"step": 2, "title": "Gửi lại câu hỏi", "detail": "Bấm nút Hỏi nhanh sau khi bổ sung nội dung."},
            ],
            "auto_actions": [
                {"action": "retry", "label": "Thử lại"},
            ],
        }

    if code == "invalid_api_key":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": "Gemini API Key không hợp lệ, bị thu hồi hoặc thiếu quyền truy cập (HTTP 401/403).",
            "steps": [
                {"step": 1, "title": "Kiểm tra lại API Key", "detail": "Mở Cài đặt và dán lại Gemini API Key hợp lệ từ Google AI Studio."},
                {"step": 2, "title": "Hoặc tra cứu không cần Gemini", "detail": "Dùng chế độ Web Search trực tiếp bên dưới để tiếp tục trả lời ngay."},
            ],
            "auto_actions": [
                {"action": "retry_without_gemini", "label": "Tra cứu bằng Web Search (bỏ qua Gemini)"},
                {"action": "open_settings", "label": "Mở Cài đặt sửa API Key"},
                {"action": "save_draft_note", "label": "Lưu nháp câu hỏi vào Ghi chú"},
            ],
        }

    if code == "quota_or_rate_limit":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": f"Model '{current_model}' đang vượt giới hạn lượt gọi / quota (HTTP 429).",
            "steps": [
                {"step": 1, "title": "Chuyển sang model dự phòng", "detail": f"Thử đổi sang '{fallback_model}' vốn có hạn mức riêng."},
                {"step": 2, "title": "Hoặc dùng Web Search trực tiếp", "detail": "Tra cứu Google/DuckDuckGo không phụ thuộc quota Gemini."},
            ],
            "auto_actions": [
                {"action": "switch_fallback_model", "model": fallback_model, "label": f"Đổi sang {fallback_model} & thử lại"},
                {"action": "retry_without_gemini", "label": "Dùng Web Search trực tiếp"},
                {"action": "save_draft_note", "label": "Lưu nháp câu hỏi"},
            ],
        }

    if code == "model_not_found":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": f"Model Gemini '{current_model}' không tồn tại hoặc không hỗ trợ tính năng tìm kiếm/ảnh.",
            "steps": [
                {"step": 1, "title": "Chuyển về model chuẩn", "detail": f"Đổi model sang '{fallback_model}' trong Cài đặt."},
                {"step": 2, "title": "Thử lại câu hỏi", "detail": "Hệ thống sẽ giữ nguyên câu hỏi và ảnh của bạn để gửi lại."},
            ],
            "auto_actions": [
                {"action": "switch_fallback_model", "model": fallback_model, "label": f"Đổi sang {fallback_model} & thử lại"},
                {"action": "retry_without_gemini", "label": "Dùng Web Search trực tiếp"},
            ],
        }

    if code == "network_error":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": "Không thể kết nối Internet hoặc máy chủ tìm kiếm/Gemini bị gián đoạn.",
            "steps": [
                {"step": 1, "title": "Kiểm tra mạng Wi-Fi / Internet", "detail": "Đảm bảo máy tính đang kết nối Internet ổn định (không bị VPN/Proxy chặn)."},
                {"step": 2, "title": "Lưu nháp để hỏi lại sau", "detail": "Bạn có thể lưu tạm câu hỏi vào Ghi chú để không bị mất nội dung."},
            ],
            "auto_actions": [
                {"action": "retry", "label": "Thử kết nối lại"},
                {"action": "save_draft_note", "label": "Lưu nháp vào Ghi chú"},
            ],
        }

    if code == "search_no_results":
        actions = [{"action": "retry", "label": "Thử tìm lại"}]
        if not gemini_enabled:
            actions.insert(0, {"action": "open_settings", "label": "Bật Gemini Search Grounding trong Cài đặt"})
        actions.append({"action": "save_draft_note", "label": "Lưu nháp vào Ghi chú"})
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": "Công cụ tìm kiếm trực tuyến không trả về kết quả phù hợp hoặc bị giới hạn truy vấn tự động.",
            "steps": [
                {"step": 1, "title": "Diễn đạt lại câu hỏi ngắn gọn hơn", "detail": "Thử rút gọn từ khóa chính hoặc bổ sung ngữ cảnh tiếng Việt/tiếng Anh."},
                {"step": 2, "title": "Bật Gemini Google Search Grounding", "detail": "Nếu chưa bật Gemini API Key, hãy cấu hình trong Cài đặt để tra cứu Google ổn định hơn."},
            ],
            "auto_actions": actions,
        }

    if code == "classification_error":
        return {
            "error_code": code,
            "stage": eff_stage,
            "root_cause": "Đã tìm được nội dung nhưng gặp lỗi khi phân loại theo bản chất lĩnh vực.",
            "steps": [
                {"step": 1, "title": "Thử lại với bộ phân loại cục bộ", "detail": "Hệ thống có thể chuyển sang phân loại bản chất cục bộ an toàn."},
            ],
            "auto_actions": [
                {"action": "retry_without_gemini", "label": "Chạy lại với bộ phân loại dự phòng"},
                {"action": "save_draft_note", "label": "Lưu vào Ghi chú"},
            ],
        }

    return {
        "error_code": code,
        "stage": eff_stage,
        "root_cause": f"Gặp sự cố ở bước '{eff_stage}': {raw_msg}",
        "steps": [
            {"step": 1, "title": "Kiểm tra kết nối mạng & cấu hình", "detail": "Xác nhận mạng Internet hoạt động và API Key (nếu bật) còn hiệu lực."},
            {"step": 2, "title": "Dùng chế độ tra cứu dự phòng", "detail": "Thử chạy lại bằng Web Search trực tiếp hoặc lưu nháp câu hỏi."},
        ],
        "auto_actions": [
            {"action": "retry_without_gemini", "label": "Tra cứu dự phòng (Web Search)"},
            {"action": "open_settings", "label": "Mở Cài đặt"},
            {"action": "save_draft_note", "label": "Lưu nháp vào Ghi chú"},
        ],
    }
