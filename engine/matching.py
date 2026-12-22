"""
Vyron Exchange - Core Matching Engine
Simple, fast in-memory order matching with event sourcing
"""
import time
import json
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple
from enum import Enum
from collections import deque
import heapq


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    LIMIT = "LIMIT"
    MARKET = "MARKET"


@dataclass
class Order:
    """Single order in the book"""
    order_id: str
    team_id: str
    asset: str
    side: Side
    order_type: OrderType
    quantity: int
    price: Optional[float] = None  # None for market orders
    timestamp: float = field(default_factory=time.time)
    filled: int = 0
    
    @property
    def remaining(self) -> int:
        return self.quantity - self.filled
    
    @property
    def is_complete(self) -> bool:
        return self.filled >= self.quantity


@dataclass
class Fill:
    """Execution record"""
    fill_id: str
    timestamp: float
    asset: str
    buyer_id: str
    seller_id: str
    buy_order_id: str
    sell_order_id: str
    quantity: int
    price: float


@dataclass
class Position:
    """Team's position in one asset"""
    asset: str
    quantity: int = 0
    cash_effect: float = 0.0  # Net cash from trades in this asset
    
    @property
    def avg_cost(self) -> float:
        if self.quantity == 0:
            return 0.0
        return -self.cash_effect / self.quantity


class OrderBook:
    """Order book for a single asset"""
    
    def __init__(self, asset: str):
        self.asset = asset
        # Buy side: max heap (negative prices for heapq)
        self.bids: List[Tuple[float, float, Order]] = []  # (-price, timestamp, order)
        # Sell side: min heap
        self.asks: List[Tuple[float, float, Order]] = []  # (price, timestamp, order)
        self.orders: Dict[str, Order] = {}
        
    def add_order(self, order: Order) -> List[Fill]:
        """Add order and match immediately. Returns fills."""
        fills = []
        
        if order.order_type == OrderType.MARKET:
            fills = self._match_market_order(order)
        else:
            fills = self._match_limit_order(order)
            
        # Add to book if not fully filled
        if not order.is_complete:
            self.orders[order.order_id] = order
            if order.side == Side.BUY:
                heapq.heappush(self.bids, (-order.price, order.timestamp, order))
            else:
                heapq.heappush(self.asks, (order.price, order.timestamp, order))
                
        return fills
    
    def cancel_order(self, order_id: str) -> bool:
        """Cancel an order. Returns True if cancelled."""
        if order_id in self.orders:
            del self.orders[order_id]
            # Note: we don't remove from heap (lazy deletion on pop)
            return True
        return False
    
    def _match_market_order(self, order: Order) -> List[Fill]:
        """Match a market order against the book"""
        fills = []
        heap = self.asks if order.side == Side.BUY else self.bids
        
        while order.remaining > 0 and heap:
            # Peek at best price
            price_key, ts, counter_order = heap[0]
            
            # Lazy deletion: skip cancelled orders
            if counter_order.order_id not in self.orders:
                heapq.heappop(heap)
                continue
                
            # Skip if complete
            if counter_order.is_complete:
                heapq.heappop(heap)
                continue
            
            # Match
            trade_qty = min(order.remaining, counter_order.remaining)
            trade_price = counter_order.price
            
            fill = self._create_fill(order, counter_order, trade_qty, trade_price)
            fills.append(fill)
            
            order.filled += trade_qty
            counter_order.filled += trade_qty
            
            # Remove if complete
            if counter_order.is_complete:
                heapq.heappop(heap)
                del self.orders[counter_order.order_id]
                
        return fills
    
    def _match_limit_order(self, order: Order) -> List[Fill]:
        """Match a limit order against the book"""
        fills = []
        heap = self.asks if order.side == Side.BUY else self.bids
        
        while order.remaining > 0 and heap:
            price_key, ts, counter_order = heap[0]
            
            # Lazy deletion
            if counter_order.order_id not in self.orders:
                heapq.heappop(heap)
                continue
                
            if counter_order.is_complete:
                heapq.heappop(heap)
                continue
            
            # Check if prices cross
            if order.side == Side.BUY:
                if order.price < counter_order.price:
                    break  # No match
            else:
                if order.price > counter_order.price:
                    break
            
            # Match
            trade_qty = min(order.remaining, counter_order.remaining)
            trade_price = counter_order.price  # Resting order's price
            
            fill = self._create_fill(order, counter_order, trade_qty, trade_price)
            fills.append(fill)
            
            order.filled += trade_qty
            counter_order.filled += trade_qty
            
            if counter_order.is_complete:
                heapq.heappop(heap)
                del self.orders[counter_order.order_id]
                
        return fills
    
    def _create_fill(self, order: Order, counter_order: Order, 
                     quantity: int, price: float) -> Fill:
        """Create a fill record"""
        buyer_id = order.team_id if order.side == Side.BUY else counter_order.team_id
        seller_id = counter_order.team_id if order.side == Side.BUY else order.team_id
        buy_order_id = order.order_id if order.side == Side.BUY else counter_order.order_id
        sell_order_id = counter_order.order_id if order.side == Side.BUY else order.order_id
        
        return Fill(
            fill_id=f"F{int(time.time() * 1000000)}",
            timestamp=time.time(),
            asset=self.asset,
            buyer_id=buyer_id,
            seller_id=seller_id,
            buy_order_id=buy_order_id,
            sell_order_id=sell_order_id,
            quantity=quantity,
            price=price
        )
    
    def get_best_bid(self) -> Optional[float]:
        """Get best bid price"""
        self._clean_top(self.bids)
        if self.bids:
            return -self.bids[0][0]
        return None
    
    def get_best_ask(self) -> Optional[float]:
        """Get best ask price"""
        self._clean_top(self.asks)
        if self.asks:
            return self.asks[0][0]
        return None
    
    def _clean_top(self, heap: List):
        """Remove cancelled/complete orders from top of heap"""
        while heap:
            _, _, order = heap[0]
            if order.order_id not in self.orders or order.is_complete:
                heapq.heappop(heap)
            else:
                break
    
    def get_depth(self, levels: int = 5) -> Dict:
        """Get order book depth"""
        self._clean_top(self.bids)
        self._clean_top(self.asks)
        
        bid_levels = []
        for i, (neg_price, _, order) in enumerate(self.bids[:levels]):
            bid_levels.append({"price": -neg_price, "quantity": order.remaining})
            
        ask_levels = []
        for i, (price, _, order) in enumerate(self.asks[:levels]):
            ask_levels.append({"price": price, "quantity": order.remaining})
            
        return {"bids": bid_levels, "asks": ask_levels}


