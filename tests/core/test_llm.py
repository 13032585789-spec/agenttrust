import pytest

from agenttrust.core.guards import BudgetTripped, Guard, Limits
from agenttrust.core.llm import (
    FakeProvider,
    JSONOutputError,
    LLMClient,
    Price,
    ProviderError,
    extract_json,
)


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('result: {"a": 3} done') == {"a": 3}
    assert extract_json("[1, 2]") == [1, 2]
    with pytest.raises(JSONOutputError):
        extract_json("no json here")


def test_cost_accounting():
    p = FakeProvider(lambda m: "x" * 400, tokens_per_char=1.0)
    c = LLMClient(p, "m", {"m": Price(1.0, 10.0)})
    comp = c.complete("y" * 1000)
    assert comp.usage.input_tokens == 1000 and comp.usage.output_tokens == 400
    assert comp.cost_eur == pytest.approx((1000 * 1 + 400 * 10) / 1e6)
    assert c.total_cost_eur == pytest.approx(comp.cost_eur) and c.n_calls == 1


def test_refuses_unpriced_real_model():
    class Real:
        def complete(self, *a):
            return "", None

    with pytest.raises(ProviderError, match="no price"):
        LLMClient(Real(), "unknown-model").complete("hi")


def test_retry_then_success():
    state = {"n": 0}

    class Flaky:
        def complete(self, messages, model, system, max_tokens, temperature):
            state["n"] += 1
            if state["n"] < 3:
                raise ProviderError("429", retryable=True)
            return FakeProvider().complete(messages, model, system, max_tokens, temperature)

    sleeps = []
    c = LLMClient(Flaky(), "m", {"m": Price(0, 0)}, sleep=sleeps.append, backoff_s=1)
    c.complete("hi")
    assert state["n"] == 3 and sleeps == [1, 2]


def test_non_retryable_raises_immediately():
    class Bad:
        def complete(self, *a):
            raise ProviderError("401", retryable=False)

    c = LLMClient(Bad(), "m", {"m": Price(0, 0)}, sleep=lambda s: None)
    with pytest.raises(ProviderError, match="401"):
        c.complete("hi")


def test_complete_json_repairs_bad_output():
    replies = iter(["not json", '{"ok": "yes"}', '{"ok": true}'])
    p = FakeProvider(lambda m: next(replies))
    obj, _ = LLMClient(p, "m").complete_json("give json", schema={"ok": bool})
    assert obj == {"ok": True}
    assert len(p.calls) == 3
    assert "not valid" in p.calls[1][-1]["content"]


def test_complete_json_gives_up():
    p = FakeProvider(lambda m: "nope")
    with pytest.raises(JSONOutputError, match="gave up"):
        LLMClient(p, "m").complete_json("x", max_repairs=1)


def test_guard_charged_per_call():
    p = FakeProvider(lambda m: "x" * 1000, tokens_per_char=1.0)
    c = LLMClient(p, "m", {"m": Price(0, 100.0)})  # 0.1 EUR per call
    g = Guard(Limits(max_cost_eur=0.15))
    c.complete("a", guard=g)
    with pytest.raises(BudgetTripped):
        c.complete("b", guard=g)


def test_ollama_provider_against_stub_server():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from agenttrust.core.llm import OllamaProvider

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            assert body["messages"][0]["role"] == "system"
            out = json.dumps({"message": {"content": '{"tool": "finish"}'},
                              "prompt_eval_count": 12, "eval_count": 5}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = LLMClient(OllamaProvider(f"http://127.0.0.1:{srv.server_port}"), "qwen2.5-coder:7b")
    comp = c.complete("hi", system="sys")
    srv.shutdown()
    assert comp.text == '{"tool": "finish"}' and comp.usage.output_tokens == 5 and comp.cost_eur == 0
