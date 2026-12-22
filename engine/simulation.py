"""
Vyron Exchange - Market Simulation & Price Discovery
Generates realistic price movements with events
"""
import random
import math
import time
from typing import Dict, List, Optional
from dataclasses import dataclass
from enum import Enum

MARKET_SYMBOLS = {
    "A": "BTCUSDT",
    "B": "ETHUSDT",
    "C": "SOLUSDT",
    "D": "XRPUSDT"
}


class EventType(Enum):
    NEWS_POSITIVE = "NEWS_POSITIVE"
    NEWS_NEGATIVE = "NEWS_NEGATIVE"
    NEWS_MISLEADING = "NEWS_MISLEADING"
    NEWS_RUMOR = "NEWS_RUMOR"
    LIQUIDITY_SQUEEZE = "LIQUIDITY_SQUEEZE"
    VOLATILITY_SPIKE = "VOLATILITY_SPIKE"
    FLASH_CRASH = "FLASH_CRASH"
    GAP_DOWN = "GAP_DOWN"


@dataclass
class MarketEvent:
    """Special market event"""
    time: int  # Seconds into round
    event_type: EventType
    asset: str
    impact: float  # Price impact multiplier
    duration: int  # Seconds
    headline: str


class PriceSimulator:
    """Generates realistic price paths"""
    
    def __init__(self, asset: str, true_value: float, seed: Optional[int] = None):
        self.asset = asset
        self.true_value = true_value
        self.reference_price = true_value
        self.volatility = 0.02  # 2% daily vol, scaled per tick
        self.mean_reversion = 0.1  # Pull back to true value
        self.momentum = 0.0
        self.rng = random.Random(seed)
        
    def tick(self, dt: float = 1.0) -> float:
        """Generate next price (dt in seconds)"""
        # Random shock
        shock = self.rng.gauss(0, self.volatility * math.sqrt(dt / 86400))
        
        # Mean reversion to true value
        gap = (self.true_value - self.reference_price) / self.reference_price
        reversion = gap * self.mean_reversion * dt
        
        # Momentum continuation
        momentum_effect = self.momentum * 0.3 * dt
        
        # Update
        total_change = shock + reversion + momentum_effect
        self.reference_price *= (1 + total_change)
        
        # Update momentum
        self.momentum = 0.7 * self.momentum + 0.3 * total_change
        
        return self.reference_price
    
    def apply_shock(self, multiplier: float):
        """Apply immediate price shock"""
        self.reference_price *= multiplier
        self.momentum = (multiplier - 1.0) * 0.5
    
    def set_volatility(self, vol: float):
        """Change volatility regime"""
        self.volatility = vol

    def set_reference_price(self, price: float):
        """Anchor the simulation to a live market price."""
        self.reference_price = price


