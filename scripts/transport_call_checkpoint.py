"""Resume the unfinished part of a single-attempt, single-sample transport evaluation."""

from __future__ import annotations

from collections import deque
from typing import Any

from workflows.utils.protocol_utils import stable_hash

Row = dict[str, Any]


def _pending_start(calls: list[Row], sent: int, received: int) -> int:
    if any(c["role"] not in {"generate", "validate", "receive"} for c in calls):
        raise ValueError("Unexpected call in the replication journal")
    if calls and calls[0]["role"] == "validate":
        raise ValueError("Validation without a preceding generator")
    generators = [i for i, call in enumerate(calls) if call["role"] == "generate"]
    receivers = [i for i, call in enumerate(calls) if call["role"] == "receive"]
    if (
        len(generators) == sent + 1
        and not received
        and not receivers
        and all(c["role"] == "validate" for c in calls[generators[-1] + 1 :])
    ):
        return generators[-1]
    if len(generators) == sent and len(receivers) in (received, received + 1):
        if receivers and receivers != list(range(len(calls) - len(receivers), len(calls))):
            raise ValueError("Noncontiguous receiver journal")
        return len(calls) - (len(receivers) - received)
    raise ValueError("Unreconciled live calls. Check the original logs before resuming.")


class PendingTurns:
    """Hold only successful turns logged after the last committed placement or receipt."""

    def __init__(self, calls: list[Row], turns: list[Row], *, sent: int, received: int) -> None:
        start = _pending_start(calls, sent, received)
        successful = [c for c in calls if c["success"]]
        if len(successful) != len(turns) or not all(c["success"] for c in calls[start:]):
            raise ValueError("Incomplete turn record or failed call during an interrupted step")
        self._queue: deque[tuple[Row, Row]] = deque()
        for call, turn in zip(successful, turns, strict=True):
            for key in ("model", "prompt_hash", "system_prompt_hash"):
                if call[key] != turn[key]:
                    raise ValueError("The live call log and model turns do not match")
        pending = len(calls) - start
        if pending:
            self._queue.extend(zip(calls[start:], turns[-pending:], strict=True))

    def __bool__(self) -> bool:
        return bool(self._queue)

    @property
    def is_reception(self) -> bool:
        return bool(self._queue) and self._queue[0][0]["role"] == "receive"

    def consume(
        self,
        role: str,
        prompt: str,
        system_message: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str:
        call, turn = self._queue[0]
        request = {
            "user_prompt": prompt,
            "system_message": system_message or "",
            "model": model,
            "provider": provider,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if call["role"] != role or any(turn[k] != v for k, v in request.items()):
            raise SystemExit("Unfinished model request changed. Refusing to regenerate it.")
        answer = _answer(call, turn)
        self._queue.popleft()
        return answer


def _answer(call: Row, turn: Row) -> str:
    """Accept only the plain local response format used by the replication protocol."""
    if (
        turn["provider"] != "lm_studio"
        or turn["endpoint"] != "http://127.0.0.1:8081/v1/chat/completions"
        or call.get("reasoning_effort") != "none"
        or call.get("reasoning_detected")
        or turn["thinking_chars"]
        or turn["retry_count"]
        or stable_hash(turn["user_prompt"]) != call["prompt_hash"]
        or stable_hash(turn["system_message"]) != call["system_prompt_hash"]
    ):
        raise SystemExit("Unverified model response in the pending checkpoint")
    answer = str(turn["assistant_response_raw"]).strip()
    if answer != turn["response"] or answer.startswith("<|channel|>"):
        raise SystemExit("Interrupted reply requires manual review of its response format")
    return answer
