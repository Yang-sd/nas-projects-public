import json
import unittest
from pathlib import Path


FRONTEND = Path(__file__).parents[1] / "frontend"


class FrontendSkeletonTest(unittest.TestCase):
    def test_frontend_package_and_routes_cover_control_plane_views(self):
        package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
        routes = (FRONTEND / "src" / "routes.ts").read_text(encoding="utf-8")
        self.assertIn("react", package["dependencies"])
        for path in ("/", "/jobs", "/models", "/workers", "/artifacts", "/settings"):
            self.assertIn(f'path: "{path}"', routes)
        self.assertTrue((FRONTEND / "src" / "main.tsx").is_file())
        self.assertTrue((FRONTEND / "tsconfig.json").is_file())


if __name__ == "__main__":
    unittest.main()
