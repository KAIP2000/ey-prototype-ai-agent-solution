"""Gemini provider wrapper; use only after grounded MCP data has been collected."""

from typing import Optional

from app.config import settings


class GeminiProvider:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.gemini_api_key
        self.model = model or settings.gemini_model

    async def generate(self, prompt: str) -> str:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for generative responses")
        if not self.model:
            raise RuntimeError("GEMINI_MODEL is required for generative responses")
        from google import genai
        client = genai.Client(api_key=self.api_key)
        response = await client.aio.models.generate_content(model=self.model, contents=prompt)
        return response.text or ""
