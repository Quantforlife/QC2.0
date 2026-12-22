import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer

from engine.matching import MatchingEngine
from server import app as app_module


class ExchangeFeatureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = app_module.ExchangeServer("test-admin-token", seed="test")
        self.server.teams = {
            "ADV": app_module.TeamInfo("ADV", "Advanced", "advanced", "test-adv"),
            "BEGIN": app_module.TeamInfo(
                "BEGIN", "Beginner", "beginner", "test-begin"
            ),
            "MM": app_module.TeamInfo("MM", "Market Maker", "advanced", "test-mm"),
        }
        self.server.engine = MatchingEngine(["A"])
        for team_id in self.server.teams:
            self.server.engine.register_team(team_id, starting_cash=100000.0)
        self.server.engine.positions["MM"]["A"].quantity = 1000
        self.server.candle_store = app_module.CandleStore(["A"])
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

    async def _order(
        self,
        team_id,
        side,
        quantity,
        price,
        *,
        request_id=None,
        order_type="LIMIT",
    ):
        order = {
            "asset": "A",
            "side": side,
            "order_type": order_type,
            "quantity": quantity,
        }
        if price is not None:
            order["price"] = price
        return await self.server.handle_order(
            team_id, order, request_id=request_id
        )

    async def _close(self, team_id, request_id=None):
        return await self.server.handle_close_position(
            team_id, "A", request_id=request_id
        )

    async def _buy_and_seed_position(self, quantity=10, buy_price=100):
        await self._order("MM", "SELL", quantity, buy_price)
        return await self._order("ADV", "BUY", quantity, buy_price)

    async def test_buy_then_close_reports_realized_pnl(self):
        await self._buy_and_seed_position()
        await self._order("MM", "BUY", 10, 120)

        result = await self._close("ADV")

        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 0
        )
        state = self.server.engine.get_team_state("ADV", {"A": 120})
        self.assertEqual(state["realised_pnl"], 200.0)

    async def test_partial_close_fills_part_then_remainder(self):
        await self._buy_and_seed_position()
        await self._order("MM", "BUY", 5, 120)

        partial = await self._close("ADV")

        self.assertEqual(partial["remaining"], 5)
        self.assertEqual(sum(f["quantity"] for f in partial["fills"]), 5)
        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 5
        )

        await self._order("MM", "BUY", 5, 120)
        remainder = await self._close("ADV")
        self.assertEqual(remainder["remaining"], 0)
        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 0
        )

    async def test_over_sell_returns_insufficient_inventory_without_state_change(self):
        before = self.server.engine.snapshot()

        result = await self._order("ADV", "SELL", 1, 100)

        self.assertEqual(result["error"], "Insufficient inventory")
        after = self.server.engine.snapshot()
        self.assertEqual(after["cash"], before["cash"])
        self.assertEqual(after["positions"], before["positions"])

    async def test_same_team_fill_is_net_zero_for_accounting(self):
        self.server.engine.register_team("SELF", starting_cash=1000.0)
        position = self.server.engine.positions["SELF"]["A"]
        position.quantity = 10
        position.average_entry_price = 100.0

        buy = self.server.engine.submit_order(
            "SELF", "A", "BUY", "LIMIT", 10, 90.0
        )
        sell = self.server.engine.submit_order(
            "SELF", "A", "SELL", "LIMIT", 10, 90.0
        )

        self.assertEqual(buy["remaining"], 10)
        self.assertEqual(sell["remaining"], 0)
        self.assertEqual(self.server.engine.cash["SELF"], 1000.0)
        self.assertEqual(position.quantity, 10)
        self.assertEqual(position.average_entry_price, 100.0)
        self.assertEqual(position.realised_pnl, 0.0)

    async def test_short_selling_is_not_allowed(self):
        result = await self._order("ADV", "SELL", 2, 100)

        self.assertEqual(result["error"], "Insufficient inventory")
        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 0
        )

    async def test_duplicate_request_id_does_not_double_fill_or_close(self):
        await self._order("MM", "SELL", 10, 100)
        buy = await self._order(
            "ADV", "BUY", 10, 100, request_id="buy-1"
        )
        duplicate_buy = await self._order(
            "ADV", "BUY", 10, 100, request_id="buy-1"
        )
        self.assertEqual(duplicate_buy, buy)
        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 10
        )

        await self._order("MM", "BUY", 10, 120)
        close = await self._close("ADV", request_id="close-1")
        duplicate_close = await self._close(
            "ADV", request_id="close-1"
        )
        self.assertEqual(duplicate_close, close)
        self.assertEqual(
            self.server.engine.positions["ADV"]["A"].quantity, 0
        )

    async def test_simultaneous_engine_orders_preserve_state(self):
        await self._order("MM", "SELL", 100, 100)
        team_ids = [f"T{i}" for i in range(10)]
        for team_id in team_ids:
            self.server.engine.register_team(team_id, starting_cash=1000.0)

        async def submit(team_id):
            return await asyncio.to_thread(
                self.server.engine.submit_order,
                team_id,
                "A",
                "BUY",
                "LIMIT",
                10,
                100,
            )

        results = await asyncio.gather(*(submit(team_id) for team_id in team_ids))

        self.assertTrue(all("error" not in result for result in results))
        for team_id in team_ids:
            self.assertEqual(self.server.engine.cash[team_id], 0.0)
            self.assertEqual(
                self.server.engine.positions[team_id]["A"].quantity, 10
            )

    async def test_reconnect_receives_market_history_with_current_candles(self):
        await self._buy_and_seed_position(quantity=3)
        await self.server._broadcast_market_update({
            "time": 1,
            "prices": {"A": 100},
            "events": [],
        })
        self._cookie("ADV")

        first = await self.client.ws_connect("/ws/team")
        await first.receive_json()
        await first.receive_json()
        await first.close()

        second = await self.client.ws_connect("/ws/team")
        await second.receive_json()
        await second.receive_json()
        history = await asyncio.wait_for(second.receive_json(), timeout=1)
        while history.get("type") != "MARKET_HISTORY":
            history = await asyncio.wait_for(second.receive_json(), timeout=1)

        self.assertIn("A", history["candles"])
        self.assertTrue(history["candles"]["A"]["1"])
        await second.close()

    async def test_overlapping_reconnect_does_not_remove_new_socket(self):
        self._cookie("ADV")
        first = await self.client.ws_connect("/ws/team")
        await first.receive_json()
        await first.receive_json()
        await first.receive_json()
        first_server_ws = self.server.connections["ADV"]

        second = await self.client.ws_connect("/ws/team")
        await second.receive_json()
        await second.receive_json()
        await second.receive_json()
        second_server_ws = self.server.connections["ADV"]

        await first.close()
        await asyncio.sleep(0.05)
        self.assertIsNot(first_server_ws, second_server_ws)
        self.assertIs(self.server.connections["ADV"], second_server_ws)
        await second.close()

    async def test_insufficient_funds_does_not_submit_order(self):
        self.server.engine.cash["ADV"] = 100.0

        result = await self._order("ADV", "BUY", 2, 100)

        self.assertEqual(result["error"], "Insufficient cash")
        self.assertEqual(self.server.engine.cash["ADV"], 100.0)

    async def test_track_permissions_and_advanced_cancel(self):
        self._cookie("BEGIN")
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
        self.assertEqual(response.status, 403)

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
        order_id = (await response.json())["order_id"]
        self.assertTrue(await self.server.handle_cancel("ADV", order_id))

    async def test_leaderboard_uses_realized_pnl_after_close(self):
        await self._buy_and_seed_position()
        await self._order("MM", "BUY", 10, 120)
        await self._close("ADV")

        state = self.server.engine.get_team_state("ADV", {"A": 120})
        leaderboard = self.server._get_leaderboard({"A": 120})
        entry = next(item for item in leaderboard if item["team_id"] == "ADV")

        self.assertEqual(state["total_pnl"], 200.0)
        self.assertEqual(entry["value"], 100200.0)

    async def test_open_order_appears_and_cancel_removes_it(self):
        result = await self._order("ADV", "BUY", 2, 90)

        state = self.server.engine.get_team_state("ADV", {"A": 100})
        open_orders = state["open_orders"]
        self.assertIn(result["order_id"], [o["order_id"] for o in open_orders])
        self.assertTrue(await self.server.handle_cancel("ADV", result["order_id"]))
        state = self.server.engine.get_team_state("ADV", {"A": 100})
        open_orders = state["open_orders"]
        self.assertNotIn(result["order_id"], [o["order_id"] for o in open_orders])

    async def test_candle_store_updates_all_timeframes_from_actual_fills(self):
        await self._buy_and_seed_position(quantity=3)
        await self.server._broadcast_market_update({
            "time": 1,
            "prices": {"A": 100},
            "events": [],
        })

        for interval in (1, 5, 15, 60):
            candles = self.server.candle_store.snapshot()["A"][str(interval)]
            self.assertTrue(candles)
            self.assertEqual(candles[-1][5], 3)
            self.assertEqual(candles[-1][1], 100)
            self.assertEqual(candles[-1][2], 100)
            self.assertEqual(candles[-1][3], 100)
            self.assertEqual(candles[-1][4], 100)

    async def test_live_provider_failure_falls_back_to_simulation(self):
        self.server.round_state = "IDLE"
        self.server.live_markets = True
        with patch(
            "server.app.fetch_live_prices",
            new=AsyncMock(side_effect=RuntimeError("provider unavailable"))
        ):
            await self.server.prepare_round("P")

        self.assertEqual(self.server.live_market_status, "simulation")
        self.assertIsNotNone(self.server.simulator)

    async def test_live_markets_false_does_not_fetch(self):
        self.server.round_state = "IDLE"
        self.server.live_markets = False
        fetch = AsyncMock()
        with patch("server.app.fetch_live_prices", new=fetch):
            await self.server.prepare_round("P")

        fetch.assert_not_called()
        self.assertEqual(self.server.live_market_status, "simulation")


if __name__ == "__main__":
    unittest.main()
