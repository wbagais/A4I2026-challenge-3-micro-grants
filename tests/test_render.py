from core.proposal import propose
from core.render import memo
from test_scoring import BAKERY, HUB


def test_memo_is_short_and_asks_for_decision():
    text = memo(propose([BAKERY, HUB], budget_usd=50_000))
    assert text.startswith("**Proposal v1:** $25,000 of $50,000 in 1 grant(s)")
    assert "**Bakery**: $25,000. Protects 3 buyers, 1 suppliers (1 fragile)" in text
    assert "Runner-up: Wholesaler" in text and "Robust" in text
    assert text.endswith("Accept or decline? If you decline, tell me what to change.")
    assert len(text.splitlines()) <= 12
