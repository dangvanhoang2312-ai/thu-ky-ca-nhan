"""Voice-to-Plan module: parses Vietnamese speech transcripts and optimizes daily plans."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.voice.parser import VoicePlannerService
from modules.voice.router import create_voice_router


class VoiceModule(BaseModule):
    name = "voice"
    version = "1.0.0"
    description = "Đầu vào giọng nói tiếng Việt (Web Speech API / Text), đối chiếu Mục tiêu hiện tại và tối ưu lịch."

    def __init__(self) -> None:
        self.service: VoicePlannerService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = VoicePlannerService(ctx)
        ctx.register_service("voice", self.service)
        self._router = create_voice_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