class RoundSimulator:
    """Simulates a complete trading round"""
    
    def __init__(
        self,
        round_name: str,
        assets: List[str],
        duration: int,
        seed: Optional[int] = None,
        initial_prices: Optional[Dict[str, float]] = None
    ):
        self.round_name = round_name
        self.assets = assets
        self.duration = duration  # seconds
        self.current_time = 0
        self.seed = seed
        self.rng = random.Random(seed)
        
        # Price simulators
        initial_prices = initial_prices or {}
        self.true_values = {
            asset: initial_prices.get(asset, 100.0 + i * 10)
            for i, asset in enumerate(assets)
        }
        self.simulators = {
            asset: PriceSimulator(asset, self.true_values[asset], seed=seed)
            for asset in assets
        }
        
        # Events
        self.events: List[MarketEvent] = []
        self.active_events: List[MarketEvent] = []
        
        # Generate events based on round type
        self._generate_events()
        
    def _generate_events(self):
        """Generate events based on round characteristics"""
        if self.round_name == "P":
            # Practice: calm
            pass
        elif self.round_name == "R1":
            # R1: Calm baseline
            self._add_minor_news()
        elif self.round_name == "R2":
            # R2: News shock
            self._add_major_news()
        elif self.round_name == "R3":
            # R3: Liquidity crunch
            self._add_liquidity_events()
        elif self.round_name == "R4":
            # R4: Final chaos - everything
            self._add_major_news()
            self._add_volatility_spike()
            self._add_flash_crash()
            
    def _add_minor_news(self):
        """Add minor news events"""
        if self.duration < 120:  # Need at least 2 minutes
            return
            
        for asset in self.assets:
            if self.rng.random() < 0.3:
                time_offset = self.rng.randint(60, self.duration - 60)
                impact = 1.0 + self.rng.uniform(-0.03, 0.03)
                event_type = EventType.NEWS_POSITIVE if impact > 1.0 else EventType.NEWS_NEGATIVE
                
                self.events.append(MarketEvent(
                    time=time_offset,
                    event_type=event_type,
                    asset=asset,
                    impact=impact,
                    duration=30,
                    headline=f"{asset}: Minor {event_type.value.split('_')[1].lower()} news"
                ))
    
    def _add_major_news(self):
        """Add significant news shock"""
        if self.duration < 240:  # Need at least 4 minutes
            return
            
        asset = self.rng.choice(self.assets)
        time_offset = self.rng.randint(120, self.duration - 120)
        impact = 1.0 + self.rng.uniform(-0.08, 0.08)
        
        event_type = EventType.NEWS_POSITIVE if impact > 1.0 else EventType.NEWS_NEGATIVE
        
        self.events.append(MarketEvent(
            time=time_offset,
            event_type=event_type,
            asset=asset,
            impact=impact,
            duration=60,
            headline=f"BREAKING: {asset} {'surges' if impact > 1.0 else 'plunges'} on major announcement"
        ))
        
        # Add misleading rumor before
        self.events.append(MarketEvent(
            time=time_offset - 60,
            event_type=EventType.NEWS_RUMOR,
            asset=asset,
            impact=1.0 / impact,  # Opposite direction
            duration=30,
            headline=f"RUMOR: {asset} facing {'challenges' if impact > 1.0 else 'opportunities'}"
        ))
    
    def _add_liquidity_events(self):
        """Add liquidity squeeze windows"""
        if self.duration < 180:  # Need at least 3 minutes
            return
            
        for _ in range(2):
            time_offset = self.rng.randint(60, self.duration - 60)
            self.events.append(MarketEvent(
                time=time_offset,
                event_type=EventType.LIQUIDITY_SQUEEZE,
                asset="ALL",
                impact=1.0,
                duration=45,
                headline="ALERT: Market liquidity drying up"
            ))
    
    def _add_volatility_spike(self):
        """Add volatility regime change"""
        if self.duration < 240:  # Need at least 4 minutes
            return
            
        time_offset = self.rng.randint(60, self.duration - 180)
        self.events.append(MarketEvent(
            time=time_offset,
            event_type=EventType.VOLATILITY_SPIKE,
            asset="ALL",
            impact=1.0,
            duration=120,
            headline="Volatility surging across markets"
        ))
    
    def _add_flash_crash(self):
        """Add flash crash event"""
        if self.duration < 240:  # Need at least 4 minutes
            return
            
        asset = self.rng.choice(self.assets)
        time_offset = self.rng.randint(180, self.duration - 60)
        
        # Crash
        self.events.append(MarketEvent(
            time=time_offset,
            event_type=EventType.FLASH_CRASH,
            asset=asset,
            impact=0.92,  # 8% drop
            duration=5,
            headline=f"FLASH CRASH: {asset} plunges"
        ))
        
        # Recovery
        self.events.append(MarketEvent(
            time=time_offset + 10,
            event_type=EventType.NEWS_POSITIVE,
            asset=asset,
            impact=1.05,  # Partial recovery
            duration=30,
            headline=f"{asset} recovering from flash crash"
        ))
    
    def tick(self, live_prices: Optional[Dict[str, float]] = None) -> Dict:
        """Advance one second, returns current state"""
        self.current_time += 1
        
        # Check for new events
        for event in self.events:
            if event.time == self.current_time:
                self.active_events.append(event)
                self._apply_event(event)
        
        # Remove expired events
        self.active_events = [
            e for e in self.active_events 
            if self.current_time < e.time + e.duration
        ]
        
        # Tick all price simulators
        prices = {}
        for asset, sim in self.simulators.items():
            if live_prices and asset in live_prices:
                sim.set_reference_price(live_prices[asset])
            prices[asset] = round(sim.tick(), 2)
        
        return {
            "time": self.current_time,
            "prices": prices,
            "true_values": self.true_values.copy(),
            "events": [
                {
                    "headline": e.headline,
                    "asset": e.asset,
                    "time_remaining": e.time + e.duration - self.current_time
                }
                for e in self.active_events
            ]
        }
    
    def _apply_event(self, event: MarketEvent):
        """Apply event effects"""
        if event.asset == "ALL":
            for sim in self.simulators.values():
                if event.event_type == EventType.VOLATILITY_SPIKE:
                    sim.set_volatility(0.05)  # 5% vol
                elif event.event_type == EventType.LIQUIDITY_SQUEEZE:
                    # Handled by robot manager reducing liquidity
                    pass
        else:
            sim = self.simulators[event.asset]
            if event.event_type in [EventType.NEWS_POSITIVE, EventType.NEWS_NEGATIVE,
                                   EventType.NEWS_RUMOR, EventType.FLASH_CRASH,
                                   EventType.GAP_DOWN]:
                sim.apply_shock(event.impact)
    
    def get_reference_prices(self) -> Dict[str, float]:
        """Get current reference prices (public)"""
        return {asset: round(sim.reference_price, 2) for asset, sim in self.simulators.items()}
    
    def get_true_values(self) -> Dict[str, float]:
        """Get true hidden values (for final scoring only)"""
        return self.true_values.copy()
    
    def is_complete(self) -> bool:
        """Check if round is complete"""
        return self.current_time >= self.duration


def create_round_config(round_name: str) -> Dict:
    """Create configuration for a round"""
    configs = {
        "P": {
            "duration": 300,  # 5 minutes
            "assets": ["A", "B"],
            "points": 0,
            "bots_allowed": False,
            "description": "Practice round - get comfortable"
        },
        "R1": {
            "duration": 600,  # 10 minutes
            "assets": ["A", "B"],
            "points": 15,
            "bots_allowed": True,
            "description": "Calm Market - baseline trading"
        },
        "R2": {
            "duration": 600,
            "assets": ["A", "B", "C"],
            "points": 20,
            "bots_allowed": True,
            "description": "News Shock - information edge matters"
        },
        "R3": {
            "duration": 600,
            "assets": ["A", "B", "C"],
            "points": 20,
            "bots_allowed": True,
            "description": "Liquidity Crunch - survive the squeeze"
        },
        "R4": {
            "duration": 900,  # 15 minutes
            "assets": ["A", "B", "C", "D"],
            "points": 25,
            "bots_allowed": True,
            "description": "Final Chaos - everything at once"
        }
    }
    if round_name not in configs:
        raise ValueError(f"Unknown round: {round_name}")
    config = configs[round_name]
    config["market_symbols"] = {
        asset: MARKET_SYMBOLS[asset] for asset in config["assets"]
    }
    return config
