"""Gemini 4 structured output adapter using langchain-google-genai 4.x."""

from __future__ import annotations

from typing import Any, Protocol, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from src.github_tools.models import BudgetExceededError
from src.guards.budget_guard import BudgetGuard

T = TypeVar("T", bound=BaseModel)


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
    """Gemini 4 client leaving `temperature` unset (defaults to 1.0)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        budget_guard: BudgetGuard,
    ) -> None:
        self.model: str = model
        self.budget_guard: BudgetGuard = budget_guard
        # Gemini 4 / langchain-google-genai 4.x rule: do NOT set temperature=0.7; leave unset.
        self._llm: ChatGoogleGenerativeAI = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            timeout=60,
            max_retries=2,
        )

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

        structured_llm = self._llm.with_structured_output(schema, include_raw=True)
        result = structured_llm.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
        )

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
