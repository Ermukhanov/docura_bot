import unittest
from handlers.main_menu import CHANNEL_URL, MainMenuHandler


class ChannelButtonTest(unittest.TestCase):
    def urls(self, rows):
        return [b.url for row in rows for b in row if b.url]

    def test_shown_to_kindergarten_staff_in_both_languages(self):
        menu = MainMenuHandler(None)
        for lang in ("ru", "kz"):
            self.assertIn(CHANNEL_URL, self.urls(menu._main_keyboard(lang, True, True)))

    def test_not_shown_on_first_screen_or_to_school(self):
        menu = MainMenuHandler(None)
        self.assertEqual(self.urls(menu._main_keyboard("ru", True, False)), [])
        self.assertEqual(self.urls(menu._main_keyboard("ru", False, True)), [])


if __name__ == "__main__":
    unittest.main()
