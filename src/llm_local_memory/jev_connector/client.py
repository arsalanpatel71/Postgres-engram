from __future__ import annotations

import logging

import httpx

from ..config import get_settings
from .models import ChoiceAnswer

log = logging.getLogger(__name__)

BASE_URL = "https://api.typesafe.ai"
_QUESTION_ID = "q"


class JevError(RuntimeError):
    pass


# Asks Jev one Choice question per call (POST /v1/systemone)
class JevClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = BASE_URL,
        timeout: float = 15.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = api_key or settings.typesafe_api_key
        if not self._api_key:
            raise RuntimeError("No Jev key. Set TYPESAFE_API_KEY in .env (see .env.example).")
        self._model = model or settings.jev_model
        self._http = http_client or httpx.Client(base_url=base_url, timeout=timeout)

    # Pick the best-fitting option for `state`
    def choice(self, *, state: str, instructions: str, criteria: dict[str, str]) -> ChoiceAnswer:
        body = {
            "model": self._model,
            "state": state,
            "questions": {
                _QUESTION_ID: {"type": "choice", "instructions": instructions, "criteria": criteria}
            },
        }
        log.info("Jev started: model=%s options=%d text=%r", self._model, len(criteria), state[:80])
        try:
            response = self._http.post(
                "/v1/systemone", json=body, headers={"Authorization": f"Bearer {self._api_key}"}
            )
        except httpx.HTTPError as exc:
            log.error("Jev failed: could not reach Jev (%s)", exc)
            raise JevError(f"Could not reach Jev: {exc}") from exc
        if response.status_code != 200:
            log.error("Jev failed: HTTP %s %s", response.status_code, response.text[:200])
            raise JevError(f"Jev returned HTTP {response.status_code}: {response.text[:300]}")
        try:
            answer = response.json()["answers"][_QUESTION_ID]
            result = ChoiceAnswer(
                choice=answer["choice"],
                probabilities={k: float(v) for k, v in answer["probabilities"].items()},
                confidence=float(answer["confidence"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            log.error("Jev failed: unexpected response %s", response.text[:200])
            raise JevError(f"Unexpected Jev response: {response.text[:300]}") from exc
        top = sorted(result.probabilities.items(), key=lambda kv: kv[1], reverse=True)[:3]
        log.info(
            "Jev successful: choice=%s confidence=%.2f top=%s",
            result.choice, result.confidence, ", ".join(f"{k}={v:.2f}" for k, v in top),
        )
        return result
