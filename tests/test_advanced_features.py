import unittest

from aiohttp.test_utils import TestClient, TestServer

from engine.matching import MatchingEngine
from server import app as app_module


class AdvancedFeatureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = app_module.ExchangeServer("admin-token", seed="test")
        self.server.teams = {
            "ADV": app_module.TeamInfo("ADV", "Advanced", "advanced", "adv-token"),
            "BEGIN": app_module.TeamInfo(
                "BEGIN", "Beginner", "beginner", "begin-token"
            ),
        }
        self.server.engine = MatchingEngine(["A"])
        self.server.engine.register_team("ADV", starting_cash=100000.0)
        self.server.engine.register_team("BEGIN", starting_cash=100000.0)
        self.server.round_state = "RUNNING"
        app_module.server = self.server

        self.client = TestClient(TestServer(app_module.create_app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    def _cookie(self, team_id):
        session_id = self.server.create_team_session(team_id)
        self.client.session.cookie_jar.update_cookies(
            {"team_session": session_id}
        )

    async def test_advanced_http_order_is_authenticated_and_allowed(self):
        self._cookie("ADV")
        response = await self.client.post(
            "/api/advanced/order",
            json={
                "order": {
                    "asset": "A",
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 1,
                    "price": 100,
                }
            },
        )
        self.assertEqual(response.status, 200)
        result = await response.json()
        self.assertIn("order_id", result)

    async def test_beginner_cannot_use_high_frequency_order(self):
        self._cookie("BEGIN")
        response = await self.client.post(
            "/api/advanced/order",
            json={
                "order": {
                    "asset": "A",
                    "side": "BUY",
                    "order_type": "MARKET",
                    "quantity": 1,
                }
            },
        )
        self.assertEqual(response.status, 403)

        result = await self.server.handle_order(
            "BEGIN",
            {
                "asset": "A",
                "side": "BUY",
                "order_type": "MARKET",
                "quantity": 1,
            },
            high_frequency=True,
        )
        self.assertIn("advanced-only", result["error"])

    async def test_high_frequency_order_preserves_round_lock(self):
        self._cookie("ADV")
        self.server.round_state = "PREPARED"
        response = await self.client.post(
            "/api/advanced/order",
            json={
                "order": {
                    "asset": "A",
                    "side": "BUY",
                    "order_type": "MARKET",
                    "quantity": 1,
                }
            },
        )
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["error"], "Round not running")

    async def test_editor_is_hidden_until_advanced_track_is_authenticated(self):
        with open("web/templates/team_v2.html", encoding="utf-8") as template_file:
            template = template_file.read()
        self.assertIn('id="advancedTab" hidden', template)
        self.assertIn("if (dashboardTrack !== 'advanced') return;", template)


if __name__ == "__main__":
    unittest.main()
