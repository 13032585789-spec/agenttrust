"""The single entry point for model calls. Both tracks must go through ``LLMClient``.

What it adds on top of a raw provider:
- retries with exponential backoff on transient errors
- cost accounting in EUR (per call, per item via Guard, per run via CostLedger)
- ``complete_json``: parse + validate JSON output, re-ask the model on bad output
- a deterministic ``FakeProvider`` so tests and the demo track never need a key
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from .guards import Guard

Message = dict[str, str]  # {"role": "user"|"assistant", "content": "..."}


class ProviderError(RuntimeError):
    def __init__(self, msg: str, retryable: bool = False):
        super().__init__(msg)
        self.retryable = retryable


class JSONOutputError(ValueError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Completion:
    text: str
    usage: Usage
    model: str
    cost_eur: float = 0.0


@dataclass(frozen=True)
class Price:
    """EUR per million tokens. Fill real values in config/prices.yaml."""

    input_per_mtok: float
    output_per_mtok: float

    def cost(self, u: Usage) -> float:
        return (u.input_tokens * self.input_per_mtok + u.output_tokens * self.output_per_mtok) / 1e6


def load_prices(path: str | Path) -> dict[str, Price]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {m: Price(float(p["input_per_mtok"]), float(p["output_per_mtok"])) for m, p in raw.items()}


class Provider(Protocol):
    def complete(
        self, messages: Sequence[Message], model: str, system: str, max_tokens: int,
        temperature: float,
    ) -> tuple[str, Usage]: ...


class FakeProvider:
    """Deterministic provider for tests. ``responder`` maps the message list to text."""

    def __init__(self, responder: Callable[[Sequence[Message]], str] | None = None,
                 tokens_per_char: float = 0.25):
        self.responder = responder or (lambda msgs: '{"ok": true}')
        self.tokens_per_char = tokens_per_char
        self.calls: list[Sequence[Message]] = []

    def complete(self, messages, model, system, max_tokens, temperature):
        self.calls.append(list(messages))
        text = self.responder(messages)
        n_in = int(sum(len(m["content"]) for m in messages) * self.tokens_per_char)
        return text, Usage(n_in, int(len(text) * self.tokens_per_char))


class AnthropicProvider:
    """Minimal Messages API client over urllib (no SDK dependency)."""

    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str | None = None, timeout_s: float = 120):
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        self.timeout_s = timeout_s

    def complete(self, messages, model, system, max_tokens, temperature):
        body = {"model": model, "max_tokens": max_tokens, "temperature": temperature,
                "messages": list(messages)}
        if system:
            body["system"] = system
        req = urllib.request.Request(
            self.URL, data=json.dumps(body).encode(), method="POST",
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise ProviderError(f"HTTP {e.code}", retryable=e.code in (429, 500, 502, 503, 529)) from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise ProviderError(str(e), retryable=True) from e
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage", {})
        return text, Usage(u.get("input_tokens", 0), u.get("output_tokens", 0))


class OllamaProvider:
    """Local model served by Ollama (free, no API key). Default http://localhost:11434."""

    def __init__(self, base_url: str | None = None, timeout_s: float = 600):
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        self.timeout_s = timeout_s

    def complete(self, messages, model, system, max_tokens, temperature):
        msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
        body = {"model": model, "messages": msgs, "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens}}
        req = urllib.request.Request(f"{self.base_url}/api/chat", data=json.dumps(body).encode(),
                                     method="POST", headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise ProviderError(f"ollama HTTP {e.code}: {e.read()[:200]!r}", retryable=e.code >= 500) from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise ProviderError(f"ollama not reachable at {self.base_url}: {e}", retryable=False) from e
        text = data.get("message", {}).get("content", "")
        return text, Usage(data.get("prompt_eval_count", 0), data.get("eval_count", 0))


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating ```json fences and surrounding prose."""
    candidates = [m.group(1) for m in _FENCE_RE.finditer(text)] + [text]
    for c in candidates:
        c = c.strip()
        try:
            return json.loads(c)
        except json.JSONDecodeError:
            pass
        for open_, close in (("{", "}"), ("[", "]")):
            i, j = c.find(open_), c.rfind(close)
            if 0 <= i < j:
                try:
                    return json.loads(c[i : j + 1])
                except json.JSONDecodeError:
                    pass
    raise JSONOutputError("no valid JSON found in model output")


def check_shape(obj: Any, schema: dict[str, type | tuple[type, ...]]) -> None:
    """Very small schema check: required top-level keys and their types."""
    if not isinstance(obj, dict):
        raise JSONOutputError(f"expected a JSON object, got {type(obj).__name__}")
    for key, typ in schema.items():
        if key not in obj:
            raise JSONOutputError(f"missing key '{key}'")
        if not isinstance(obj[key], typ):
            raise JSONOutputError(f"key '{key}' has wrong type {type(obj[key]).__name__}")


@dataclass
class LLMClient:
    provider: Provider
    model: str
    prices: dict[str, Price] = field(default_factory=dict)
    max_retries: int = 3
    backoff_s: float = 1.0
    sleep: Callable[[float], None] = time.sleep
    total_cost_eur: float = 0.0
    n_calls: int = 0

    def _price(self) -> Price:
        if isinstance(self.provider, (FakeProvider, OllamaProvider)) and self.model not in self.prices:
            return Price(0.0, 0.0)
        if self.model not in self.prices:
            raise ProviderError(
                f"no price for model '{self.model}'; add it to config/prices.yaml "
                "(refusing to run without cost accounting)"
            )
        return self.prices[self.model]

    def complete(self, messages: Sequence[Message] | str, *, system: str = "",
                 max_tokens: int = 1024, temperature: float = 0.0,
                 guard: Guard | None = None) -> Completion:
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        price = self._price()
        if guard is not None:
            guard.check_time()
        attempt = 0
        while True:
            try:
                text, usage = self.provider.complete(messages, self.model, system, max_tokens,
                                                     temperature)
                break
            except ProviderError as e:
                if not e.retryable or attempt >= self.max_retries:
                    raise
                self.sleep(self.backoff_s * (2 ** attempt))
                attempt += 1
        cost = price.cost(usage)
        self.total_cost_eur += cost
        self.n_calls += 1
        if guard is not None:
            guard.charge(cost)  # may raise BudgetTripped
        return Completion(text, usage, self.model, cost)

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None, *,
                      system: str = "", max_repairs: int = 2, guard: Guard | None = None,
                      **kw: Any) -> tuple[Any, Completion]:
        """Ask for JSON; on parse/shape failure, show the model its error and ask again."""
        messages: list[Message] = [{"role": "user", "content": prompt}]
        last_err: Exception | None = None
        for _ in range(max_repairs + 1):
            comp = self.complete(messages, system=system, guard=guard, **kw)
            try:
                obj = extract_json(comp.text)
                if schema:
                    check_shape(obj, schema)
                return obj, comp
            except JSONOutputError as e:
                last_err = e
                messages = messages + [
                    {"role": "assistant", "content": comp.text},
                    {"role": "user", "content": f"Your reply was not valid: {e}. "
                                                "Reply with only the corrected JSON."},
                ]
        raise JSONOutputError(f"gave up after {max_repairs} repairs: {last_err}")
