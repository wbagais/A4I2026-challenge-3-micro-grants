from dataclasses import replace

from core.proposal import PLACEHOLDER_LIMITS, GrantLimits, propose
from core.scoring import Applicant, Path
from test_scoring import BAKERY, HUB, LEAF


def _seller(business_id: str, name: str, targets: list[str], intensity: float = 0.2, **kw) -> Applicant:
    return Applicant(
        business_id,
        name,
        tuple(Path("downstream", t, (intensity,), (business_id, t), (name, t)) for t in targets),
        **kw,
    )


def test_bakery_funded_hub_not():
    p = propose([HUB, BAKERY], budget_usd=50_000)
    assert [g.name for g in p.grants] == ["Bakery"]
    assert p.grants[0].amount_usd == PLACEHOLDER_LIMITS.max_usd
    assert p.runner_up.name == "Wholesaler" and "downstream reach" in p.runner_up.why_not
    assert p.reason.startswith("The rest of the budget is unspent") and "spend the whole budget" in p.reason


def test_overlap_is_not_double_counted():
    a = _seller("a", "A", ["x", "y", "z"])
    twin = _seller("b", "Twin", ["x", "y", "z"])
    other = _seller("c", "Other", ["q"])
    p = propose([a, twin, other], budget_usd=100_000)
    assert [g.name for g in p.grants] == ["A", "Other"]
    assert next(r for r in p.ranking if r["name"] == "Twin")["note"].startswith("its exposure overlaps")


def test_budget_split_and_stops_below_minimum_grant():
    p = propose([_seller("a", "A", ["x", "y"]), _seller("b", "B", ["q", "r"])], budget_usd=28_000)
    assert [g.amount_usd for g in p.grants] == [20_000]
    assert p.allocated_usd == 20_000 and "minimum grant" in p.reason


def test_budget_below_minimum_funds_no_one():
    p = propose([BAKERY], budget_usd=PLACEHOLDER_LIMITS.min_usd - 1)
    assert not p.grants and "minimum grant" in p.reason


def test_leaf_is_refused():
    p = propose([LEAF], budget_usd=50_000)
    assert not p.grants and "protects no one" in p.reason and p.runner_up is None


def test_cascade_lists_grantee_and_paths():
    p = propose([BAKERY], budget_usd=50_000)
    assert {(e.source, e.target) for e in p.edges} == {
        ("A", "cafe"),
        ("A", "deli"),
        ("cafe", "catering"),
        ("mill", "A"),
    }
    assert {n.id for n in p.nodes if n.role == "grantee"} == {"A"}
    assert next(n for n in p.nodes if n.id == "deli").fragile


def test_sensitivity_flags_a_weight_that_flips_the_pick():
    seller = _seller("a", "Seller", ["x"], intensity=0.3)
    buyer = Applicant("b", "Buyer", (Path("upstream", "y", (0.5,)),))  # 0.25 at upstream 0.5, 0.125 halved
    p = propose([seller, buyer], budget_usd=50_000)
    upstream = next(s for s in p.sensitivity if s.assumption == "upstream")
    assert upstream.changes_top and not p.robust


def test_robust_when_nothing_flips():
    assert propose([BAKERY, HUB], budget_usd=50_000).robust


def test_data_gaps_listed():
    gaps = propose([replace(LEAF, truncated=True)], budget_usd=50_000).data_gaps
    assert gaps["no tract data (need counted as 0)"] == ["Salon"]
    assert gaps["path limit hit (exposure may be understated)"] == ["Salon"]


def test_fully_spent_budget_has_no_leftover_note():
    p = propose([_seller("a", "A", ["x", "y", "z"]), _seller("b", "B", ["q", "r", "s"])], budget_usd=50_000)
    assert p.allocated_usd == 50_000 and p.reason is None


def test_officer_limits_size_the_grants():
    officer = GrantLimits.build(min_usd=5_000, max_usd=12_000)
    p = propose([BAKERY, _seller("b", "B", ["q"])], budget_usd=50_000, limits=officer)
    assert [g.amount_usd for g in p.grants] == [12_000, 10_000]  # 5k + 4x5k capped; 5k + 1x5k
    assert "Grant limits: $5,000 to $12,000 per business (set by the officer)" in p.assumptions


def test_placeholder_limits_are_labeled():
    p = propose([BAKERY], budget_usd=50_000)
    assert not (p.limits.min_from_officer or p.limits.max_from_officer)
    assert "Grant limits: $10,000 to $25,000 per business (placeholders, not program rules)" in p.assumptions


def test_one_limit_from_officer_other_placeholder():
    only_max = GrantLimits.build(max_usd=20_000)
    assert (only_max.min_usd, only_max.max_usd) == (10_000, 20_000)
    assert only_max.describe() == (
        "$10,000 minimum (placeholder, not a program rule) to $20,000 maximum (set by the officer) per business"
    )
    assert GrantLimits.build(max_usd=8_000).min_usd == 8_000  # placeholder min never above the officer's max
    assert (
        GrantLimits.build(min_usd=30_000).max_usd == 30_000
    )  # placeholder max never below the officer's min


def test_spend_all_funds_weak_links_and_flags_them():
    weak = _seller("w", "Weak Link", ["q"], intensity=0.02)  # reach 0.02: below the usual bar
    usual = propose([BAKERY, weak], budget_usd=50_000)
    assert [g.name for g in usual.grants] == ["Bakery"]
    assert usual.ranking[1]["note"] == "its failure would barely affect other businesses (weak supply links)"
    spent = propose([BAKERY, weak], budget_usd=50_000, spend_all=True)
    assert [(g.name, g.weak) for g in spent.grants] == [("Bakery", False), ("Weak Link", True)]
    assert spent.ranking[1]["note"].endswith("(weak supply links)") and spent.spend_all
    assert any("lowered at your request" in a for a in spent.assumptions)


def test_spend_all_still_skips_businesses_that_protect_no_one():
    p = propose([BAKERY, LEAF], budget_usd=50_000, spend_all=True)
    assert [g.name for g in p.grants] == ["Bakery"]


def test_risk_and_pagerank_never_change_the_picks():
    a, b = _seller("a", "A", ["x", "y", "z"]), _seller("b", "B", ["q"])
    plain = propose([a, b], budget_usd=50_000)
    loud = propose(
        [replace(a, risk_pct=1.0, rank_score=0.001), replace(b, risk_pct=90.0, rank_score=0.5)], 50_000
    )
    assert [r["score"] for r in loud.ranking] == [r["score"] for r in plain.ranking]
    assert [g.name for g in loud.grants] == [g.name for g in plain.grants]
    assert loud.data_gaps.get("no risk prediction") is None and plain.data_gaps["no risk prediction"] == [
        "A",
        "B",
    ]


def test_steps_record_the_funding_order_and_why_it_stopped():
    p = propose([HUB, BAKERY], budget_usd=50_000)
    assert [(s["name"], s["funded_usd"]) for s in p.steps] == [("Bakery", 25_000), ("Wholesaler", 0)]
    assert p.steps[-1]["stopped"] == "protects no business the grants do not already protect"
    assert [r["order"] for r in p.ranking] == [1, None]
