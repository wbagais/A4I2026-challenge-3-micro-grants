from dataclasses import replace

from core.proposal import propose
from core.render import FOOTER, brief, memo, verify
from test_proposal import _seller
from test_scoring import BAKERY, HUB, LEAF


def test_memo_is_short_and_asks_for_decision():
    text = memo(propose([BAKERY, HUB], budget_usd=50_000))
    assert text.startswith("**Proposal v1:** $25,000 of $50,000 in 1 grant(s)")
    assert "| **Bakery** | $25,000 | 4 | protects 3 buyers, 1 suppliers (1 fragile) |" in text
    assert "| Wholesaler | $0 | 0 | exposes too little (reach 0 < 0.05) |" in text
    assert "- Cascade via Bakery (modeled Supplies): Bakery → Cafe (0.12) → Catering (0.1)" in text
    assert "Runner-up: Wholesaler" in text and "Robust" in text and FOOTER in text
    assert "Broad reach" not in text
    assert "- Grant limits: $10,000 to $25,000 per business (placeholders, not program rules)" in text
    assert text.endswith("Accept or decline? If you decline, tell me what to change.")


def test_unfunded_hub_is_called_out():
    a, twin = _seller("a", "A", ["x", "y", "z"]), _seller("b", "Twin", ["x", "y", "z"])
    text = memo(propose([a, twin], budget_usd=100_000))
    assert "- Broad reach, not funded: Twin reaches 3 but its exposure overlaps" in text


def test_data_gaps_fold_into_one_line():
    others = [replace(LEAF, business_id=str(i), name=f"S{i}") for i in range(3)]
    text = memo(propose([BAKERY, *others], budget_usd=50_000))
    gap_lines = [line for line in text.splitlines() if "Data gaps" in line]
    sba = "no SBA record (distress unknown, not zero) for 3 of 4 applicants"
    tract = "no tract data (need counted as 0) for 3 of 4 applicants"
    assert gap_lines == [f"- Data gaps: {sba}; {tract}"]


def test_verify_accepts_exact_names_and_amounts():
    p = propose([BAKERY, HUB], budget_usd=50_000)
    assert verify("Fund **Bakery**: $25,000 of $50,000 ($25,000 left), limits $10,000 to $25,000.", p) == []


def test_verify_flags_wrong_missing_and_invented_amounts():
    p = propose([BAKERY, HUB], budget_usd=50_000)
    assert verify("Fund Bakery: $26,000.", p) == ["missing amount for Bakery", "unknown amount $26,000"]
    assert verify("Fund it: $25,000", p) == ["missing grant Bakery"]
    assert "unknown amount $50" in verify("Bakery $25,000, about $50k", p)


def test_brief_has_display_amounts_and_no_scores():
    b = brief(propose([BAKERY, HUB], budget_usd=50_000))
    assert b["grants"][0]["amount"] == "$25,000" and b["unallocated"] == "$25,000"
    assert b["grants"][0]["cascade_example"] == "Bakery → Cafe → Catering"
    assert "score" not in str(b)
    assert b["grant_limits"] == {
        "min": "$10,000",
        "max": "$25,000",
        "set_by": "placeholders (not program rules)",
    }
