from types import SimpleNamespace

from workflows.pipelines.gen_search_terms import GenSearchTermsPipeline


def test_parse_terms_handles_json_and_markdown_fences():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    parsed = pipeline._parse_terms('```json\n["a", "b"]\n```')
    assert parsed == ["a", "b"]


def test_parse_terms_extracts_embedded_array():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    parsed = pipeline._parse_terms('prefix text ["x", "y"] suffix')
    assert parsed == ["x", "y"]


def test_parse_terms_falls_back_to_lines():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    parsed = pipeline._parse_terms('one\n"two"\n[three]')
    assert parsed == ["one", "two", "three"]


def test_generate_returns_cached_terms_without_llm_call():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(
        call_llm=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("should not call"))
    )
    pipeline._get_cached_terms = lambda post_id, cache_identity: ["cached-1", "cached-2"]
    pipeline._cache_terms = lambda post_id, cache_identity, terms: None

    terms = pipeline.generate(post_id="p1", post_title="t", post_text="txt")
    assert terms == ["cached-1", "cached-2"]


def test_generate_parses_and_caches_llm_response():
    cached = []
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: '["term-a", "term-b"]')
    pipeline._get_cached_terms = lambda post_id, cache_identity: None
    pipeline._cache_terms = lambda post_id, cache_identity, terms: cached.append((post_id, terms))

    terms = pipeline.generate(post_id="p2", post_title="title", post_url="https://x")

    assert terms == ["term-a", "term-b"]
    assert cached == [("p2", ["term-a", "term-b"])]


def test_generate_returns_empty_list_on_llm_error():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(
        call_llm=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("llm down"))
    )
    pipeline._get_cached_terms = lambda post_id, cache_identity: None
    pipeline._cache_terms = lambda post_id, cache_identity, terms: None

    assert pipeline.generate(post_id="p3") == []


def test_preview_generation_includes_retry_metadata_on_llm_error():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(
        call_llm=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("llm down")),
        last_call_metadata={
            "retry_count": 2,
            "http_status": 503,
            "response_snippet": "Service Unavailable",
            "elapsed_ms": 1234,
        },
    )
    pipeline._get_cached_terms = lambda post_id, cache_identity: None
    pipeline._cache_terms = lambda post_id, cache_identity, terms: None

    report = pipeline.preview_generation(post_id="p4", post_title="title")

    assert report["terms"] == []
    assert report["error_kind"] == "RuntimeError"
    assert report["retry_count"] == 2
    assert report["http_status"] == 503
    assert report["response_snippet"] == "Service Unavailable"
    assert report["cache_hit"] is False
    assert report["cache_error"] is None


def test_preview_generation_carries_cache_error_metadata():
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(call_llm=lambda **kwargs: '["term-a"]', last_call_metadata={})
    pipeline._get_cached_terms = lambda post_id, cache_identity: None
    pipeline._cache_terms = lambda post_id, cache_identity, terms: None
    pipeline._last_cache_error = "cache root must be array"

    report = pipeline.preview_generation(post_id="p5", post_title="title")

    assert report["terms"] == ["term-a"]
    assert report["cache_error"] == "cache root must be array"
    assert report["cache_hit"] is False
    assert report["parse_mode"] == "json_array"


def test_preview_generation_caps_terms_but_caches_raw_terms(
    monkeypatch, clear_workflow_capacity_env
):
    cached = []
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = SimpleNamespace(model="dummy")
    pipeline.llm = SimpleNamespace(
        call_llm=lambda **kwargs: '["t1", "t2", "t3", "t4"]',
        last_call_metadata={},
    )
    pipeline._get_cached_terms = lambda post_id, cache_identity: None
    pipeline._cache_terms = lambda post_id, cache_identity, terms: cached.append((post_id, terms))
    monkeypatch.setenv("WORKFLOW_RESEARCH_MAX_TERMS", "2")

    report = pipeline.preview_generation(post_id="p6", post_title="title")

    assert report["terms"] == ["t1", "t2"]
    assert report["terms_raw_count"] == 4
    assert report["terms_capped"] is True
    assert report["max_terms"] == 2
    assert cached == [("p6", ["t1", "t2", "t3", "t4"])]


def test_sqlite_cache_identity_tracks_content_prompts_and_resolved_model(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    import workflows.pipelines.gen_search_terms as module

    config = SimpleNamespace(model="model-a", research_terms_db_path=Path(tmp_path / "terms.db"))
    monkeypatch.setattr(module, "get_config", lambda: config)
    system = {"text": "system-a"}
    user_prompt = {"prefix": "prompt-a"}
    monkeypatch.setattr(
        module, "format_gen_search_terms_user_prompt",
        lambda **kwargs: user_prompt["prefix"] + str(sorted(kwargs.items())),
    )
    provider_model = {"value": ("provider-a", "model-a")}
    monkeypatch.setattr(
        module, "get_prompts", lambda: SimpleNamespace(
            gen_search_terms=SimpleNamespace(system_template=system["text"])
        )
    )
    monkeypatch.setattr(
        module, "resolve_workflow_llm_provider_and_model", lambda _: provider_model["value"]
    )
    calls = []
    llm = SimpleNamespace(
        call_llm=lambda **kwargs: calls.append(kwargs) or '["term"]',
        last_call_metadata={},
    )
    pipeline = GenSearchTermsPipeline.__new__(GenSearchTermsPipeline)
    pipeline.config = config
    pipeline.llm = llm
    pipeline._log = module.logger.bind(component="test")
    pipeline._last_cache_error = None
    pipeline._last_parse_mode = None
    pipeline._sync_research_terms_cache_binding()

    base = {"post_id": "same-id", "post_title": "title", "post_text": "body"}
    for args in (base, {**base, "post_title": "changed title"}, {**base, "post_text": "changed body"}):
        assert pipeline.preview_generation(**args)["cache_hit"] is False
    user_prompt["prefix"] = "prompt-b"
    assert pipeline.preview_generation(**base)["cache_hit"] is False
    user_prompt["prefix"] = "prompt-a"
    system["text"] = "system-b"
    assert pipeline.preview_generation(**base)["cache_hit"] is False
    system["text"] = "system-a"
    provider_model["value"] = ("provider-b", "model-a")
    assert pipeline.preview_generation(**base)["cache_hit"] is False
    provider_model["value"] = ("provider-a", "model-b")
    assert pipeline.preview_generation(**base)["cache_hit"] is False
    provider_model["value"] = ("provider-a", "model-a")
    hit = pipeline.preview_generation(**base)
    assert hit["cache_hit"] is True
    assert hit["cache_identity"]
    assert len(calls) == 7
