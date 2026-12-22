"""
Vyron Exchange - Main Server
Serves web UI and handles WebSocket connections
"""
import os
import sys
import csv
import io
import json
import time
import asyncio
import hashlib
import math
import secrets
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote
from typing import Dict, List, Set, Optional
from dataclasses import dataclass, asdict

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

import aiohttp
from aiohttp import web, ContentTypeError, WSMsgType

from engine.matching import MatchingEngine
from engine.simulation import MARKET_SYMBOLS, RoundSimulator, create_round_config
from engine.robots import RobotManager

LIVE_MARKET_SYMBOLS = MARKET_SYMBOLS


def _validate_live_prices(prices: Dict[str, float], assets) -> Dict[str, float]:
    """Validate a provider response and return only requested assets."""
    validated = {}
    for asset in assets:
        try:
            price = float(prices[asset])
        except (KeyError, TypeError, ValueError):
            raise RuntimeError(f"Live market data missing {asset}")
        if not math.isfinite(price) or price <= 0:
            raise RuntimeError(f"Live market data has an invalid price for {asset}")
        validated[asset] = price
    return validated


async def _fetch_binance(session, assets, base_url: str) -> Dict[str, float]:
    symbols = [LIVE_MARKET_SYMBOLS[asset] for asset in assets]
    query = quote(json.dumps(symbols, separators=(',', ':')), safe='')
    async with session.get(
        f'{base_url}/api/v3/ticker/price?symbols={query}'
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        payload = await response.json()
    if not isinstance(payload, list):
        raise RuntimeError("invalid response")
    by_symbol = {}
    for item in payload:
        if not isinstance(item, dict):
            raise RuntimeError("invalid entry")
        symbol = item.get('symbol')
        by_symbol[symbol] = item.get('price')
    prices = {
        asset: by_symbol[LIVE_MARKET_SYMBOLS[asset]]
        for asset in assets
    }
    return _validate_live_prices(prices, assets)


async def _fetch_binance_com(session, assets) -> Dict[str, float]:
    return await _fetch_binance(session, assets, 'https://api.binance.com')


async def _fetch_binance_us(session, assets) -> Dict[str, float]:
    return await _fetch_binance(session, assets, 'https://api.binance.us')


async def _fetch_coinbase(session, assets) -> Dict[str, float]:
    async with session.get(
        'https://api.coinbase.com/v2/exchange-rates?currency=USD'
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        payload = await response.json()
    rates = payload.get('data', {}).get('rates', {})
    symbols = {'A': 'BTC', 'B': 'ETH', 'C': 'SOL', 'D': 'XRP'}
    prices = {}
    for asset in assets:
        try:
            prices[asset] = 1.0 / float(rates[symbols[asset]])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            raise RuntimeError(f"missing or invalid {symbols[asset]} rate")
    return _validate_live_prices(prices, assets)


async def _fetch_kraken(session, assets) -> Dict[str, float]:
    async with session.get(
        'https://api.kraken.com/0/public/Ticker'
        '?pair=XBTUSD,ETHUSD,SOLUSD,XRPUSD'
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        payload = await response.json()
    result = payload.get('result', {})
    aliases = {
        'A': ('XXBTZUSD', 'XBTUSD'),
        'B': ('XETHZUSD', 'ETHUSD'),
        'C': ('SOLUSD',),
        'D': ('XXRPZUSD', 'XRPUSD'),
    }
    prices = {}
    for asset in assets:
        ticker = next(
            (result[name] for name in aliases[asset] if name in result),
            None
        )
        if (not isinstance(ticker, dict)
                or not isinstance(ticker.get('c'), list)
                or not ticker['c']):
            raise RuntimeError(f"missing or invalid {asset} ticker")
        prices[asset] = ticker['c'][0]
    return _validate_live_prices(prices, assets)


async def _fetch_coingecko(session, assets) -> Dict[str, float]:
    async with session.get(
        'https://api.coingecko.com/api/v3/simple/price'
        '?ids=bitcoin,ethereum,solana,ripple&vs_currencies=usd'
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        payload = await response.json()
    ids = {'A': 'bitcoin', 'B': 'ethereum', 'C': 'solana', 'D': 'ripple'}
    prices = {}
    for asset in assets:
        try:
            prices[asset] = payload[ids[asset]]['usd']
        except (KeyError, TypeError):
            raise RuntimeError(f"missing or invalid {ids[asset]} price")
    return _validate_live_prices(prices, assets)


LIVE_MARKET_PROVIDERS = (
    ('Binance.com', _fetch_binance_com),
    ('Binance US', _fetch_binance_us),
    ('Coinbase', _fetch_coinbase),
    ('Kraken', _fetch_kraken),
    ('CoinGecko', _fetch_coingecko),
)


async def fetch_live_prices(assets):
    """Fetch live prices through an ordered provider chain."""
    timeout = aiohttp.ClientTimeout(total=5)
    errors = []
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for provider_name, provider in LIVE_MARKET_PROVIDERS:
            try:
                return await provider(session, assets)
            except Exception as exc:
                errors.append(f"{provider_name}: {exc}")
    raise RuntimeError(
        "Live market data: all providers failed (" + "; ".join(errors) + ")"
    )


@dataclass
class TeamInfo:
    team_id: str
    team_name: str
    track: str  # "beginner" or "advanced"
    token: str


class CandleStore:
    """In-memory OHLCV history for the active round."""

    TIMEFRAMES = (1, 5, 15, 60)
    MAX_CANDLES = 500

    def __init__(self, assets=None):
        self._candles = {
            asset: {str(tf): [] for tf in self.TIMEFRAMES}
            for asset in (assets or [])
        }

    def update(
        self,
        timestamp: float,
        prices: Dict[str, float],
        fills: List[Dict]
    ):
        fill_volumes = {asset: 0 for asset in prices}
        for fill in fills:
            asset = fill.get('asset')
            if asset in fill_volumes:
                try:
                    fill_volumes[asset] += float(fill.get('quantity', 0))
                except (TypeError, ValueError):
                    pass

        for asset, price in prices.items():
            asset_candles = self._candles.setdefault(
                asset,
                {str(tf): [] for tf in self.TIMEFRAMES}
            )
            try:
                close = float(price)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(close) or close <= 0:
                continue

            for timeframe in self.TIMEFRAMES:
                bucket = int(float(timestamp) // timeframe) * timeframe
                candles = asset_candles[str(timeframe)]
                if candles and candles[-1][0] == bucket:
                    candle = candles[-1]
                    candle[2] = max(candle[2], close)
                    candle[3] = min(candle[3], close)
                    candle[4] = close
                    candle[5] += fill_volumes[asset]
                elif not candles or candles[-1][0] < bucket:
                    candles.append([
                        bucket, close, close, close, close,
                        fill_volumes[asset]
                    ])
                    if len(candles) > self.MAX_CANDLES:
                        del candles[:-self.MAX_CANDLES]

    def snapshot(self) -> Dict:
        return {
            asset: {
                str(tf): [list(candle) for candle in candles[str(tf)]]
                for tf in self.TIMEFRAMES
            }
            for asset, candles in self._candles.items()
        }


class ExchangeServer:
    """Main exchange server"""
    
    def __init__(
        self,
        admin_token: str,
        seed: Optional[str] = None,
        live_markets: bool = False
    ):
        self.admin_token = admin_token
        self.seed = seed or secrets.token_hex(16)
        self.seed_fingerprint = hashlib.sha256(self.seed.encode()).hexdigest()[:16]
        self.live_markets = live_markets
        self.last_error: Optional[str] = None
        
        # Teams
        self.teams: Dict[str, TeamInfo] = {}
        self.team_tokens: Dict[str, str] = {}  # token -> team_id
        self.team_sessions: Dict[str, tuple] = {}
        self.admin_sessions: Dict[str, float] = {}
        self.login_attempts: Dict[str, List[float]] = {}
        self.session_ttl = 8 * 60 * 60
        
        # WebSocket connections
        self.connections: Dict[str, web.WebSocketResponse] = {}  # team_id -> ws
        self.admin_ws: Optional[web.WebSocketResponse] = None
        self.board_ws: Set[web.WebSocketResponse] = set()
        
        # Exchange state
        self.engine: Optional[MatchingEngine] = None
        self.simulator: Optional[RoundSimulator] = None
        self.robots: Optional[RobotManager] = None
        
        self.current_round: Optional[str] = None
        self.round_state = "IDLE"  # IDLE, PREPARED, RUNNING, PAUSED, ENDED
        self.round_start_time = 0
        self.paused_at = 0
        
        # Scoring
        self.scores: Dict[str, Dict] = {}  # team_id -> round scores
        self.peak_values: Dict[str, float] = {}  # team_id -> peak value
        self.worst_drawdowns: Dict[str, float] = {}  # team_id -> worst DD
        
        # Safety limits
        self.rate_limits: Dict[str, list] = {}  # team_id -> [timestamps]
        self.high_frequency_rate_limits: Dict[str, list] = {}
        self.frozen_teams: Set[str] = set()

        # Server-side action serialization and duplicate request handling
        self.operation_lock = asyncio.Lock()
        self.request_cache: Dict[str, OrderedDict] = {}
        self.candle_store: Optional[CandleStore] = None
        self.live_market_status = "simulation"
        self.seen_fill_ids: Set[str] = set()
        
        # Event loop
        self.loop_task: Optional[asyncio.Task] = None
        self.running = False
        
    def register_teams_from_csv(self, csv_path: str):
        """Load teams from CSV file"""
        import csv
        with open(csv_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                team_id = row['team_id']
                team_name = row['team_name']
                track = row.get('track', 'advanced').lower()
                login_code = row.get('login_code', '').strip()
                token = login_code or self._generate_token(team_id)
                if not token or token in self.team_tokens:
                    raise ValueError(f"Duplicate or missing login code for team {team_id}")
                
                team = TeamInfo(
                    team_id=team_id,
                    team_name=team_name,
                    track=track,
                    token=token
                )
                self.teams[team_id] = team
                self.team_tokens[token] = team_id
                
        print(f"Loaded {len(self.teams)} teams")
        
    def _generate_token(self, team_id: str) -> str:
        """Generate deterministic token from seed and team_id"""
        combined = f"{self.seed}:{team_id}"
        return hashlib.sha256(combined.encode()).hexdigest()[:32]

    def verify_team_token(self, token: str) -> Optional[str]:
        """Return the team for a valid token using constant-time comparison."""
        if not isinstance(token, str) or not token.strip():
            return None
        candidate = token.strip()
        for stored_token, team_id in self.team_tokens.items():
            if (secrets.compare_digest(stored_token, candidate)
                    or secrets.compare_digest(
                        stored_token.upper(),
                        candidate.upper()
                    )):
                return team_id
        return None

    def verify_admin_token(self, token: str) -> bool:
        """Return whether an admin token is valid."""
        if not isinstance(token, str):
            return False
        return secrets.compare_digest(self.admin_token, token)

    def credentials_csv(self, base_url: str) -> str:
        """Generate a sensitive login credential CSV for an authenticated admin."""
        output = io.StringIO(newline='')
        writer = csv.writer(output, lineterminator='\n')
        writer.writerow([
            'role', 'team_id', 'team_name', 'track', 'login_token', 'login_link'
        ])
        for team_id, team in self.teams.items():
            writer.writerow([
                'team',
                team_id,
                team.team_name,
                team.track,
                team.token,
                f"{base_url}/#t={team.token}"
            ])
        writer.writerow([
            'admin',
            'ADMIN',
            'Administrator',
            '',
            self.admin_token,
            f"{base_url}/admin"
        ])
        return output.getvalue()

    def create_team_session(self, team_id: str) -> str:
        session_id = secrets.token_urlsafe(32)
        self.team_sessions[session_id] = (team_id, time.time() + self.session_ttl)
        return session_id

    def resolve_team_session(self, session_id: Optional[str]) -> Optional[str]:
        if not session_id:
            return None
        record = self.team_sessions.get(session_id)
        if not record:
            return None
        team_id, expires_at = record
        if time.time() >= expires_at:
            self.team_sessions.pop(session_id, None)
            return None
        return team_id

    def create_admin_session(self) -> str:
        session_id = secrets.token_urlsafe(32)
        self.admin_sessions[session_id] = time.time() + self.session_ttl
        return session_id

    def resolve_admin_session(self, session_id: Optional[str]) -> bool:
        if not session_id:
            return False
        expires_at = self.admin_sessions.get(session_id)
        if expires_at is None:
            return False
        if time.time() >= expires_at:
            self.admin_sessions.pop(session_id, None)
            return False
        return True

    def revoke_session(self, session_id: Optional[str]):
        if session_id:
            self.team_sessions.pop(session_id, None)
            self.admin_sessions.pop(session_id, None)

    def allow_login_attempt(self, remote: Optional[str]) -> bool:
        """Throttle login attempts per remote address."""
        key = remote or "unknown"
        now = time.time()
        attempts = [timestamp for timestamp in self.login_attempts.get(key, [])
                    if now - timestamp < 60]
        if len(attempts) >= 5:
            self.login_attempts[key] = attempts
            return False
        attempts.append(now)
        self.login_attempts[key] = attempts
        return True
    
    async def prepare_round(self, round_name: str):
        """Prepare a new round"""
        if self.round_state != "IDLE":
            raise ValueError("Cannot prepare: round in progress")
            
        config = create_round_config(round_name)
        self.last_error = None
        initial_prices = None
        self.live_market_status = "simulation"
        if self.live_markets:
            try:
                initial_prices = await fetch_live_prices(config['assets'])
                self.live_market_status = "live"
            except RuntimeError:
                initial_prices = None
        
        # Create engine
        self.engine = MatchingEngine(config['assets'])
        self.engine.register_house_market_maker()
        
        # Register teams
        for team_id in self.teams:
            self.engine.register_team(team_id, starting_cash=100000.0)
            
        # Create simulator
        seed_int = int(hashlib.md5(f"{self.seed}:{round_name}".encode()).hexdigest(), 16) % (2**31)
        self.simulator = RoundSimulator(
            round_name=round_name,
            assets=config['assets'],
            duration=config['duration'],
            seed=seed_int,
            initial_prices=initial_prices
        )
        
        # Create robots
        if config['bots_allowed']:
            self.robots = RobotManager(config['assets'], config)
            for robot in self.robots.robots:
                self.engine.register_team(robot.robot_id if hasattr(robot, 'robot_id') else f"ROBOT_{id(robot)}", 
                                        starting_cash=1000000.0)
        
        # Reset state
        self.current_round = round_name
        self.round_state = "PREPARED"
        self.scores = {team_id: {} for team_id in self.teams}
        self.peak_values = {team_id: 100000.0 for team_id in self.teams}
        self.worst_drawdowns = {team_id: 0.0 for team_id in self.teams}
        self.frozen_teams = set()
        self.candle_store = CandleStore(config['assets'])
        self.seen_fill_ids = set()
        self.request_cache = {}
        
        await self._broadcast_state()
        
        return {"status": "prepared", "round": round_name, "config": config}
    
    async def start_round(self):
        """Start the prepared round"""
        if self.round_state != "PREPARED":
            raise ValueError("Round not prepared")
            
        self.round_state = "RUNNING"
        self.round_start_time = time.time()
        
        # Start event loop
        self.running = True
        self.loop_task = asyncio.create_task(self._market_loop())
        
        await self._broadcast_state()
        
        return {"status": "started"}
    
    async def pause_round(self):
        """Pause the running round"""
        if self.round_state != "RUNNING":
            raise ValueError("Round not running")
            
        self.round_state = "PAUSED"
        self.paused_at = time.time()
        await self._broadcast_state()
        
        return {"status": "paused"}
    
    async def resume_round(self):
        """Resume paused round"""
        if self.round_state != "PAUSED":
            raise ValueError("Round not paused")
            
        self.round_state = "RUNNING"
        # Adjust start time to account for pause
        pause_duration = time.time() - self.paused_at
        self.round_start_time += pause_duration
        
        await self._broadcast_state()
        
        return {"status": "resumed"}
    
    async def end_round(self):
        """End the current round"""
        if self.round_state not in ["RUNNING", "PAUSED"]:
            raise ValueError("No active round")
            
        self.running = False
        if self.loop_task and self.loop_task is not asyncio.current_task():
            self.loop_task.cancel()
            
        self.round_state = "ENDED"
        
        # Calculate final scores
        await self._calculate_scores()
        await self._broadcast_state()
        
        return {"status": "ended", "scores": self.scores}
    
    async def reset(self):
        """Reset to idle state"""
        self.running = False
        if self.loop_task:
            self.loop_task.cancel()
            
        self.round_state = "IDLE"
        self.current_round = None
        self.engine = None
        self.simulator = None
        self.robots = None
        self.candle_store = None
        self.live_market_status = "simulation"
        self.seen_fill_ids = set()
        self.request_cache = {}
        
        await self._broadcast_state()
        
        return {"status": "reset"}
    
    async def _market_loop(self):
        """Main market simulation loop"""
        try:
            while self.running and self.round_state == "RUNNING":
                tick_start = time.time()
                
                # Advance simulator
                live_prices = None
                self.live_market_status = "simulation"
                if self.live_markets:
                    try:
                        live_prices = await fetch_live_prices(self.simulator.assets)
                        self.live_market_status = "live"
                    except RuntimeError:
                        live_prices = None
                sim_state = self.simulator.tick(live_prices)
                
                # Get robot orders
                if self.robots:
                    prices = sim_state['prices']
                    market_data = self.engine.get_market_data()
                    robot_orders = self.robots.get_robot_orders(market_data, prices)
                    
                    # Submit robot orders
                    for order in robot_orders:
                        try:
                            self.engine.submit_order(**order)
                        except Exception as e:
                            print(f"Robot order failed: {e}")
                
                # Check freeze conditions
                await self._check_freeze_conditions(sim_state['prices'])

                # Keep house liquidity available for every asset.
                for asset, mid_price in sim_state['prices'].items():
                    self.engine.ensure_market_liquidity(
                        asset,
                        mid_price,
                        spread=0.01,
                        quantity=1_000_000
                    )
                
                # Broadcast market update
                await self._broadcast_market_update(sim_state)
                
                # Check if round complete
                if self.simulator.is_complete():
                    await self.end_round()
                    break
                
                # Sleep to maintain 1 tick/second
                elapsed = time.time() - tick_start
                sleep_time = max(0, 1.0 - elapsed)
                await asyncio.sleep(sleep_time)
                
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.running = False
            self.round_state = "ENDED"
            self.last_error = str(e)
            await self._broadcast_state()
    
    async def _check_freeze_conditions(self, prices: Dict[str, float]):
        """Check and apply freeze rules"""
        freeze_threshold = 0.05  # 5% drawdown
        
        for team_id in self.teams:
            if team_id in self.frozen_teams:
                continue
                
            state = self.engine.get_team_state(team_id, prices)
            current_value = state.get('total_value', 100000.0)
            
            # Update peak
            if current_value > self.peak_values[team_id]:
                self.peak_values[team_id] = current_value
            
            # Calculate drawdown
            peak = self.peak_values[team_id]
            drawdown = (peak - current_value) / peak if peak > 0 else 0
            
            if drawdown > self.worst_drawdowns[team_id]:
                self.worst_drawdowns[team_id] = drawdown
            
            # Freeze if threshold exceeded
            if drawdown > freeze_threshold:
                self.frozen_teams.add(team_id)
                await self._send_to_team(team_id, {
                    "type": "FROZEN",
                    "reason": f"Drawdown {drawdown*100:.1f}% exceeds {freeze_threshold*100:.1f}%"
                })
    
    async def handle_order(
        self,
        team_id: str,
        order_data: Dict,
        high_frequency: bool = False,
        request_id=None
    ) -> Dict:
        """Handle order submission from team"""
        async with self.operation_lock:
            cached = self._cached_request(team_id, request_id)
            if cached is not None:
                return cached

            if team_id in self.frozen_teams:
                result = {"error": "Team is frozen due to drawdown"}
            elif self.round_state != "RUNNING":
                result = {"error": "Round not running"}
            elif high_frequency and self.teams[team_id].track != 'advanced':
                result = {"error": "High-frequency trading is advanced-only"}
            else:
                order_type = order_data.get('order_type')
                if self.teams[team_id].track != 'advanced' and order_type != 'MARKET':
                    result = {"error": "Beginner teams may submit MARKET orders only"}
                elif (self.teams[team_id].track == 'advanced'
                      and order_type not in ('LIMIT', 'MARKET')):
                    result = {"error": "Advanced teams may submit LIMIT or MARKET orders"}
                else:
                    now = time.time()
                    limits = (
                        self.high_frequency_rate_limits
                        if high_frequency else self.rate_limits
                    )
                    limit = 50 if high_frequency else 5
                    limits.setdefault(team_id, [])
                    limits[team_id] = [
                        t for t in limits[team_id] if now - t < 1.0
                    ]
                    if len(limits[team_id]) >= limit:
                        result = {
                            "error": f"Rate limit exceeded ({limit} orders/second)"
                        }
                    else:
                        limits[team_id].append(now)
                        try:
                            result = self.engine.submit_order(
                                team_id=team_id,
                                asset=order_data['asset'],
                                side=order_data['side'],
                                order_type=order_type,
                                quantity=order_data['quantity'],
                                price=order_data.get('price')
                            )
                        except Exception as e:
                            result = {"error": str(e)}

            self._cache_request(team_id, request_id, result)

        if result.get('fills'):
            await self._send_to_team(team_id, {
                "type": "FILLS",
                "fills": result['fills']
            })
        return result

    def _cached_request(self, team_id: str, request_id) -> Optional[Dict]:
        if request_id is None:
            return None
        try:
            hash(request_id)
        except TypeError:
            return None
        cache = self.request_cache.get(team_id)
        if cache is not None and request_id in cache:
            cache.move_to_end(request_id)
            return cache[request_id]
        return None

    def _cache_request(self, team_id: str, request_id, result: Dict):
        if request_id is None:
            return
        try:
            hash(request_id)
        except TypeError:
            return
        cache = self.request_cache.setdefault(team_id, OrderedDict())
        cache[request_id] = result
        cache.move_to_end(request_id)
        while len(cache) > 1000:
            cache.popitem(last=False)

    async def handle_cancel(
        self,
        team_id: str,
        order_id: str,
        request_id=None
    ) -> Dict:
        async with self.operation_lock:
            cached = self._cached_request(team_id, request_id)
            if cached is not None:
                return cached
            if team_id in self.frozen_teams:
                result = {"error": "Team is frozen due to drawdown"}
            elif self.round_state != "RUNNING":
                result = {"error": "Round not running"}
            elif self.teams[team_id].track != 'advanced':
                result = {"error": "Order cancellation is advanced-only"}
            else:
                result = {
                    "cancelled": self.engine.cancel_order(team_id, order_id)
                }
            self._cache_request(team_id, request_id, result)
            return result

    async def handle_close_position(
        self,
        team_id: str,
        asset: str,
        request_id=None
    ) -> Dict:
        async with self.operation_lock:
            cached = self._cached_request(team_id, request_id)
            if cached is not None:
                return cached
            if team_id in self.frozen_teams:
                result = {"error": "Team is frozen due to drawdown"}
            elif self.round_state != "RUNNING":
                result = {"error": "Round not running"}
            else:
                if self.simulator:
                    prices = self.simulator.get_reference_prices()
                    if asset in prices:
                        self.engine.ensure_market_liquidity(
                            asset,
                            prices[asset],
                            spread=0.01,
                            quantity=1_000_000
                        )
                result = self.engine.close_position(team_id, asset)
            self._cache_request(team_id, request_id, result)
            return result

    async def handle_close_all(
        self,
        team_id: str,
        request_id=None
    ) -> Dict:
        async with self.operation_lock:
            cached = self._cached_request(team_id, request_id)
            if cached is not None:
                return cached
            if team_id in self.frozen_teams:
                result = {"error": "Team is frozen due to drawdown"}
            elif self.round_state != "RUNNING":
                result = {"error": "Round not running"}
            else:
                if self.simulator:
                    prices = self.simulator.get_reference_prices()
                    for asset, price in prices.items():
                        self.engine.ensure_market_liquidity(
                            asset,
                            price,
                            spread=0.01,
                            quantity=1_000_000
                        )
                result = self.engine.close_all(team_id)
            self._cache_request(team_id, request_id, result)
            return result
    
    async def _calculate_scores(self):
        """Calculate final scores for the round"""
        true_values = self.simulator.get_true_values()
        config = create_round_config(self.current_round)
        
        for team_id in self.teams:
            state = self.engine.get_team_state(team_id, true_values)
            final_value = state.get('total_value', 100000.0)
            
            profit = final_value - 100000.0
            drawdown_penalty = self.worst_drawdowns.get(team_id, 0) * 50000.0  # Half of worst DD
            
            score = profit - drawdown_penalty
            
            self.scores[team_id] = {
                "round": self.current_round,
                "final_value": final_value,
                "profit": profit,
                "worst_drawdown": self.worst_drawdowns.get(team_id, 0),
                "score": score,
                "points": config['points']
            }
    
    def get_state(self) -> Dict:
        """Return the current round state."""
        config = create_round_config(self.current_round) if self.current_round else {}
        return {
            "type": "STATE",
            "round": self.current_round,
            "state": self.round_state,
            "time": self.simulator.current_time if self.simulator else 0,
            "duration": self.simulator.duration if self.simulator else 0,
            "config": config,
            "error": self.last_error
        }

    async def _broadcast_state(self):
        """Broadcast current state to all connections"""
        state = self.get_state()
        
        # To all teams
        for ws in self.connections.values():
            try:
                await ws.send_json(state)
            except:
                pass
        
        # To admin
        if self.admin_ws:
            try:
                state["connected_teams"] = len(self.connections)
                state["total_teams"] = len(self.teams)
                await self.admin_ws.send_json(state)
            except:
                pass
        
        # To boards
        for ws in self.board_ws:
            try:
                await ws.send_json(state)
            except:
                pass
    
    async def _broadcast_market_update(self, sim_state: Dict):
        """Broadcast market data"""
        market_data = self.engine.get_market_data()
        recent_fills = self.engine.get_recent_fills()
        normalized_fills = []
        new_fills = []
        for fill in recent_fills:
            normalized = fill if isinstance(fill, dict) else asdict(fill)
            normalized_fills.append(normalized)
            fill_id = normalized.get('fill_id')
            if fill_id is None:
                fill_id = (
                    normalized.get('timestamp'),
                    normalized.get('asset'),
                    normalized.get('buyer_id'),
                    normalized.get('seller_id'),
                    normalized.get('quantity'),
                    normalized.get('price')
                )
            if fill_id not in self.seen_fill_ids:
                self.seen_fill_ids.add(fill_id)
                new_fills.append(normalized)

        if self.candle_store:
            self.candle_store.update(
                sim_state['time'],
                sim_state['prices'],
                new_fills
            )
        
        message = {
            "type": "MARKET_UPDATE",
            "time": sim_state['time'],
            "prices": sim_state['prices'],
            "market_data": market_data,
            "events": sim_state.get('events', []),
            "candles": self.candle_store.snapshot() if self.candle_store else {},
            "candle_timeframes": [1, 5, 15, 60],
            "trade_tape": normalized_fills,
            "live_market_status": self.live_market_status
        }
        
        # Send to all teams with their position
        for team_id, ws in self.connections.items():
            try:
                team_state = self.engine.get_team_state(team_id, sim_state['prices'])
                team_message = {**message, "team_state": team_state}
                await ws.send_json(team_message)
            except:
                pass
        
        # Send to board
        leaderboard = self._get_leaderboard(sim_state['prices'])
        board_message = {**message, "leaderboard": leaderboard}
        for ws in self.board_ws:
            try:
                await ws.send_json(board_message)
            except:
                pass
    
    def _get_leaderboard(self, prices: Dict[str, float]) -> List[Dict]:
        """Generate current leaderboard"""
        standings = []
        for team_id, team in self.teams.items():
            state = self.engine.get_team_state(team_id, prices) if self.engine else {}
            standings.append({
                "team_id": team_id,
                "team_name": team.team_name,
                "value": state.get('total_value', 100000.0),
                "frozen": team_id in self.frozen_teams
            })
        
        standings.sort(key=lambda x: x['value'], reverse=True)
        return standings
    
    async def _send_to_team(self, team_id: str, message: Dict):
        """Send message to specific team"""
        if team_id in self.connections:
            try:
                await self.connections[team_id].send_json(message)
            except:
                pass

    async def _send_market_history(self, ws: web.WebSocketResponse, time_value):
        await ws.send_json({
            "type": "MARKET_HISTORY",
            "candles": self.candle_store.snapshot() if self.candle_store else {},
            "candle_timeframes": [1, 5, 15, 60],
            "time": time_value
        })


# Create app instance
server = None


async def handle_health(request):
    """Health check endpoint"""
    return web.json_response({
        "ok": True,
        "seed_fingerprint": server.seed_fingerprint,
        "teams_loaded": len(server.teams),
        "round": server.current_round,
        "state": server.round_state
    })


def _valid_login_request(request) -> bool:
    """Require same-origin browser login with an explicit login header."""
    if request.headers.get('X-VYRON-LOGIN') != '1':
        return False
    origin = request.headers.get('Origin')
    if not origin:
        return False
    forwarded_proto = request.headers.get('X-Forwarded-Proto')
    protocol = forwarded_proto.split(',', 1)[0].strip() if forwarded_proto else request.scheme
    return origin == f"{protocol}://{request.host}"


def _set_session_cookie(request, response, name: str, session_id: str):
    forwarded_proto = request.headers.get('X-Forwarded-Proto')
    secure = (forwarded_proto or request.scheme).split(',', 1)[0].strip() == 'https'
    response.set_cookie(
        name,
        session_id,
        httponly=True,
        secure=secure,
        samesite='Strict',
        max_age=server.session_ttl,
        path='/'
    )


async def _read_login_token(request) -> Optional[str]:
    try:
        data = await request.json()
    except (ContentTypeError, json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    token = data.get('token')
    return token if isinstance(token, str) else None


async def handle_login_team(request):
    """Verify a team token and create an HttpOnly session cookie."""
    if not _valid_login_request(request):
        return web.json_response({"error": "Invalid login request"}, status=403)
    if not server.allow_login_attempt(request.remote):
        return web.json_response({"error": "Too many login attempts"}, status=429)

    token = await _read_login_token(request)
    team_id = server.verify_team_token(token) if token else None
    if not team_id:
        return web.json_response({"error": "Invalid team credentials"}, status=401)

    session_id = server.create_team_session(team_id)
    response = web.json_response({
        "ok": True,
        "team_id": team_id,
        "team_name": server.teams[team_id].team_name,
        "track": server.teams[team_id].track
    })
    _set_session_cookie(request, response, 'team_session', session_id)
    return response


async def handle_login_admin(request):
    """Verify an admin token and create an HttpOnly session cookie."""
    if not _valid_login_request(request):
        return web.json_response({"error": "Invalid login request"}, status=403)
    if not server.allow_login_attempt(request.remote):
        return web.json_response({"error": "Too many login attempts"}, status=429)

    token = await _read_login_token(request)
    if not token or not server.verify_admin_token(token):
        return web.json_response({"error": "Invalid admin credentials"}, status=401)

    session_id = server.create_admin_session()
    response = web.json_response({"ok": True})
    _set_session_cookie(request, response, 'admin_session', session_id)
    return response


async def handle_logout(request):
    """Revoke the current session and expire its cookie."""
    if not _valid_login_request(request):
        return web.json_response({"error": "Invalid logout request"}, status=403)
    session_id = request.cookies.get('team_session') or request.cookies.get('admin_session')
    server.revoke_session(session_id)
    response = web.json_response({"ok": True})
    response.del_cookie('team_session', path='/')
    response.del_cookie('admin_session', path='/')
    return response


async def handle_admin_credentials(request):
    """Download the generated team and admin credential CSV."""
    if not server.resolve_admin_session(request.cookies.get('admin_session')):
        return web.Response(status=401)
    forwarded_proto = request.headers.get('X-Forwarded-Proto')
    protocol = forwarded_proto.split(',', 1)[0].strip() if forwarded_proto else request.scheme
    base_url = f"{protocol}://{request.host}"
    return web.Response(
        text=server.credentials_csv(base_url),
        content_type='text/csv',
        headers={
            'Content-Disposition': 'attachment; filename="login_credentials.csv"',
            'Cache-Control': 'no-store',
            'Pragma': 'no-cache'
        }
    )


async def handle_advanced_order(request):
    """Submit an authenticated high-frequency order for advanced teams."""
    team_id = server.resolve_team_session(request.cookies.get('team_session'))
    if not team_id:
        return web.json_response({"error": "Authentication required"}, status=401)
    if server.teams[team_id].track != 'advanced':
        return web.json_response(
            {"error": "High-frequency trading is advanced-only"},
            status=403
        )

    try:
        payload = await request.json()
    except (ContentTypeError, json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return web.json_response({"error": "Invalid JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "Invalid order payload"}, status=400)

    order = payload.get('order', payload)
    if not isinstance(order, dict):
        return web.json_response({"error": "Invalid order payload"}, status=400)

    result = await server.handle_order(team_id, order, high_frequency=True)
    return web.json_response(result)


async def handle_websocket_team(request):
    """WebSocket handler for teams"""
    team_id = server.resolve_team_session(request.cookies.get('team_session'))
    if not team_id:
        return web.Response(status=401)

    ws = web.WebSocketResponse()
    await ws.prepare(request)
    server.connections[team_id] = ws
    
    print(f"Team {team_id} connected")
    
    # Send initial state
    await ws.send_json({
        "type": "CONNECTED",
        "team_id": team_id,
        "team_name": server.teams[team_id].team_name,
        "track": server.teams[team_id].track
    })
    await ws.send_json(server.get_state())
    await server._send_market_history(
        ws,
        server.simulator.current_time if server.simulator else 0
    )
    
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                data = json.loads(msg.data)
                request_id = data.get('request_id')
                
                if data['type'] == 'ORDER':
                    result = await server.handle_order(
                        team_id,
                        data['order'],
                        request_id=request_id
                    )
                    response = {"type": "ORDER_RESULT", "result": result}
                    if request_id is not None:
                        response["request_id"] = request_id
                    await ws.send_json(response)
                elif data['type'] == 'HF_ORDER':
                    if server.teams[team_id].track != 'advanced':
                        result = {"error": "High-frequency trading is advanced-only"}
                    else:
                        result = await server.handle_order(
                            team_id,
                            data['order'],
                            high_frequency=True,
                            request_id=request_id
                        )
                    response = {"type": "ORDER_RESULT", "result": result}
                    if request_id is not None:
                        response["request_id"] = request_id
                    await ws.send_json(response)
                elif data['type'] == 'CANCEL_ORDER':
                    result = await server.handle_cancel(
                        team_id,
                        data['order_id'],
                        request_id=request_id
                    )
                    response = {"type": "ORDER_RESULT", "result": result}
                    if request_id is not None:
                        response["request_id"] = request_id
                    await ws.send_json(response)
                elif data['type'] == 'CLOSE_POSITION':
                    result = await server.handle_close_position(
                        team_id,
                        data['asset'],
                        request_id=request_id
                    )
                    response = {"type": "ORDER_RESULT", "result": result}
                    if request_id is not None:
                        response["request_id"] = request_id
                    await ws.send_json(response)
                elif data['type'] == 'CLOSE_ALL':
                    result = await server.handle_close_all(
                        team_id,
                        request_id=request_id
                    )
                    response = {"type": "ORDER_RESULT", "result": result}
                    if request_id is not None:
                        response["request_id"] = request_id
                    await ws.send_json(response)
                    
            elif msg.type == WSMsgType.ERROR:
                print(f'WS error: {ws.exception()}')
    finally:
        if server.connections.get(team_id) is ws:
            del server.connections[team_id]
        print(f"Team {team_id} disconnected")
    
    return ws


async def handle_websocket_admin(request):
    """WebSocket handler for admin"""
    if not server.resolve_admin_session(request.cookies.get('admin_session')):
        return web.Response(status=401)
    
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    server.admin_ws = ws
    
    print("Admin connected")
    
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                data = json.loads(msg.data)
                cmd = data.get('command')
                
                try:
                    if cmd == 'PREPARE':
                        result = await server.prepare_round(data['round'])
                    elif cmd == 'START':
                        result = await server.start_round()
                    elif cmd == 'PAUSE':
                        result = await server.pause_round()
                    elif cmd == 'RESUME':
                        result = await server.resume_round()
                    elif cmd == 'END':
                        result = await server.end_round()
                    elif cmd == 'RESET':
                        result = await server.reset()
                    elif cmd == 'UNFREEZE':
                        team_id = data.get('team_id')
                        if team_id in server.frozen_teams:
                            server.frozen_teams.remove(team_id)
                        result = {"status": "unfrozen"}
                    else:
                        result = {"error": "Unknown command"}
                    
                    await ws.send_json({"type": "COMMAND_RESULT", "result": result})
                    
                except Exception as e:
                    await ws.send_json({"type": "ERROR", "error": str(e)})
                    
    finally:
        if server.admin_ws is ws:
            server.admin_ws = None
        print("Admin disconnected")
    
    return ws


async def handle_websocket_board(request):
    """WebSocket handler for leaderboard display"""
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    server.board_ws.add(ws)
    
    print("Board connected")
    
    try:
        async for msg in ws:
            pass
    finally:
        server.board_ws.discard(ws)
        print("Board disconnected")
    
    return ws


def create_app():
    """Create and configure the web application"""
    app = web.Application(client_max_size=4096)
    
    # Add routes
    app.router.add_get('/health', handle_health)
    app.router.add_get('/ws/team', handle_websocket_team)
    app.router.add_get('/ws/admin', handle_websocket_admin)
    app.router.add_get('/ws/board', handle_websocket_board)
    app.router.add_post('/api/login/team', handle_login_team)
    app.router.add_post('/api/login/admin', handle_login_admin)
    app.router.add_post('/api/logout', handle_logout)
    app.router.add_post('/api/advanced/order', handle_advanced_order)
    app.router.add_get('/api/admin/credentials.csv', handle_admin_credentials)
    
    # Serve static files
    static_dir = Path(__file__).parent.parent / 'web' / 'static'
    if static_dir.exists():
        app.router.add_static('/static', static_dir)
    
    # Serve HTML pages
    templates_dir = Path(__file__).parent.parent / 'web' / 'templates'
    
    def serve_html(filename):
        async def handler(request):
            file_path = templates_dir / filename
            if file_path.exists():
                return web.FileResponse(file_path)
            return web.Response(text="Not found", status=404)
        return handler
    
    app.router.add_get('/', serve_html('team_v2.html'))
    app.router.add_get('/terminal', serve_html('team_v2.html'))
    app.router.add_get('/admin', serve_html('admin_v2.html'))
    app.router.add_get('/board', serve_html('board.html'))
    
    return app


def main():
    """Main entry point"""
    global server
    
    import argparse
    parser = argparse.ArgumentParser(description='Vyron Exchange Server')
    parser.add_argument('--demo', type=int, help='Run with N demo teams')
    parser.add_argument(
        '--host',
        default=os.getenv('HOST', '0.0.0.0'),
        help='Host to bind to'
    )
    parser.add_argument(
        '--port',
        type=int,
        default=int(os.getenv('PORT', '8000')),
        help='Port to bind to'
    )
    args = parser.parse_args()
    
    # Get configuration
    admin_token = os.getenv('VYRON_ADMIN_TOKEN')
    seed = os.getenv('VYRON_SEED')
    teams_csv = os.getenv('VYRON_TEAMS')

    missing = [
        name for name, value in (
            ('VYRON_ADMIN_TOKEN', admin_token),
            ('VYRON_TEAMS', teams_csv),
        )
        if not value
    ]
    if missing:
        raise SystemExit(
            f"Missing required environment variable(s): {', '.join(missing)}"
        )

    # Create server
    live_markets = os.getenv('VYRON_LIVE_MARKETS', 'true').lower() in (
        '1', 'true', 'yes', 'on'
    )
    server = ExchangeServer(
        admin_token=admin_token,
        seed=seed,
        live_markets=live_markets
    )
    
    print(f"=== VYRON EXCHANGE ===")
    print(f"Seed fingerprint: {server.seed_fingerprint}")
    
    # Load teams
    if args.demo:
        # Create demo teams
        import csv
        demo_csv = Path(__file__).parent.parent / 'data' / 'demo_teams.csv'
        demo_csv.parent.mkdir(exist_ok=True)
        
        with open(demo_csv, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=['team_id', 'team_name', 'track'])
            writer.writeheader()
            for i in range(args.demo):
                writer.writerow({
                    'team_id': f'T{i+1:03d}',
                    'team_name': f'Team {i+1}',
                    'track': 'advanced'
                })
        
        teams_path = demo_csv
    else:
        teams_path = Path(teams_csv)
        if not teams_path.is_absolute():
            teams_path = Path(__file__).parent.parent / teams_path
    
    if teams_path.exists():
        server.register_teams_from_csv(str(teams_path))
        
        print(f"Loaded {len(server.teams)} teams")
    else:
        raise SystemExit(f"Teams file not found: {teams_path}")
    
    print(f"\nAdmin console: http://localhost:{args.port}/admin")
    print(f"Leaderboard: http://localhost:{args.port}/board")
    print(f"\nServer starting on {args.host}:{args.port}")
    
    # Create and run app
    app = create_app()
    web.run_app(app, host=args.host, port=args.port)


if __name__ == '__main__':
    main()
