#!/bin/bash
#
# VYRON EXCHANGE - Quick Test Script
# Verifies installation and basic functionality
#

set -e

echo "======================================"
echo "    VYRON EXCHANGE TEST SUITE"
echo "======================================"
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Test 1: Python installation
echo -n "Test 1: Checking Python... "
if command -v python &> /dev/null; then
    echo -e "${GREEN}✓ PASS${NC}"
    echo "        Version: $(python --version)"
else
    echo -e "${RED}✗ FAIL${NC}"
    exit 1
fi

# Test 2: Virtual environment
echo -n "Test 2: Checking venv... "
if [ -d ".venv" ]; then
    echo -e "${GREEN}✓ PASS${NC}"
else
    echo -e "${YELLOW}! Creating venv${NC}"
    python -m venv .venv
fi

# Activate
source .venv/bin/activate

# Test 3: Dependencies
echo -n "Test 3: Installing dependencies... "
pip install -q -r requirements.txt
echo -e "${GREEN}✓ PASS${NC}"

# Test 4: Import engine
echo -n "Test 4: Testing engine imports... "
python << 'EOF'
import sys
sys.path.insert(0, '.')

from engine.matching import MatchingEngine, Order, Side, OrderType
from engine.robots import RobotManager
from engine.simulation import RoundSimulator

# Create basic engine
engine = MatchingEngine(['A', 'B'])
engine.register_team('TEST', 100000)

# Submit test order
result = engine.submit_order('TEST', 'A', 'BUY', 'LIMIT', 10, 100.0)

assert 'order_id' in result
assert result['remaining'] == 10

print("✓", end='')
EOF
echo -e " ${GREEN}PASS${NC}"

# Test 5: Simulation
echo -n "Test 5: Testing market simulation... "
python << 'EOF'
import sys
sys.path.insert(0, '.')

from engine.simulation import RoundSimulator

sim = RoundSimulator('R1', ['A', 'B'], 60, seed=12345)

# Run 10 ticks
for _ in range(10):
    state = sim.tick()
    assert 'prices' in state
    assert 'A' in state['prices']

print("✓", end='')
EOF
echo -e " ${GREEN}PASS${NC}"

# Test 6: Config files
echo -n "Test 6: Checking config files... "
if [ -f "config/teams.csv" ]; then
    echo -e "${GREEN}✓ PASS${NC}"
else
    echo -e "${YELLOW}! Creating demo teams.csv${NC}"
    mkdir -p config
    cat > config/teams.csv << 'EOF'
team_id,team_name,track
T001,Test Team 1,advanced
T002,Test Team 2,beginner
EOF
fi

# Test 7: Web templates
echo -n "Test 7: Checking web templates... "
TEMPLATES=("team.html" "admin.html" "board.html")
ALL_EXIST=true
for template in "${TEMPLATES[@]}"; do
    if [ ! -f "web/templates/$template" ]; then
        ALL_EXIST=false
        break
    fi
done

if $ALL_EXIST; then
    echo -e "${GREEN}✓ PASS${NC}"
else
    echo -e "${RED}✗ FAIL - Missing templates${NC}"
    exit 1
fi

# Test 8: Client library
echo -n "Test 8: Testing client library... "
python << 'EOF'
import sys
sys.path.insert(0, '.')

from client.vyron_client import VyronClient, MeanReversionBot

# Just check imports work
client = VyronClient("ws://test", "token")
bot = MeanReversionBot(client)

assert client.url == "ws://test"
assert bot.asset == "A"

print("✓", end='')
EOF
echo -e " ${GREEN}PASS${NC}"

# Test 9: Launch script
echo -n "Test 9: Checking launch script... "
if [ -x "launch.sh" ]; then
    echo -e "${GREEN}✓ PASS${NC}"
else
    echo -e "${YELLOW}! Making executable${NC}"
    chmod +x launch.sh
fi

echo ""
echo "======================================"
echo -e "  ${GREEN}ALL TESTS PASSED!${NC}"
echo "======================================"
echo ""
echo "Ready to launch:"
echo "  ./launch.sh"
echo ""
