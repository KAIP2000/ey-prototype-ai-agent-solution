"""Gemini provider wrapper for structured routing and grounded synthesis."""

import json
from typing import Any, Optional

from app.config import settings


class GeminiProvider:
    def __init__(
        self, api_key: Optional[str] = None, model: Optional[str] = None,
        temperature: float = 0.2, max_output_tokens: int = 2048,
    ):
        self.api_key = settings.gemini_api_key if api_key is None else api_key
        self.model = settings.gemini_model if model is None else model
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens

    async def generate(self, prompt: str) -> str:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for generative responses")
        if not self.model:
            raise RuntimeError("GEMINI_MODEL is required for generative responses")
        from google import genai
        client = genai.Client(api_key=self.api_key)
        response = await client.aio.models.generate_content(
            model=self.model, contents=prompt,
            config={
                "temperature": self.temperature,
                "max_output_tokens": self.max_output_tokens,
            },
        )
        return response.text or ""

    async def generate_json(
        self, prompt: str, response_json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Generate a JSON object constrained by a caller-provided schema."""
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for model-driven tool selection")
        if not self.model:
            raise RuntimeError("GEMINI_MODEL is required for model-driven tool selection")
        from google import genai
        client = genai.Client(api_key=self.api_key)
        response = await client.aio.models.generate_content(
            model=self.model,
            contents=prompt,
            config={
                "temperature": 0,
                "max_output_tokens": min(self.max_output_tokens, 1024),
                "response_mime_type": "application/json",
                "response_json_schema": response_json_schema,
            },
        )
        if not response.text:
            raise RuntimeError("Model returned an empty tool-selection decision")
        value = json.loads(response.text)
        if not isinstance(value, dict):
            raise ValueError("Model tool-selection decision must be a JSON object")
        return value
