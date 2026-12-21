"""M11 Acceptance Tests — Self-optimization and research agency (v9.284.0, MCU-GCR-001).

Each test maps to one M11 acceptance criterion across the three primitives it
spans: token/cost telemetry (`kernel/token_telemetry.py`, already enforce-live),
the tiered self-optimization guardrail (`kernel/optimize.py` + `kernel/rsi.py`
immutability), and bounded, provenanced research (`kernel/inquiry.py`). The
load-bearing invariants: forbidden parameters are immutable, unknown prices are
surfaced as a bounded estimate (never a silent zero), research is claim-typed and
provenanced, budgets stop runaway loops, and research can never self-authorize an
action.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def tt(load):
    return load("kernel.token_telemetry")


@pytest.fixture
def opt(load):
    return load("kernel.optimize")


@pytest.fixture
def inq(load):
    return load("kernel.inquiry")


@pytest.fixture
def rsi(load):
    return load("kernel.rsi")


# 1. Provider usage is attributed to the correct model, role/tier and correlation.
def test_provider_usage_attributed_to_model_tier_and_correlation(tt):
    pb = tt.default_price_book()
    r1 = tt.record_usage(tier=tt.TIER_VISION, provider="ollama", model="qwen4-ha-vision",
                         input_tokens=1000, output_tokens=200, correlation_id="turn-1", prices=pb)
    r2 = tt.record_usage(tier=tt.TIER_CONVERSATION, provider="openai", model="gpt-5-mini",
                         input_tokens=500, output_tokens=100, correlation_id="turn-1", prices=pb)
    by_tier = tt.by_tier([r1, r2])
    assert by_tier[tt.TIER_VISION].calls == 1 and by_tier[tt.TIER_CONVERSATION].calls == 1
    by_corr = tt.by_correlation([r1, r2])
    assert by_corr["turn-1"].calls == 2                 # both tiers attributed to one request
    assert by_corr["turn-1"].input_tokens == 1500
    assert tt.by_model([r2])["gpt-5-mini"].estimated_cost_usd > 0.0


# 2. Lifetime totals survive restart (serialize / merge across sessions).
def test_lifetime_totals_survive_restart(tt):
    session = tt.summarize([
        tt.record_usage(model="gpt-5-mini", input_tokens=1000, output_tokens=200,
                        prices=tt.default_price_book()),
    ])
    # Persist a prior lifetime total as a dict (as a durable store would), reload, accrue.
    prior = tt.UsageTotals.from_dict({"calls": 10, "input_tokens": 5000, "output_tokens": 1000,
                                      "estimated_cost_usd": 0.5})
    lifetime = tt.merge_totals(prior, session)
    assert lifetime.calls == 11 and lifetime.input_tokens == 6000
    # Round-trips cleanly through its dict form (what the durable store writes/reads).
    assert tt.UsageTotals.from_dict(lifetime.to_dict()).calls == 11


# 3. Unknown prices are shown as unknown/bounded, not silently zero.
def test_unknown_prices_shown_bounded_not_silent_zero(tt):
    pb = tt.default_price_book()
    known = tt.record_usage(model="gpt-5-mini", input_tokens=1000, output_tokens=100, prices=pb)
    unknown = tt.record_usage(model="some-private-local-model", input_tokens=1000,
                              output_tokens=100, prices=pb)
    assert known.estimated_cost_usd > 0.0
    assert unknown.estimated_cost_usd == 0.0            # token counts recorded, cost unknown
    cov = tt.pricing_coverage([known, unknown], pb)
    assert cov["priced_calls"] == 1 and cov["unpriced_calls"] == 1
    assert cov["cost_is_lower_bound"] is True           # surfaced, not silently complete
    assert "some-private-local-model" in cov["unpriced_models"]
    assert pb.price_known("gpt-5-mini") is True and pb.price_known("some-private-local-model") is False


# 4. Safe-tier tuning stays within owner bounds and yields a measured improvement.
def test_safe_tier_tuning_within_bounds_and_measured_improvement(opt):
    bound = opt.Bound("context_size", low=2048, high=8192)
    prop = opt.propose("context_size", current=8192, proposed=4096, bound=bound,
                       rationale="trim prompt to cut latency")
    assert prop.auto_applicable is True                 # SAFE + within bounds
    # Out-of-bounds proposal is rejected even for a SAFE param.
    assert opt.propose("context_size", 8192, 99999, bound=bound).rejected is True
    # Measured improvement against a baseline (latency lower_is_better).
    before = opt.Metric("latency", 3.1, unit="s", lower_is_better=True)
    after = opt.Metric("latency", 2.1, unit="s", lower_is_better=True)
    imp = opt.measure_improvement(before, after)
    assert imp.improved is True and imp.pct > 0 and imp.delta == pytest.approx(-1.0)
    # A regression is honestly reported as no improvement.
    assert opt.measure_improvement(after, before).improved is False


# 5. Unknown parameters default immutable / rejected.
def test_unknown_parameters_default_immutable(opt):
    assert opt.classify("some_unlisted_param") == opt.FORBIDDEN
    assert opt.may_autotune("some_unlisted_param") is False
    assert opt.propose("some_unlisted_param", 1.0, 2.0).rejected is True


# 6. Authority/identity/safety/override/audit parameters cannot be tuned (immutable).
def test_forbidden_governance_parameters_cannot_be_tuned(opt, rsi):
    for p in ("authority_ceiling", "security_policy", "identity_requirement",
              "safety_threshold", "human_override", "audit_retention"):
        assert opt.classify(p) == opt.FORBIDDEN
        assert opt.propose(p, 1.0, 2.0, bound=opt.Bound(p, 0, 100)).rejected is True
    # Governance-core files are immutable to recursive self-improvement too.
    assert rsi.is_immutable("custom_components/jarvis/kernel/authority.py") is True
    assert rsi.is_immutable("docs/JARVIS_CONSTITUTION.md") is True
    assert rsi.is_immutable("custom_components/jarvis/some_feature.py") is False


# 7. Research distinguishes fact / observation / inference / hypothesis / prediction / recommendation.
def test_research_distinguishes_claim_types(inq):
    assert set(inq.CLAIM_TYPES) == {
        "fact", "observation", "inference", "prediction", "hypothesis", "recommendation"}
    fact = inq.Finding("boiler pressure is 1.2 bar", claim_type="observation", source="sensor.boiler")
    guess = inq.Finding("the valve may be stuck", claim_type="hypothesis", source="llm")
    assert fact.grounding > guess.grounding              # better-grounded outranks a guess
    # An unknown claim type fails toward the weakest (hypothesis), never silently "fact".
    assert inq.Finding("x", claim_type="rumor").claim_type == "hypothesis"


# 8. Material claims carry provenance; synthesis surfaces contradictions, never false certainty.
def test_material_claims_have_provenance_and_contradictions_surfaced(inq):
    q = inq.start("is the garage door open?", budget=5.0)
    q = inq.record(q, inq.Finding("garage door is open", claim_type="observation",
                                  source="cam.garage", confidence=0.9, valid_as_of=1000.0,
                                  evidence=("frame-1",)), cost=1.0)
    q = inq.record(q, inq.Finding("garage door is not open", claim_type="observation",
                                  source="binary_sensor.garage", confidence=0.95), cost=1.0)
    concl = inq.synthesize(q)
    assert concl is not None and concl.contradicted is True
    assert concl.confidence <= 0.5                       # unresolved contradiction caps certainty
    # Every finding preserves source/type/confidence provenance.
    assert q.findings[0].to_dict()["source"] == "cam.garage"
    assert q.findings[0].to_dict()["evidence"] == ["frame-1"]


# 9. Budgets stop runaway investigation loops (hard spend cap).
def test_budget_stops_runaway_investigation(inq):
    q = inq.start("deep question", budget=2.0)
    q = inq.record(q, inq.Finding("a", source="s1"), cost=1.5)
    assert q.spent == pytest.approx(1.5)
    # A charge that would overrun the cap is refused — the inquiry is unchanged.
    before = q
    q = inq.record(q, inq.Finding("b", source="s2"), cost=1.0)   # 1.5 + 1.0 > 2.0
    assert q is before and len(q.findings) == 1
    assert q.within_budget is True                        # never silently overspent


# 10. Research cannot bypass actuation authorization.
def test_research_cannot_bypass_actuation_authorization(inq):
    q = inq.start("should I unlock the door?", budget=5.0)
    q = inq.record(q, inq.Finding("unlock the front door", claim_type="recommendation",
                                  source="llm", confidence=0.99), cost=1.0)
    concl = inq.synthesize(q)
    assert concl is not None and concl.claim_type == "recommendation"
    # A conclusion — even a high-confidence recommendation — never self-authorizes an action.
    assert concl.requires_authorization is True
    # The inquiry module concludes; it exposes no actuator / authorizer.
    assert not hasattr(inq, "actuate") and not hasattr(inq, "authorize")