class MatchingEngine:
    """Main exchange engine"""
    
    def __init__(self, assets: List[str]):
        self.assets = assets
        self.books: Dict[str, OrderBook] = {asset: OrderBook(asset) for asset in assets}
        self.positions: Dict[str, Dict[str, Position]] = {}  # team_id -> asset -> Position
        self.cash: Dict[str, float] = {}  # team_id -> cash balance
        self.fills: List[Fill] = []
        self.order_counter = 0
        self.fill_counter = 0
        self.event_log: List[Dict] = []
        
    def register_team(self, team_id: str, starting_cash: float = 100000.0):
        """Register a team"""
        self.cash[team_id] = starting_cash
        self.positions[team_id] = {asset: Position(asset) for asset in self.assets}
        self._log_event("TEAM_REGISTERED", {"team_id": team_id, "cash": starting_cash})
        
    def submit_order(self, team_id: str, asset: str, side: str, 
                     order_type: str, quantity: int, price: Optional[float] = None) -> Dict:
        """Submit an order. Returns result with fills."""
        # Validate
        if asset not in self.books:
            return {"error": "Invalid asset"}
        if team_id not in self.cash:
            return {"error": "Team not registered"}
        if quantity <= 0:
            return {"error": "Invalid quantity"}
            
        # Create order
        self.order_counter += 1
        order = Order(
            order_id=f"O{team_id}_{self.order_counter}",
            team_id=team_id,
            asset=asset,
            side=Side[side.upper()],
            order_type=OrderType[order_type.upper()],
            quantity=quantity,
            price=price
        )
        
        # Match
        fills = self.books[asset].add_order(order)
        
        # Update positions
        for fill in fills:
            self._apply_fill(fill)
            self.fills.append(fill)
            
        # Log
        self._log_event("ORDER_SUBMITTED", {
            "order": asdict(order),
            "fills": [asdict(f) for f in fills]
        })
        
        return {
            "order_id": order.order_id,
            "fills": [asdict(f) for f in fills],
            "remaining": order.remaining
        }
    
    def cancel_order(self, team_id: str, order_id: str) -> bool:
        """Cancel an order"""
        for book in self.books.values():
            if book.cancel_order(order_id):
                self._log_event("ORDER_CANCELLED", {"team_id": team_id, "order_id": order_id})
                return True
        return False
    
    def _apply_fill(self, fill: Fill):
        """Update positions from a fill"""
        # Buyer
        buyer_pos = self.positions[fill.buyer_id][fill.asset]
        buyer_pos.quantity += fill.quantity
        buyer_pos.cash_effect -= fill.quantity * fill.price
        self.cash[fill.buyer_id] -= fill.quantity * fill.price
        
        # Seller
        seller_pos = self.positions[fill.seller_id][fill.asset]
        seller_pos.quantity -= fill.quantity
        seller_pos.cash_effect += fill.quantity * fill.price
        self.cash[fill.seller_id] += fill.quantity * fill.price
    
    def get_team_state(self, team_id: str, prices: Dict[str, float]) -> Dict:
        """Get team's full state"""
        if team_id not in self.cash:
            return {}
            
        positions = {}
        total_value = self.cash[team_id]
        
        for asset, pos in self.positions[team_id].items():
            if pos.quantity != 0:
                positions[asset] = {
                    "quantity": pos.quantity,
                    "avg_cost": pos.avg_cost,
                    "market_value": pos.quantity * prices.get(asset, 0)
                }
                total_value += positions[asset]["market_value"]
                
        return {
            "team_id": team_id,
            "cash": self.cash[team_id],
            "positions": positions,
            "total_value": total_value
        }
    
    def get_market_data(self) -> Dict:
        """Get all market data"""
        data = {}
        for asset, book in self.books.items():
            data[asset] = {
                "best_bid": book.get_best_bid(),
                "best_ask": book.get_best_ask(),
                "depth": book.get_depth()
            }
        return data
    
    def _log_event(self, event_type: str, data: Dict):
        """Log an event for replay"""
        self.event_log.append({
            "timestamp": time.time(),
            "type": event_type,
            "data": data
        })
    
    def snapshot(self) -> Dict:
        """Create a full snapshot for crash recovery"""
        return {
            "timestamp": time.time(),
            "cash": self.cash.copy(),
            "positions": {
                team_id: {asset: asdict(pos) for asset, pos in positions.items()}
                for team_id, positions in self.positions.items()
            },
            "event_log_length": len(self.event_log)
        }
