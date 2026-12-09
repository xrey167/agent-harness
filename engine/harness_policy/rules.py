"""Rule registry and evaluation.

A rule is a function ``(config, event) -> Verdict | None`` registered under a rule id that exists
in the configuration's ``[rules.<group>]`` table, for the event kinds it handles. Its severity
comes from configuration: ``off`` skips it, ``warn`` turns a refusal into a warning, ``error``
keeps the rule's decision.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from harness_policy.config import Config
from harness_policy.model import Event, Verdict, combine

RuleFn = Callable[[Config, Event], "Verdict | None"]


@dataclass(frozen=True)
class Rule:
    id: str
    kinds: frozenset[str]
    fn: RuleFn


_REGISTRY: dict[str, Rule] = {}


def rule(rule_id: str, kinds: Iterable[str]) -> Callable[[RuleFn], RuleFn]:
    def register(fn: RuleFn) -> RuleFn:
        if rule_id in _REGISTRY:
            raise ValueError(f"rule {rule_id} registered twice")
        _REGISTRY[rule_id] = Rule(rule_id, frozenset(kinds), fn)
        return fn

    return register


def registered() -> dict[str, Rule]:
    return dict(_REGISTRY)


def unregister(rule_id: str) -> None:
    """For tests that register a rule of their own."""
    _REGISTRY.pop(rule_id, None)


def apply_severity(verdict: Verdict, severity: str) -> Verdict | None:
    if severity == "off" or verdict.decision == "allow":
        return None
    if severity == "warn" and verdict.decision in ("ask", "deny"):
        return Verdict("warn", verdict.rule, verdict.message, verdict.suggest)
    return verdict


def evaluate(config: Config, event: Event, rules: dict[str, Rule] | None = None) -> Verdict:
    """Run every enabled rule for the event's kind and combine their verdicts."""
    verdicts: list[Verdict] = []
    for item in (rules if rules is not None else _REGISTRY).values():
        if event.kind not in item.kinds:
            continue
        severity = config.severity(item.id)
        if severity == "off":
            continue
        try:
            result = item.fn(config, event)
        except Exception as exc:  # a broken rule must not let the call through silently
            result = Verdict("deny", item.id, f"rule failed: {type(exc).__name__}: {exc}")
            verdicts.append(result)
            continue
        if result is not None:
            kept = apply_severity(result, severity)
            if kept is not None:
                verdicts.append(kept)
    return combine(verdicts)
