import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FrontendAssetTests(unittest.TestCase):
    def test_dashboard_and_styles_are_present(self) -> None:
        markup = (PROJECT_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        styles = (
            PROJECT_ROOT / "frontend" / "static" / "app.css"
        ).read_text(encoding="utf-8")
        self.assertIn("Basketly", markup)
        self.assertIn(".button", styles)
        for form in ("login-form", "register-form", "password-form"):
            self.assertRegex(markup, rf'<form id="{form}"[^>]*method="post"')


if __name__ == "__main__":
    unittest.main()
