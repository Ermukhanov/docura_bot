import asyncio, unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from handlers.profile import ProfileHandler
from pricing import ORG_SEATS, TIER_PRICES, base_tier, tier_days


class PricingTests(unittest.TestCase):
    def test_periods_and_base_tiers(self):
        self.assertEqual([tier_days(t) for t in ("pro", "pro_promo", "max", "b2b", "pro_year", "b2b_year")], [30, 30, 30, 30, 365, 365])
        self.assertEqual({t: base_tier(t) for t in TIER_PRICES}, {"pro": "pro", "pro_promo": "pro", "pro_year": "pro", "max": "max", "b2b": "b2b", "b2b_year": "b2b"})
        self.assertLessEqual(ORG_SEATS, 10)

    def _choose(self, data, lang, subscribed=0):
        h = ProfileHandler.__new__(ProfileHandler)
        h.db = NS(get_user=AsyncMock(return_value={"lang": lang, "role": "kindergarten", "tier": "max" if subscribed else "free", "subscribed": subscribed, "free_used": 0}))
        q = NS(data=data, answer=AsyncMock(), edit_message_text=AsyncMock(), message=NS())
        ctx = NS(user_data={}, bot=NS())
        asyncio.run(h.callback(NS(callback_query=q, effective_user=NS(id=1)), ctx))
        return q.edit_message_text.call_args, ctx.user_data

    def test_every_button_opens_payment_with_its_own_price(self):
        for lang in ("ru", "kz"):
            call, _ = self._choose("prof_sub", lang)
            buttons = [b.callback_data for row in call.kwargs["reply_markup"].inline_keyboard for b in row if b.callback_data.startswith("prof_choose_")]
            self.assertEqual(buttons, ["prof_choose_pro_promo", "prof_choose_pro_year", "prof_choose_max", "prof_choose_b2b", "prof_choose_b2b_year"])
            for b in buttons:
                tier = b[len("prof_choose_"):]
                call, data = self._choose(b, lang)
                self.assertEqual(data["chosen_tier"], tier)
                text = call.args[0]
                self.assertIn(f"{TIER_PRICES[tier]:,}".replace(",", " "), text)
                self.assertEqual(tier.endswith("_year"), ("за год" in text) or ("жылына" in text))

    def test_subscriber_sees_the_price_he_will_be_charged(self):
        call, _ = self._choose("prof_sub", "ru", subscribed=1)
        button = call.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.callback_data, "prof_choose_pro")
        self.assertIn(str(TIER_PRICES["pro"]), button.text)


if __name__ == "__main__":
    unittest.main()
