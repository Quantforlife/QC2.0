"""
Vyron Exchange - Robot Traders
Market maker, noise traders, informed trader, arbitrage bot
"""
import random
import time
from typing import Dict, List, Optional
from dataclasses import dataclass


@dataclass
class RobotConfig:
    """Configuration for robot behavior"""
    enabled: bool = True
    frequency: float = 1.0  # Actions per second
    aggression: float = 0.5  # 0-1 scale


class MarketMaker:
    """Provides liquidity with two-sided quotes"""
    
    def __init__(self, robot_id: str, asset: str, config: RobotConfig):
        self.robot_id = robot_id
        self.asset = asset
        self.config = config
        self.last_action = 0
        self.spread = 0.02  # 2% spread
        self.size = 50
        
    def should_act(self) -> bool:
        now = time.time()
        if now - self.last_action >= 1.0 / self.config.frequency:
            self.last_action = now
            return self.config.enabled
        return False
    
    def generate_orders(self, mid_price: float) -> List[Dict]:
        """Generate bid and ask orders"""
        if not self.should_act():
            return []
            
        half_spread = mid_price * self.spread / 2
        bid_price = round(mid_price - half_spread, 2)
        ask_price = round(mid_price + half_spread, 2)
        
        orders = [
            {
                "team_id": self.robot_id,
                "asset": self.asset,
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": self.size,
                "price": bid_price
            },
            {
                "team_id": self.robot_id,
                "asset": self.asset,
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": self.size,
                "price": ask_price
            }
        ]
        return orders


class NoiseTrader:
    """Random trades to create volume"""
    
    def __init__(self, robot_id: str, assets: List[str], config: RobotConfig):
        self.robot_id = robot_id
        self.assets = assets
        self.config = config
        self.last_action = 0
        
    def should_act(self) -> bool:
        now = time.time()
        if now - self.last_action >= 1.0 / self.config.frequency:
            self.last_action = now
            return self.config.enabled and random.random() < self.config.aggression
        return False
    
    def generate_order(self, prices: Dict[str, float]) -> Optional[Dict]:
        """Generate a random order"""
        if not self.should_act():
            return None
            
        asset = random.choice(self.assets)
        side = random.choice(["BUY", "SELL"])
        
        # Sometimes market, sometimes limit near market
        if random.random() < 0.3:
            order_type = "MARKET"
            price = None
        else:
            order_type = "LIMIT"
            mid = prices.get(asset, 100)
            offset = random.uniform(-0.01, 0.01) * mid
            price = round(mid + offset, 2)
        
        quantity = random.randint(10, 100)
        
        return {
            "team_id": self.robot_id,
            "asset": asset,
            "side": side,
            "order_type": order_type,
            "quantity": quantity,
            "price": price
        }


class InformedTrader:
    """Trades based on knowledge of upcoming news"""
    
    def __init__(self, robot_id: str, config: RobotConfig):
        self.robot_id = robot_id
        self.config = config
        self.last_action = 0
        self.target_asset = None
        self.target_direction = None
        self.remaining_time = 0
        
    def set_signal(self, asset: str, direction: str, duration: float):
        """Set trading signal (call before news hits)"""
        self.target_asset = asset
        self.target_direction = direction  # "UP" or "DOWN"
        self.remaining_time = duration
        
    def should_act(self) -> bool:
        now = time.time()
        if self.remaining_time > 0 and now - self.last_action >= 1.0 / self.config.frequency:
            self.last_action = now
            return self.config.enabled
        return False
    
    def generate_order(self, current_price: float) -> Optional[Dict]:
        """Generate order based on signal"""
        if not self.should_act() or not self.target_asset:
            return None
            
        self.remaining_time -= 1.0 / self.config.frequency
        
        side = "BUY" if self.target_direction == "UP" else "SELL"
        
        # Aggressive limit order
        if side == "BUY":
            price = round(current_price * 1.002, 2)  # Slightly above market
        else:
            price = round(current_price * 0.998, 2)  # Slightly below market
            
        return {
            "team_id": self.robot_id,
            "asset": self.target_asset,
            "side": side,
            "order_type": "LIMIT",
            "quantity": random.randint(50, 150),
            "price": price
        }


