"""Provider configuration and normalized chat/tool calls for supported LLMs."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "models_config.json"
PLACEHOLDER_KEYS = frozenset({"", "your_api_key_here", "key_1", "key_2", "key_3"})

PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "Gemini": {
        "model_id": "gemini-3.6-flash",
        "base_url": "",
        "api_key_env": "GEMINI_API_KEY",
        "supports_vision": True,
    },
    "Claude": {
        "model_id": "claude-sonnet-4-20250514",
        "base_url": "",
        "api_key_env": "ANTHROPIC_API_KEY",
        "supports_vision": True,
    },
    "OpenAI": {
        "model_id": "gpt-4o-mini",
        "base_url": "",
        "api_key_env": "OPENAI_API_KEY",
        "supports_vision": True,
    },
    "DeepSeek": {
        "model_id": "deepseek-chat",
        "base_url": "https://api.deepseek.com",
        "api_key_env": "DEEPSEEK_API_KEY",
        "supports_vision": False,
    },
    "OpenRouter": {
        "model_id": "openai/gpt-4o-mini",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "supports_vision": True,
    },
    "Ollama Local": {
        "model_id": "llama3.2",
        "base_url": "http://localhost:11434",
        "api_key_env": "",
        "supports_vision": False,
    },
}

_PROVIDER_PREFIXES = {
    "gemini": "gemini",
    "google": "gemini",
    "claude": "anthropic",
    "anthropic": "anthropic",
    "openai": "openai",
    "chatgpt": "openai",
    "deepseek": "deepseek",
    "openrouter": "openrouter",
    "ollama": "ollama",
    "ollama local": "ollama",
}


class LLMConfigurationError(ValueError):
    """Raised when a configured model cannot be used with the current settings."""


@dataclass(frozen=True)
class ModelConfig:
    provider_name: str
    model_id: str
    base_url: str
    api_key_env: str
    supports_vision: bool

    @property
    def selection_label(self) -> str:
        return f"{self.provider_name} — {self.model_id}"

    @property
    def provider_key(self) -> str:
        return self.provider_name.strip().casefold()

    @classmethod
    def from_mapping(cls, value: Any, index: int) -> ModelConfig:
        if not isinstance(value, dict):
            raise LLMConfigurationError(f"models[{index}] must be a JSON object.")

        provider_name = value.get("provider_name")
        model_id = value.get("model_id")
        base_url = value.get("base_url", "")
        api_key_env = value.get("api_key_env", "")
        supports_vision = value.get("supports_vision")
        if not isinstance(provider_name, str) or not provider_name.strip():
            raise LLMConfigurationError(f"models[{index}].provider_name must be a non-empty string.")
        if not isinstance(model_id, str) or not model_id.strip():
            raise LLMConfigurationError(f"models[{index}].model_id must be a non-empty string.")
        if not isinstance(base_url, str):
            raise LLMConfigurationError(f"models[{index}].base_url must be a string.")
        if not isinstance(api_key_env, str):
            raise LLMConfigurationError(f"models[{index}].api_key_env must be a string.")
        if not isinstance(supports_vision, bool):
            raise LLMConfigurationError(f"models[{index}].supports_vision must be true or false.")

        return cls(
            provider_name=provider_name.strip(),
            model_id=model_id.strip(),
            base_url=base_url.strip(),
            api_key_env=api_key_env.strip(),
            supports_vision=supports_vision,
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "provider_name": self.provider_name,
            "model_id": self.model_id,
            "base_url": self.base_url,
            "api_key_env": self.api_key_env,
            "supports_vision": self.supports_vision,
        }


@dataclass(frozen=True)
class NormalizedToolCall:
    call_id: str
    name: str
    args: dict[str, Any]

    def to_openai_message(self) -> dict[str, Any]:
        return {
            "id": self.call_id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": json.dumps(self.args, ensure_ascii=False),
            },
        }


@dataclass(frozen=True)
class NormalizedLLMResponse:
    text: str
    tool_calls: list[NormalizedToolCall]
    raw_response: Any = None


def default_model_configs() -> list[ModelConfig]:
    return [
        ModelConfig(
            provider_name=provider_name,
            model_id=str(values["model_id"]),
            base_url=str(values["base_url"]),
            api_key_env=str(values["api_key_env"]),
            supports_vision=bool(values["supports_vision"]),
        )
        for provider_name, values in PROVIDER_DEFAULTS.items()
    ]


def _config_path(path: str | Path | None) -> Path:
    return Path(path).expanduser().resolve() if path is not None else DEFAULT_CONFIG_PATH


def load_model_configs(path: str | Path | None = None) -> list[ModelConfig]:
    """Load configured models and create a complete starter config when missing."""
    config_path = _config_path(path)
    if not config_path.exists():
        save_model_configs(default_model_configs(), config_path)

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LLMConfigurationError(f"Could not read {config_path}: {exc}") from exc

    if isinstance(data, dict):
        raw_models = data.get("models")
    else:
        raw_models = data
    if not isinstance(raw_models, list) or not raw_models:
        raise LLMConfigurationError(
            f"{config_path} must contain a non-empty 'models' list."
        )

    configs = [
        ModelConfig.from_mapping(item, index)
        for index, item in enumerate(raw_models)
    ]
    labels = [config.selection_label.casefold() for config in configs]
    if len(labels) != len(set(labels)):
        raise LLMConfigurationError("models_config.json contains duplicate provider/model entries.")
    return configs


def save_model_configs(
    configs: Iterable[ModelConfig],
    path: str | Path | None = None,
) -> None:
    config_path = _config_path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "models": [config.to_mapping() for config in configs],
    }
    temporary_path = config_path.with_name(f"{config_path.name}.tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(config_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def upsert_model_config(
    configs: Iterable[ModelConfig],
    replacement: ModelConfig,
) -> list[ModelConfig]:
    """Update a provider's active model or append its first configuration."""
    updated: list[ModelConfig] = []
    replaced = False
    for config in configs:
        if config.provider_key == replacement.provider_key:
            if not replaced:
                updated.append(replacement)
                replaced = True
        else:
            updated.append(config)
    if not replaced:
        updated.append(replacement)
    return updated


