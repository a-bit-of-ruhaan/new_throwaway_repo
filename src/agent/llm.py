"""Gemini 4 structured output adapter using langchain-google-genai 4.x."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from src.github_tools.models import BudgetExceededError
from src.guards.budget_guard import BudgetGuard
from src.logging_config import get_logger

T = TypeVar("T", bound=BaseModel)
_LOGGER = get_logger("agent.llm")

_FAILOVER_MARKERS: tuple[str, ...] = (
    "429",
    "resource_exhausted",
    "resourceexhausted",
    "quota",
    "rate limit",
    "ratelimit",
    "401",
    "403",
    "api key",
    "api_key",
    "permission_denied",
    "unauthenticated",
    "service_unavailable",
    "503",
    "504",
    "deadline_exceeded",
    "deadline exceeded",
    "timed out",
    "timeout",
)


class StructuredLLMClient(Protocol):
    """Protocol for structured LLM invocations returning `(parsed_model, tokens_used)`."""

    def invoke_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        estimated_tokens: int = 2000,
    ) -> tuple[T, int]:
        """Invoke the LLM and parse response strictly into `schema`."""
        ...


class GeminiLLMClient:
    """Gemini 4 client leaving `temperature` unset (defaults to 1.0) with backup key failover."""

    def __init__(
        self,
        api_key: str,
        model: str,
        budget_guard: BudgetGuard,
        backup_api_keys: Sequence[str] | None = None,
    ) -> None:
        self.model: str = model
        self.budget_guard: BudgetGuard = budget_guard
        raw_keys = [api_key, *(backup_api_keys or ())]
        ordered_keys: list[str] = []
        seen: set[str] = set()
        for candidate in raw_keys:
            cleaned = candidate.strip() if isinstance(candidate, str) else ""
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                ordered_keys.append(cleaned)
        if not ordered_keys:
            ordered_keys = [api_key]

        # Gemini 4 / langchain-google-genai 4.x rule: do NOT set temperature=0.7; leave unset.
        self._clients: list[tuple[str, ChatGoogleGenerativeAI]] = []
        for idx, key_val in enumerate(ordered_keys):
            slot = "primary" if idx == 0 else f"backup_{idx}"
            self._clients.append(
                (
                    slot,
                    ChatGoogleGenerativeAI(
                        model=model,
                        google_api_key=key_val,
                        timeout=120,
                        max_retries=1,
                    ),
                )
            )
        self._active_idx: int = 0
        self._llm: ChatGoogleGenerativeAI = self._clients[0][1]

    @staticmethod
    def _is_failover_error(exc: Exception) -> bool:
        text = f"{type(exc).__name__}: {exc}".lower()
        return any(marker in text for marker in _FAILOVER_MARKERS)

    @staticmethod
    def _extract_tokens(
        raw: Any,
        system_prompt: str,
        user_prompt: str,
        parsed: BaseModel,
    ) -> int:
        usage = getattr(raw, "usage_metadata", None)
        if isinstance(usage, dict):
            total = usage.get("total_tokens")
            if isinstance(total, int) and total > 0:
                return total
            inp = usage.get("input_tokens")
            out = usage.get("output_tokens")
            if isinstance(inp, int) and isinstance(out, int) and (inp + out) > 0:
                return inp + out
        elif usage is not None:
            total = getattr(usage, "total_tokens", None)
            if isinstance(total, int) and total > 0:
                return total
            inp = getattr(usage, "input_tokens", None)
            out = getattr(usage, "output_tokens", None)
            if isinstance(inp, int) and isinstance(out, int) and (inp + out) > 0:
                return inp + out

        return max(
            1,
            (len(system_prompt) + len(user_prompt) + len(parsed.model_dump_json())) // 4,
        )

    def invoke_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        estimated_tokens: int = 2000,
    ) -> tuple[T, int]:
        """Invoke Gemini with structured output enforcement and token budget accounting."""
        if not self.budget_guard.can_spend_tokens(estimated_tokens):
            raise BudgetExceededError(
                f"Token budget exceeded (spent={self.budget_guard.tokens_spent}, "
                f"max={self.budget_guard.max_tokens}, estimated={estimated_tokens})."
            )

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        last_exc: Exception | None = None
        total_clients = len(self._clients)
        for offset in range(total_clients):
            idx = (self._active_idx + offset) % total_clients
            slot, client = self._clients[idx]
            try:
                structured_llm = client.with_structured_output(schema, include_raw=True)
                result = structured_llm.invoke(messages)
                self._active_idx = idx
                self._llm = client
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if offset < total_clients - 1 and self._is_failover_error(exc):
                    _LOGGER.warning(
                        "gemini_key_failover",
                        extra={"failed_slot": slot, "error_type": type(exc).__name__},
                    )
                    continue
                raise
        else:
            assert last_exc is not None
            raise last_exc

        parsing_error = result.get("parsing_error") if isinstance(result, dict) else None
        parsed = result.get("parsed") if isinstance(result, dict) else None
        if parsing_error is not None or parsed is None:
            raise RuntimeError(
                f"Structured output parsing failed for {schema.__name__}: {parsing_error}"
            )

        raw = result.get("raw")
        tokens_used = self._extract_tokens(raw, system_prompt, user_prompt, parsed)
        self.budget_guard.record_tokens(tokens_used)
        return parsed, tokens_used
