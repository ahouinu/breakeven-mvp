from breakeven_mvp.pricing.mapping import MODEL_MAP, CatalogueRef, catalogue_ref

# The model each fixture config reports, route prefix removed (docs/PRD.md §3).
FIXTURE_MODELS = {
    "claude-opus-4-7",
    "gemini-3.5-flash",
    "deepseek-v4-pro",
    "qwen3.7-max",
    "gpt-5.4-2026-03-05",
    "claude-sonnet-4-6",
    "gpt-5-2025-08-07",
}


def test_every_fixture_model_has_a_decision() -> None:
    assert MODEL_MAP.keys() >= FIXTURE_MODELS


def test_claude_resolves_only_to_anthropic() -> None:
    for model, ref in MODEL_MAP.items():
        if model.startswith("claude-"):
            assert ref is not None and ref.provider == "anthropic"


def test_dated_snapshots_resolve_to_the_family_price() -> None:
    assert catalogue_ref("gpt-5.4-2026-03-05") == CatalogueRef(provider="openai", model="gpt-5.4")


def test_reseller_only_and_unknown_models_are_unpriced() -> None:
    assert catalogue_ref("qwen3.7-max") is None
    assert catalogue_ref("not-a-model") is None
