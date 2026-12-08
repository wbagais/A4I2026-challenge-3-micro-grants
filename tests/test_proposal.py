from dataclasses import replace

from core.proposal import BASE_GRANT, MAX_GRANT, propose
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
    assert p.grants[0].amount_usd == MAX_GRANT
    assert p.runner_up.name == "Wholesaler" and "downstream reach" in p.runner_up.why_not
    assert "new reach" in p.reason


def test_overlap_is_not_double_counted():
    a = _seller("a", "A", ["x", "y", "z"])
    twin = _seller("b", "Twin", ["x", "y", "z"])
    other = _seller("c", "Other", ["q"])
    p = propose([a, twin, other], budget_usd=100_000)
    assert [g.name for g in p.grants] == ["A", "Other"]


def test_budget_split_and_stops_below_minimum_grant():
    p = propose([_seller("a", "A", ["x", "y"]), _seller("b", "B", ["q", "r"])], budget_usd=28_000)
    assert [g.amount_usd for g in p.grants] == [20_000]
    assert p.allocated_usd == 20_000 and "minimum grant" in p.reason


def test_budget_below_minimum_funds_no_one():
    p = propose([BAKERY], budget_usd=BASE_GRANT - 1)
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
    assert "No tract data for Salon: need counted as 0" in gaps
    assert "Path limit hit for Salon: exposure may be understated" in gaps
