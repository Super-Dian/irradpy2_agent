"""Provider-neutral language-model client for structured responses."""

from __future__ import annotations

import json
from typing import Any, TypeVar
import time
from pydantic import BaseModel, ValidationError

from config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MAX_OUTPUT_TOKENS,
    LLM_MODEL,
    LLM_PROVIDER,
    LLM_TIMEOUT,
)
from core.exceptions import LLMConfigurationError, LLMRequestError


ResponseModel = TypeVar("ResponseModel", bound=BaseModel)


class LLMClient:
    """Return validated structured responses from a configured provider."""

    SUPPORTED_PROVIDERS = {"openai", "openai_compatible"}

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_output_tokens: int | None = None,
    ) -> None:
        """Initialize provider settings without exposing them to business code."""
        self.provider = (
            provider if provider is not None else LLM_PROVIDER
        ).strip().lower()

        self.api_key = (
            api_key if api_key is not None else LLM_API_KEY
        ).strip()

        configured_base_url = (
            base_url if base_url is not None else LLM_BASE_URL
        )

        if isinstance(configured_base_url, str):
            self.base_url = configured_base_url.strip() or None
        else:
            self.base_url = configured_base_url

        self.model = (
            model if model is not None else LLM_MODEL
        ).strip()

        self.timeout = float(
            timeout if timeout is not None else LLM_TIMEOUT
        )

        self.max_output_tokens = int(
            max_output_tokens
            if max_output_tokens is not None
            else LLM_MAX_OUTPUT_TOKENS
        )

        self._validate_configuration()
        self.client = self._create_client()

    def _validate_configuration(self) -> None:
        """Validate the configured provider before making an API request."""
        if self.provider not in self.SUPPORTED_PROVIDERS:
            supported = ", ".join(sorted(self.SUPPORTED_PROVIDERS))

            raise LLMConfigurationError(
                f"Unsupported LLM provider {self.provider!r}. "
                f"Supported providers: {supported}."
            )

        if not self.api_key:
            raise LLMConfigurationError(
                "LLM_API_KEY is not configured in the project .env file."
            )

        if not self.model:
            raise LLMConfigurationError(
                "LLM_MODEL is not configured in the project .env file."
            )

        if self.provider == "openai_compatible" and not self.base_url:
            raise LLMConfigurationError(
                "LLM_BASE_URL is required when "
                "LLM_PROVIDER is openai_compatible."
            )

        if self.timeout <= 0:
            raise LLMConfigurationError(
                "LLM_TIMEOUT must be greater than zero."
            )

        if self.max_output_tokens <= 0:
            raise LLMConfigurationError(
                "LLM_MAX_OUTPUT_TOKENS must be greater than zero."
            )

    def _create_client(self) -> Any:
        """Create an OpenAI SDK client for OpenAI or a compatible endpoint."""
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMConfigurationError(
                "The openai package is not installed. "
                "Run: python -m pip install -r requirements.txt"
            ) from exc

        client_arguments: dict[str, Any] = {
            "api_key": self.api_key,
            "timeout": self.timeout,
        }

        if self.base_url:
            client_arguments["base_url"] = self.base_url

        try:
            return OpenAI(**client_arguments)
        except Exception as exc:
            raise LLMConfigurationError(
                f"Unable to initialize the LLM client: {exc}"
            ) from exc

    def parse_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[ResponseModel],
    ) -> ResponseModel:
        """Return a response validated against the supplied Pydantic model."""
        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise ValueError("system_prompt cannot be empty.")

        if not isinstance(user_prompt, str) or not user_prompt.strip():
            raise ValueError("user_prompt cannot be empty.")

        if self.provider == "openai":
            return self._parse_openai(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_model=response_model,
            )

        return self._parse_openai_compatible(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=response_model,
        )

    def _parse_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[ResponseModel],
    ) -> ResponseModel:
        """Use OpenAI Responses API Structured Outputs."""
        try:
            response = self.client.responses.parse(
                model=self.model,
                instructions=system_prompt.strip(),
                input=user_prompt.strip(),
                text_format=response_model,
                max_output_tokens=self.max_output_tokens,
            )
        except Exception as exc:
            raise LLMRequestError(
                f"OpenAI structured request failed: {exc}"
            ) from exc

        parsed = getattr(response, "output_parsed", None)

        if parsed is None:
            output_text = getattr(response, "output_text", "")

            raise LLMRequestError(
                "OpenAI returned no structured result. "
                f"Raw output: {output_text!r}"
            )

        if isinstance(parsed, response_model):
            return parsed

        try:
            return response_model.model_validate(parsed)
        except ValidationError as exc:
            raise LLMRequestError(
                f"OpenAI response failed schema validation: {exc}"
            ) from exc

    def _parse_openai_compatible(
            self,
            system_prompt: str,
            user_prompt: str,
            response_model: type[ResponseModel],
    ) -> ResponseModel:
        """Use JSON mode with retries and a final plain-text JSON fallback."""
        schema = json.dumps(
            response_model.model_json_schema(),
            ensure_ascii=False,
            separators=(",", ":"),
        )

        compatible_prompt = (
            f"{system_prompt.strip()}\n\n"
            "Return exactly one valid JSON object and no Markdown or explanation.\n"
            "The response must contain JSON content and must not be empty.\n"
            "The JSON object must satisfy this JSON Schema:\n"
            f"{schema}"
        )

        last_error = None

        for attempt in range(3):
            try:
                request_arguments = {
                    "model": self.model,
                    "messages": [
                        {
                            "role": "system",
                            "content": compatible_prompt,
                        },
                        {
                            "role": "user",
                            "content": user_prompt.strip(),
                        },
                    ],
                    "max_tokens": self.max_output_tokens,
                }

                if attempt < 2:
                    request_arguments["response_format"] = {
                        "type": "json_object"
                    }

                completion = self.client.chat.completions.create(
                    **request_arguments
                )

                choice = completion.choices[0]
                content = choice.message.content
                finish_reason = choice.finish_reason

            except Exception as exc:
                last_error = exc

                if attempt < 2:
                    time.sleep(0.8 * (2 ** attempt))
                    continue

                raise LLMRequestError(
                    "OpenAI-compatible structured request failed "
                    f"after 3 attempts: {exc}"
                ) from exc

            if not content or not content.strip():
                last_error = LLMRequestError(
                    "Provider returned empty content "
                    f"(attempt={attempt + 1}, "
                    f"finish_reason={finish_reason!r}, "
                    f"response_model={response_model.__name__})."
                )

                if attempt < 2:
                    time.sleep(0.8 * (2 ** attempt))
                    continue

                raise last_error

            cleaned_content = self._strip_code_fence(content)

            try:
                return response_model.model_validate_json(
                    cleaned_content
                )

            except ValidationError as exc:
                last_error = exc

                if attempt < 2:
                    time.sleep(0.8 * (2 ** attempt))
                    continue

                raise LLMRequestError(
                    "Provider response failed schema validation "
                    f"after 3 attempts: {exc}. "
                    f"Raw response: {content}"
                ) from exc

        raise LLMRequestError(
            "OpenAI-compatible structured request failed "
            f"after retries: {last_error}"
        )

    @staticmethod
    def _strip_code_fence(content: str) -> str:
        """Remove an accidental Markdown code fence around JSON content."""
        text = content.strip()

        if text.startswith("```") and text.endswith("```"):
            lines = text.splitlines()

            if len(lines) >= 3:
                return "\n".join(lines[1:-1]).strip()

        return text