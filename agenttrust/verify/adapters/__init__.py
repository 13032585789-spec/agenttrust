from .base import Adapter, AgentRun
from .mini import MiniAgent
from .reference import NoopAdapter, OracleAdapter

ADAPTERS = {"mini": MiniAgent, "oracle": OracleAdapter, "noop": NoopAdapter}


def get_adapter(name: str) -> Adapter:
    if name not in ADAPTERS:
        raise KeyError(f"unknown agent '{name}', known: {sorted(ADAPTERS)}")
    return ADAPTERS[name]()


__all__ = ["ADAPTERS", "Adapter", "AgentRun", "get_adapter"]
