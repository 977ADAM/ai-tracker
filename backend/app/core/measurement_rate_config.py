"""Optional local admission budgets; zero disables a dimension."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field


def _limit(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Лимиты RPM/TPM должны быть целыми неотрицательными числами")
    return value


@dataclass(frozen=True)
class RatePolicy:
    rpm: int = 0
    tpm: int = 0

    def __post_init__(self) -> None:
        _limit(self.rpm)
        _limit(self.tpm)


@dataclass(frozen=True)
class MeasurementRateConfig:
    model: RatePolicy = RatePolicy()
    sentiment: RatePolicy = RatePolicy()
    connections: Mapping[str, RatePolicy] = field(default_factory=dict)
    output_reserve: int = 4096

    def __post_init__(self) -> None:
        _limit(self.output_reserve)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> MeasurementRateConfig:
        prefix = "AI_TRACKER_MEASUREMENT_"

        def number(name: str, default: int = 0) -> int:
            raw = env.get(prefix + name, "").strip()
            try:
                return _limit(int(raw)) if raw else default
            except ValueError:
                raise ValueError(f"Некорректная настройка {prefix + name}") from None

        model = RatePolicy(number("MODEL_RPM"), number("MODEL_TPM"))
        sentiment = RatePolicy(number("SENTIMENT_RPM"), number("SENTIMENT_TPM"))
        try:
            data = json.loads(env.get(prefix + "CONNECTION_RATES", "").strip() or "{}")
            if not isinstance(data, dict):
                raise ValueError
            connections = {}
            for key, value in data.items():
                if not key.strip() or not isinstance(value, dict) or set(value) - {"rpm", "tpm"}:
                    raise ValueError
                connections[key] = RatePolicy(value.get("rpm", model.rpm), value.get("tpm", model.tpm))
        except (ValueError, TypeError):
            raise ValueError(f"Некорректная настройка {prefix}CONNECTION_RATES") from None
        return cls(model, sentiment, connections, number("TOKEN_OUTPUT_RESERVE", 4096))

    def estimate(self, *texts: str) -> int:
        # A deliberately simple local estimate, not the provider tokenizer.
        return sum(len(text.encode("utf-8")) for text in texts) + 256 + self.output_reserve
