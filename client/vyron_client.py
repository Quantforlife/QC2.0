"""
Vyron Exchange - Python Client Library
Simple bot interface for automated trading
"""
import asyncio
import json
import aiohttp
import websockets
from urllib.parse import urlparse
from typing import Dict, List, Callable, Optional


class VyronClient:
    """Client for connecting to Vyron Exchange"""
    
    def __init__(self, url: str, token: str):
        """
        Initialize client
        
        Args:
            url: WebSocket URL (e.g., ws://localhost:8000)
            token: Team authentication token
        """
        self.url = url
        self.token = token
        self.ws = None
        self.team_id = None
        self.team_name = None
        self.track = None
        self.http_url = None
        self.session_cookie = None
        self._http_session = None
        
        # Market data
        self.prices: Dict[str, float] = {}
        self.market_data: Dict = {}
        self.team_state: Dict = {}
        self.events: List[Dict] = []
        
        # Callbacks
        self.on_market_update: Optional[Callable] = None
        self.on_fill: Optional[Callable] = None
        
    async def connect(self):
        """Connect to the exchange"""
        parsed = urlparse(self.url)
        http_scheme = 'https' if parsed.scheme == 'wss' else 'http'
        http_url = f"{http_scheme}://{parsed.netloc}"
        self.http_url = http_url
        origin = http_url

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{http_url}/api/login/team",
                json={"token": self.token},
                headers={
                    "Origin": origin,
                    "X-VYRON-LOGIN": "1"
                }
            ) as response:
                if response.status != 200:
                    raise RuntimeError("Invalid team token")
                cookie = response.cookies.get('team_session')
                if not cookie:
                    raise RuntimeError("Login did not create a team session")
                session_cookie = f"team_session={cookie.value}"
                self.session_cookie = session_cookie

        ws_scheme = 'wss' if parsed.scheme == 'wss' else 'ws'
        uri = f"{ws_scheme}://{parsed.netloc}/ws/team"
        self.ws = await websockets.connect(
            uri,
            additional_headers={"Cookie": session_cookie}
        )
        print(f"Connected to {self.url}")
        
    async def _listen(self):
        """Listen for messages from server"""
        async for message in self.ws:
            data = json.loads(message)
            await self._handle_message(data)
            
    async def _handle_message(self, data: Dict):
        """Handle incoming message"""
        msg_type = data.get('type')
        
        if msg_type == 'CONNECTED':
            self.team_id = data['team_id']
            self.team_name = data['team_name']
            self.track = data.get('track')
            print(f"Authenticated as {self.team_name} ({self.team_id})")
            
        elif msg_type == 'MARKET_UPDATE':
            self.prices = data.get('prices', {})
            self.market_data = data.get('market_data', {})
            self.team_state = data.get('team_state', {})
            self.events = data.get('events', [])
            
            if self.on_market_update:
                await self.on_market_update(self)
                
        elif msg_type == 'FILLS':
            if self.on_fill:
                for fill in data.get('fills', []):
                    await self.on_fill(fill)
                    
        elif msg_type == 'FROZEN':
            print(f"⚠️  FROZEN: {data.get('reason')}")
            
    async def submit_order(self, asset: str, side: str, quantity: int, 
                          order_type: str = "LIMIT", price: Optional[float] = None) -> Dict:
        """
        Submit an order
        
        Args:
            asset: Asset symbol (A, B, C, D)
            side: BUY or SELL
            quantity: Number of shares
            order_type: LIMIT or MARKET
            price: Limit price (required for LIMIT orders)
            
        Returns:
            Order result dictionary
        """
        order = {
            "type": "ORDER",
            "order": {
                "asset": asset,
                "side": side.upper(),
                "order_type": order_type.upper(),
                "quantity": quantity,
                "price": price
            }
        }
        
        await self.ws.send(json.dumps(order))
        
        # Wait for result
        response = await self.ws.recv()
        result = json.loads(response)
        return result.get('result', {})

    async def submit_high_frequency_order(
        self,
        asset: str,
        side: str,
        quantity: int,
        order_type: str = "LIMIT",
        price: Optional[float] = None
    ) -> Dict:
        """Submit an authenticated advanced-team order over HTTP."""
        if not self.http_url or not self.session_cookie:
            raise RuntimeError("Client is not connected")
        if self.track != 'advanced':
            raise PermissionError("High-frequency trading is advanced-only")

        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession()

        payload = {
            "order": {
                "asset": asset,
                "side": side.upper(),
                "order_type": order_type.upper(),
                "quantity": quantity,
                "price": price
            }
        }
        async with self._http_session.post(
            f"{self.http_url}/api/advanced/order",
            json=payload,
            headers={"Cookie": self.session_cookie}
        ) as response:
            result = await response.json()
            if response.status != 200:
                raise RuntimeError(result.get('error', 'Order submission failed'))
            return result

    async def close(self):
        """Close the WebSocket and HTTP session."""
        if self.ws:
            await self.ws.close()
        if self._http_session and not self._http_session.closed:
            await self._http_session.close()
    
    def get_best_bid(self, asset: str) -> Optional[float]:
        """Get best bid price for an asset"""
        return self.market_data.get(asset, {}).get('best_bid')
    
    def get_best_ask(self, asset: str) -> Optional[float]:
        """Get best ask price for an asset"""
        return self.market_data.get(asset, {}).get('best_ask')
    
    def get_mid_price(self, asset: str) -> Optional[float]:
        """Get mid price (average of bid and ask)"""
        bid = self.get_best_bid(asset)
        ask = self.get_best_ask(asset)
        if bid and ask:
            return (bid + ask) / 2
        return self.prices.get(asset)
    
    def get_position(self, asset: str) -> int:
        """Get current position in an asset"""
        positions = self.team_state.get('positions', {})
        return positions.get(asset, {}).get('quantity', 0)
    
    def get_cash(self) -> float:
        """Get current cash balance"""
        return self.team_state.get('cash', 0)
    
    def get_total_value(self) -> float:
        """Get total portfolio value"""
        return self.team_state.get('total_value', 0)
    
    async def run(self):
        """Run the bot (connects and listens)"""
        await self.connect()
        try:
            await self._listen()
        finally:
            await self.close()