class ArbitrageBot:
    """Exploits price relationships between assets"""
    
    def __init__(self, robot_id: str, asset_a: str, asset_b: str, config: RobotConfig):
        self.robot_id = robot_id
        self.asset_a = asset_a
        self.asset_b = asset_b
        self.config = config
        self.last_action = 0
        self.threshold = 0.03  # 3% divergence triggers arb
        
    def should_act(self) -> bool:
        now = time.time()
        if now - self.last_action >= 1.0 / self.config.frequency:
            self.last_action = now
            return self.config.enabled
        return False
    
    def generate_orders(self, price_a: float, price_b: float, 
                       correlation: float = 1.0) -> List[Dict]:
        """Generate arbitrage orders if spread exists"""
        if not self.should_act():
            return []
            
        # Expected ratio
        expected_ratio = correlation
        actual_ratio = price_a / price_b if price_b > 0 else 1.0
        
        divergence = abs(actual_ratio - expected_ratio) / expected_ratio
        
        if divergence < self.threshold:
            return []
        
        # A is overpriced relative to B
        if actual_ratio > expected_ratio:
            return [
                {
                    "team_id": self.robot_id,
                    "asset": self.asset_a,
                    "side": "SELL",
                    "order_type": "MARKET",
                    "quantity": 50,
                    "price": None
                },
                {
                    "team_id": self.robot_id,
                    "asset": self.asset_b,
                    "side": "BUY",
                    "order_type": "MARKET",
                    "quantity": 50,
                    "price": None
                }
            ]
        else:
            return [
                {
                    "team_id": self.robot_id,
                    "asset": self.asset_a,
                    "side": "BUY",
                    "order_type": "MARKET",
                    "quantity": 50,
                    "price": None
                },
                {
                    "team_id": self.robot_id,
                    "asset": self.asset_b,
                    "side": "SELL",
                    "order_type": "MARKET",
                    "quantity": 50,
                    "price": None
                }
            ]


class RobotManager:
    """Manages all robot traders"""
    
    def __init__(self, assets: List[str], round_config: Dict):
        self.assets = assets
        self.robots = []
        self.round_config = round_config
        
        # Create robot instances
        self._create_robots()
        
    def _create_robots(self):
        """Initialize robots based on configuration"""
        # Market makers for each asset
        for asset in self.assets:
            config = RobotConfig(enabled=True, frequency=0.5, aggression=0.7)
            self.robots.append(
                MarketMaker(f"MM_{asset}", asset, config)
            )
        
        # Noise traders
        for i in range(3):
            config = RobotConfig(enabled=True, frequency=0.3, aggression=0.5)
            self.robots.append(
                NoiseTrader(f"NOISE_{i}", self.assets, config)
            )
        
        # Informed trader
        config = RobotConfig(enabled=True, frequency=1.0, aggression=0.9)
        self.informed = InformedTrader("INFORMED", config)
        self.robots.append(self.informed)
        
        # Arbitrage bot (if multiple assets)
        if len(self.assets) >= 2:
            config = RobotConfig(enabled=True, frequency=0.5, aggression=0.8)
            self.robots.append(
                ArbitrageBot("ARB_AB", self.assets[0], self.assets[1], config)
            )
    
    def get_robot_orders(self, market_data: Dict, prices: Dict[str, float]) -> List[Dict]:
        """Get all robot orders for this tick"""
        orders = []
        
        for robot in self.robots:
            if isinstance(robot, MarketMaker):
                mid = prices.get(robot.asset, 100)
                orders.extend(robot.generate_orders(mid))
                
            elif isinstance(robot, NoiseTrader):
                order = robot.generate_order(prices)
                if order:
                    orders.append(order)
                    
            elif isinstance(robot, InformedTrader):
                if robot.target_asset:
                    price = prices.get(robot.target_asset, 100)
                    order = robot.generate_order(price)
                    if order:
                        orders.append(order)
                        
            elif isinstance(robot, ArbitrageBot):
                price_a = prices.get(robot.asset_a, 100)
                price_b = prices.get(robot.asset_b, 100)
                orders.extend(robot.generate_orders(price_a, price_b))
        
        return orders
    
    def signal_news(self, asset: str, direction: str, lead_time: float = 30):
        """Signal upcoming news to informed trader"""
        self.informed.set_signal(asset, direction, lead_time)