def provider_key_environment(provider_name: str) -> str:
    provider_key = provider_name.strip().casefold()
    for known_provider, values in PROVIDER_DEFAULTS.items():
        if known_provider.casefold() == provider_key:
            return str(values["api_key_env"])
    return ""


def provider_default(provider_name: str) -> dict[str, Any]:
    for known_provider, values in PROVIDER_DEFAULTS.items():
        if known_provider.casefold() == provider_name.strip().casefold():
            return dict(values)
    raise LLMConfigurationError(f"Unsupported AI provider: {provider_name}")


class LLMRouter:
    """Send OpenAI-compatible chat/tool requests through LiteLLM."""

    def __init__(self, model_config: ModelConfig) -> None:
        self.model_config = model_config
        provider_key = model_config.provider_key
        if provider_key not in _PROVIDER_PREFIXES:
            raise LLMConfigurationError(
                f"Unsupported AI provider '{model_config.provider_name}'. "
                "Choose Gemini, Claude, OpenAI, DeepSeek, OpenRouter, or Ollama Local."
            )
        self.provider_prefix = _PROVIDER_PREFIXES[provider_key]
        self.model_name = self._model_name()

    @property
    def supports_vision(self) -> bool:
        return self.model_config.supports_vision

    def validate_credentials(self) -> None:
        if self.provider_prefix == "ollama":
            return
        env_name = self.model_config.api_key_env
        key = os.getenv(env_name, "").strip() if env_name else ""
        if key.casefold() in PLACEHOLDER_KEYS:
            key = ""
        if not key:
            raise LLMConfigurationError(
                f"Missing API key: set {env_name or 'api_key_env'} in .env "
                f"for {self.model_config.provider_name}."
            )

    def safe_error_message(self, error: BaseException) -> str:
        message = f"{type(error).__name__}: {error}"
        secrets: list[str] = []
        if self.model_config.api_key_env:
            configured_key = os.getenv(self.model_config.api_key_env, "").strip()
            if configured_key:
                secrets.append(configured_key)
        if self.provider_prefix == "gemini":
            gemini_single_key = os.getenv("GEMINI_API_KEY", "").strip()
            if gemini_single_key:
                secrets.append(gemini_single_key)
            gemini_keys = os.getenv("GEMINI_API_KEYS", "").replace("\n", ",").split(",")
            secrets.extend(key.strip().strip("\"'") for key in gemini_keys if key.strip())
        for secret in set(secrets):
            message = message.replace(secret, "[REDACTED]")
        return message

    def complete(
        self,
        messages: list[dict[str, Any]],
        function_declarations: Iterable[Any],
    ) -> NormalizedLLMResponse:
        self.validate_credentials()
        request: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": 0.2,
            "timeout": 60,
        }
        tools = self.openai_tools(function_declarations)
        if tools:
            request["tools"] = tools
            request["tool_choice"] = "auto"

        api_key = self._api_key()
        if api_key:
            request["api_key"] = api_key
        if self.model_config.base_url:
            request["api_base"] = self.model_config.base_url

        response = litellm.completion(**request)
        return self.normalize_openai_response(response)

    def openai_tools(self, function_declarations: Iterable[Any]) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for declaration in function_declarations:
            name = self._field(declaration, "name")
            if not isinstance(name, str) or not name:
                continue
            parameters = self._field(declaration, "parameters")
            schema = self._json_schema(parameters) if parameters is not None else {
                "type": "object",
                "properties": {},
            }
            tools.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": str(self._field(declaration, "description") or ""),
                    "parameters": schema,
                },
            })
        return tools

    @classmethod
    def normalize_openai_response(cls, response: Any) -> NormalizedLLMResponse:
        choices = cls._field(response, "choices")
        if not choices:
            raise LLMConfigurationError("The model returned no response choices.")
        message = cls._field(choices[0], "message")
        content = cls._field(message, "content")
        text = cls._content_text(content)
        calls: list[NormalizedToolCall] = []

        raw_calls = cls._field(message, "tool_calls") or []
        for index, tool_call in enumerate(raw_calls):
            function = cls._field(tool_call, "function")
            name = cls._field(function, "name")
            raw_arguments = cls._field(function, "arguments") or "{}"
            if not isinstance(name, str) or not name:
                raise LLMConfigurationError("The model returned a tool call without a function name.")
            if isinstance(raw_arguments, dict):
                arguments = raw_arguments
            else:
                try:
                    arguments = json.loads(raw_arguments)
                except (TypeError, json.JSONDecodeError) as exc:
                    raise LLMConfigurationError(
                        f"The model returned invalid JSON arguments for tool '{name}'."
                    ) from exc
            if not isinstance(arguments, dict):
                raise LLMConfigurationError(
                    f"The model returned non-object arguments for tool '{name}'."
                )
            call_id = cls._field(tool_call, "id") or f"call-{index + 1}"
            calls.append(NormalizedToolCall(str(call_id), name, arguments))

        legacy_call = cls._field(message, "function_call")
        if legacy_call is not None and not calls:
            name = cls._field(legacy_call, "name")
            raw_arguments = cls._field(legacy_call, "arguments") or "{}"
            try:
                arguments = raw_arguments if isinstance(raw_arguments, dict) else json.loads(raw_arguments)
            except (TypeError, json.JSONDecodeError) as exc:
                raise LLMConfigurationError("The model returned invalid legacy function arguments.") from exc
            if isinstance(name, str) and name and isinstance(arguments, dict):
                calls.append(NormalizedToolCall("legacy-call-1", name, arguments))

        return NormalizedLLMResponse(text=text, tool_calls=calls, raw_response=response)

    @classmethod
    def normalize_google_response(cls, response: Any) -> NormalizedLLMResponse:
        try:
            text = cls._field(response, "text") or ""
        except (AttributeError, ValueError):
            text = ""
        if not text:
            for candidate in cls._field(response, "candidates") or []:
                content = cls._field(candidate, "content")
                for part in cls._field(content, "parts") or []:
                    part_text = cls._field(part, "text")
                    if isinstance(part_text, str):
                        text += part_text
        calls: list[NormalizedToolCall] = []
        for index, function_call in enumerate(cls._field(response, "function_calls") or []):
            name = cls._field(function_call, "name")
            arguments = cls._field(function_call, "args") or {}
            if not isinstance(name, str) or not isinstance(arguments, dict):
                raise LLMConfigurationError("Gemini returned a malformed function call.")
            calls.append(NormalizedToolCall(f"gemini-call-{index + 1}", name, arguments))
        return NormalizedLLMResponse(text=str(text), tool_calls=calls, raw_response=response)

    def _model_name(self) -> str:
        prefix = self.provider_prefix
        model_id = self.model_config.model_id.strip()
        if model_id.startswith(f"{prefix}/"):
            return model_id
        return f"{prefix}/{model_id}"

    def _api_key(self) -> str:
        env_name = self.model_config.api_key_env
        if not env_name:
            return ""
        value = os.getenv(env_name, "").strip()
        return "" if value.casefold() in PLACEHOLDER_KEYS else value

    @classmethod
    def _json_schema(cls, schema: Any) -> dict[str, Any]:
        if hasattr(schema, "model_dump"):
            value = schema.model_dump(mode="json", exclude_none=True)
        elif isinstance(schema, dict):
            value = dict(schema)
        else:
            raise LLMConfigurationError(
                f"Cannot convert function parameter schema of type {type(schema).__name__}."
            )
        normalized = cls._normalize_schema_value(value)
        if not isinstance(normalized, dict):
            raise LLMConfigurationError("Function parameter schema must be a JSON object.")
        return normalized

    @classmethod
    def _normalize_schema_value(cls, value: Any) -> Any:
        if isinstance(value, dict):
            normalized: dict[str, Any] = {}
            for key, child in value.items():
                if key == "type" and isinstance(child, str):
                    normalized[key] = child.lower()
                else:
                    normalized[key] = cls._normalize_schema_value(child)
            return normalized
        if isinstance(value, list):
            return [cls._normalize_schema_value(item) for item in value]
        return value

    @staticmethod
    def _field(value: Any, name: str) -> Any:
        if isinstance(value, dict):
            return value.get(name)
        return getattr(value, name, None)

    @classmethod
    def _content_text(cls, content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            segments: list[str] = []
            for item in content:
                text = cls._field(item, "text")
                if isinstance(text, str):
                    segments.append(text)
            return "\n".join(segments)
        return ""
