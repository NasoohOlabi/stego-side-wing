from types import SimpleNamespace

import pytest

from workflows.errors import DecodeUnexpectedError
from workflows.pipelines import decode as decode_module
from workflows.pipelines.decode import DecodePipeline


@pytest.mark.parametrize("decode_temperature", [None, 0.0, 0.2])
def test_decoder_sampling_is_independent_of_writer_temperature(monkeypatch, decode_temperature):
    monkeypatch.setenv("WORKFLOW_STEGO_LLM_TEMPERATURE", "0.9")
    if decode_temperature is None:
        monkeypatch.delenv("WORKFLOW_DECODE_LLM_TEMPERATURE", raising=False)
    else:
        monkeypatch.setenv("WORKFLOW_DECODE_LLM_TEMPERATURE", str(decode_temperature))
    angles = [{"source_quote": "dental pulp", "tangent": "stem cells"}]
    captured = []

    def call_llm(**kwargs):
        captured.append(kwargs["temperature"])
        return "idx: 0"

    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[0]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=call_llm)
    assert pipeline.decode("Stem cells from dental pulp", angles, strict_mode=True) == 0
    assert captured == [0.0 if decode_temperature is None else decode_temperature]


def test_decode_returns_none_when_no_angles():
    pipeline = DecodePipeline.__new__(DecodePipeline)
    assert pipeline.decode("stego", []) is None


def test_first_ranked_index_shares_the_classifier_shortlist_without_model_calls():
    angles = [
        {"source_quote": "trucks", "tangent": "traffic"},
        {"source_quote": "solar panels", "tangent": "solar power"},
    ]
    results = [{"object": angle, "score": 0.6} for angle in angles]
    search = SimpleNamespace(semantic_search=lambda **kwargs: {"results": results})
    llm = SimpleNamespace(call_llm=lambda **kwargs: pytest.fail("unnecessary model request"))
    pipeline = DecodePipeline(backend=search, llm=llm)
    assert pipeline.first_ranked_index("solar power", angles) == 1
    assert pipeline.first_ranked_index("anything", []) is None
    results.clear()
    assert pipeline.first_ranked_index("solar power", angles) is None


def test_decode_prefers_labeled_idx_in_verbose_response():
    """Prose may contain other digits; idx: N should win."""
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
        {"source_quote": "q2", "tangent": "t2"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    verbose = "Step 1: consider candidates 0 1 2. Scores vary. The best match is angle 1. idx: 1"
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: verbose)

    assert pipeline.decode("message", angles) == 1


def test_decode_uses_llm_integer_when_valid_candidate():
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
        {"source_quote": "q2", "tangent": "t2"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "1")

    assert pipeline.decode("message", angles) == 1


def test_decode_interprets_rank_when_llm_returns_rank_not_index():
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
        {"source_quote": "q2", "tangent": "t2"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {
            "results": [{"object": angles[2]}, {"object": angles[0]}]
        }
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "1")

    assert pipeline.decode("message", angles) == 2


def test_decode_falls_back_to_top_semantic_match_when_llm_invalid():
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "not a number")

    assert pipeline.decode("message", angles) == 1


def test_decode_strict_mode_rejects_rank_fallback():
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
        {"source_quote": "q2", "tangent": "t2"},
        {"source_quote": "q3", "tangent": "t3"},
        {"source_quote": "q4", "tangent": "t4"},
        {"source_quote": "q5", "tangent": "t5"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[5]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "1")

    assert pipeline.decode("message", angles, strict_mode=True) is None


def test_decode_strict_mode_accepts_labeled_index():
    angles = [
        {"source_quote": "q0", "tangent": "t0"},
        {"source_quote": "q1", "tangent": "t1"},
    ]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "idx: 1")

    assert pipeline.decode("message", angles, strict_mode=True) == 1


def test_decode_strict_mode_ignores_index_inside_redacted_thinking():
    angles = [{"source_quote": f"q{index}", "tangent": f"t{index}"} for index in range(3)]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "<think>idx: 0</think>\nidx: 1")

    assert pipeline.decode("message", angles, strict_mode=True) == 1


def test_decode_strict_mode_rejects_index_when_response_is_only_redacted_thinking():
    angles = [{"source_quote": f"q{index}", "tangent": f"t{index}"} for index in range(2)]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: {"results": [{"object": angles[1]}]}
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "<think>idx: 0</think>")

    assert pipeline.decode("message", angles, strict_mode=True) is None


def test_decode_reranks_full_semantic_pool_before_applying_prompt_limit(monkeypatch):
    angles = [
        {"category": "other", "source_quote": "", "tangent": f"unrelated topic {i}"}
        for i in range(20)
    ]
    angles.append(
        {
            "category": "astronomy",
            "source_quote": "nebula telescope orbit",
            "tangent": "nebula telescope orbit",
        }
    )
    prompt_capture = SimpleNamespace(system_message="")

    class ControlledBackend:
        def semantic_search(self, *, text, objects, n):
            assert n == 21
            return {
                "results": [
                    {"object": angle, "score": 0.8 if index < 20 else 0.79}
                    for index, angle in enumerate(angles)
                ]
            }

    def respond(*, system_message, **kwargs):
        prompt_capture.system_message = system_message
        return "idx: 20"

    monkeypatch.setattr(decode_module, "get_workflow_decode_semantic_top_n", lambda: 20)
    pipeline = DecodePipeline(backend=ControlledBackend(), llm=SimpleNamespace(call_llm=respond))

    assert pipeline.decode("nebula telescope orbit", angles, strict_mode=True) == 20
    assert '"idx": 20' in prompt_capture.system_message


def test_decode_skips_invalid_and_duplicate_semantic_candidates(monkeypatch):
    angles = [
        {"source_quote": f"quote {index}", "tangent": f"tangent {index}"} for index in range(3)
    ]
    prompt_capture = SimpleNamespace(system_message="")

    class ControlledBackend:
        def semantic_search(self, *, text, objects, n):
            return {
                "results": [
                    {"object": angles[1], "score": 0.9},
                    {"object": angles[1], "score": 0.8},
                    None,
                ]
            }

    def respond(*, system_message, **kwargs):
        prompt_capture.system_message = system_message
        return "idx: 1"

    monkeypatch.setattr(decode_module, "get_workflow_decode_semantic_top_n", lambda: 20)
    pipeline = DecodePipeline(backend=ControlledBackend(), llm=SimpleNamespace(call_llm=respond))

    assert pipeline.decode("message", angles, strict_mode=True) == 1
    assert prompt_capture.system_message.count('"idx": 1') == 1


def test_decode_raises_on_unexpected_collaborator_failure():
    """An unanticipated failure (here: the backend itself raising) is not a "no match".

    Every designed no-match outcome returns None from its own point in decode() with its
    own warning log; this is the outer safety net for a bug or an unhandled collaborator
    failure, and should surface as itself rather than look identical to "no match found".
    """
    angles = [{"source_quote": "q0", "tangent": "t0"}]
    pipeline = DecodePipeline.__new__(DecodePipeline)
    pipeline.backend = SimpleNamespace(
        semantic_search=lambda text, objects, n: (_ for _ in ()).throw(RuntimeError("down"))
    )
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: "0")

    with pytest.raises(DecodeUnexpectedError, match="down"):
        pipeline.decode("message", angles)