# Example bot: Simple mean reversion
class MeanReversionBot:
    """Example bot that trades mean reversion"""
    
    def __init__(self, client: VyronClient, asset: str = "A"):
        self.client = client
        self.asset = asset
        self.window_size = 10
        self.price_history: List[float] = []
        self.threshold = 0.02  # 2% deviation
        
    async def on_market_update(self, client: VyronClient):
        """Called on each market update"""
        price = client.prices.get(self.asset)
        if not price:
            return
            
        # Update history
        self.price_history.append(price)
        if len(self.price_history) > self.window_size:
            self.price_history.pop(0)
            
        if len(self.price_history) < self.window_size:
            return  # Not enough data
            
        # Calculate mean
        mean_price = sum(self.price_history) / len(self.price_history)
        deviation = (price - mean_price) / mean_price
        
        position = client.get_position(self.asset)
        
        # Trading logic
        if deviation < -self.threshold and position <= 0:
            # Price below mean, buy
            quantity = 10
            bid = client.get_best_bid(self.asset)
            if bid:
                try:
                    result = await client.submit_order(
                        asset=self.asset,
                        side="BUY",
                        quantity=quantity,
                        order_type="LIMIT",
                        price=bid + 0.01
                    )
                    if not result.get('error'):
                        print(f"BUY {quantity} {self.asset} @ {bid + 0.01}")
                except Exception as e:
                    print(f"Order failed: {e}")
                    
        elif deviation > self.threshold and position >= 0:
            # Price above mean, sell
            quantity = 10
            ask = client.get_best_ask(self.asset)
            if ask:
                try:
                    result = await client.submit_order(
                        asset=self.asset,
                        side="SELL",
                        quantity=quantity,
                        order_type="LIMIT",
                        price=ask - 0.01
                    )
                    if not result.get('error'):
                        print(f"SELL {quantity} {self.asset} @ {ask - 0.01}")
                except Exception as e:
                    print(f"Order failed: {e}")


# Example usage
async def main():
    import sys
    
    if len(sys.argv) < 3:
        print("Usage: python vyron_client.py <ws_url> <token>")
        print("Example: python vyron_client.py ws://localhost:8000 your_token_here")
        sys.exit(1)
    
    url = sys.argv[1]
    token = sys.argv[2]
    
    # Create client
    client = VyronClient(url, token)
    
    # Create bot
    bot = MeanReversionBot(client, asset="A")
    
    # Set callback
    client.on_market_update = bot.on_market_update
    
    # Run
    print("Starting bot...")
    await client.run()


if __name__ == "__main__":
    asyncio.run(main())
