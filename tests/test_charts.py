from core.charts import allocation_png, cascade_png
from core.proposal import propose
from test_scoring import BAKERY, HUB, LEAF

PNG = b"\x89PNG"


def test_charts_are_png():
    p = propose([BAKERY, HUB], budget_usd=50_000)
    assert allocation_png(p).startswith(PNG) and cascade_png(p).startswith(PNG)


def test_charts_handle_no_grants():
    p = propose([LEAF], budget_usd=50_000)
    assert allocation_png(p).startswith(PNG) and cascade_png(p).startswith(PNG)
