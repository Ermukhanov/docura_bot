"""Единственное место, где заданы цены Docura (в тенге), сроки и число педагогов в тарифе садика."""
TIER_PRICES = {"pro": 4990, "pro_promo": 2490, "pro_year": 29900, "max": 7490, "b2b": 14900, "b2b_year": 149000}
ORG_SEATS = 10  # при 25 педагогах расход на ИИ выше цены тарифа
_BASE = {"pro_promo": "pro", "pro_year": "pro", "b2b_year": "b2b"}


def base_tier(tier: str) -> str:
    """Тариф, который хранится у пользователя: годовой и акционный — тот же PRO или b2b."""
    return _BASE.get(tier, tier)


def tier_days(tier: str) -> int:
    return 365 if tier.endswith("_year") else 30
