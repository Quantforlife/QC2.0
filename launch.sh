#!/bin/bash
#
# VYRON EXCHANGE - One-Click Launcher
# Arch Linux compatible
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "======================================"
echo "    VYRON EXCHANGE LAUNCHER"
echo "======================================"
echo ""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Check if Python is installed
if ! command -v python &> /dev/null; then
    echo -e "${RED}ERROR: Python is not installed${NC}"
    echo "Install with: sudo pacman -S python"
    exit 1
fi

echo -e "${GREEN}✓ Python found${NC}"

# Check Python version
PYTHON_VERSION=$(python --version 2>&1 | awk '{print $2}')
echo "  Version: $PYTHON_VERSION"
echo ""

# Create virtual environment if it doesn't exist
if [ ! -d ".venv" ]; then
    echo -e "${YELLOW}Creating virtual environment...${NC}"
    python -m venv .venv
    echo -e "${GREEN}✓ Virtual environment created${NC}"
else
    echo -e "${GREEN}✓ Virtual environment exists${NC}"
fi

# Activate virtual environment
echo -e "${YELLOW}Activating virtual environment...${NC}"
source .venv/bin/activate
echo -e "${GREEN}✓ Activated${NC}"
echo ""

# Install dependencies
echo -e "${YELLOW}Installing dependencies...${NC}"
pip install -q -r requirements.txt
echo -e "${GREEN}✓ Dependencies installed${NC}"
echo ""

# Check for environment variables
if [ -z "$VYRON_ADMIN_TOKEN" ]; then
    echo -e "${YELLOW}No admin token set, generating one...${NC}"
    export VYRON_ADMIN_TOKEN=$(python -c "import secrets; print(secrets.token_hex(16))")
fi

if [ -z "$VYRON_SEED" ]; then
    echo -e "${YELLOW}No seed set, generating one...${NC}"
    export VYRON_SEED=$(python -c "import secrets; print(secrets.token_hex(16))")
fi

# Display configuration
echo "======================================"
echo "    CONFIGURATION"
echo "======================================"
echo -e "${BLUE}Admin Token:${NC} $VYRON_ADMIN_TOKEN"
echo -e "${BLUE}Seed:${NC} ${VYRON_SEED:0:16}..."
echo ""

# Check for teams file
if [ ! -f "config/teams.csv" ]; then
    echo -e "${YELLOW}Warning: config/teams.csv not found${NC}"
    echo "Creating demo teams..."
    
    # Create config directory
    mkdir -p config
    
    # Create demo teams
    cat > config/teams.csv << EOF
team_id,team_name,track
T001,Alpha Traders,advanced
T002,Beta Bulls,advanced
T003,Gamma Gains,beginner
T004,Delta Dynamics,advanced
T005,Epsilon Edge,beginner
EOF
    
    echo -e "${GREEN}✓ Demo teams created${NC}"
fi

echo ""
echo "======================================"
echo "    STARTING SERVER"
echo "======================================"
echo ""

# Get local IP
LOCAL_IP=$(ip -4 addr show | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v 127.0.0.1 | head -n 1)
if [ -z "$LOCAL_IP" ]; then
    LOCAL_IP="localhost"
fi

PORT="${PORT:-8000}"

# Calculate team tokens and show links
echo -e "${BLUE}Team Links:${NC}"
python - << EOF
import csv
import hashlib
import os

seed = os.getenv('VYRON_SEED')
port = os.getenv('PORT', '8000')
local_ip = '$LOCAL_IP'

with open('config/teams.csv', 'r') as f:
    reader = csv.DictReader(f)
    for i, row in enumerate(reader, 1):
        team_id = row['team_id']
        team_name = row['team_name']
        combined = f"{seed}:{team_id}"
        token = hashlib.sha256(combined.encode()).hexdigest()[:32]
        print(f"  {team_name}: http://{local_ip}:{port}/?t={token}")
        if i >= 5:
            break
EOF

echo ""
echo -e "${BLUE}Admin Console:${NC} http://${LOCAL_IP}:${PORT}/admin"
echo -e "${BLUE}Leaderboard:${NC} http://${LOCAL_IP}:${PORT}/board"
echo ""
echo "======================================"
echo ""
echo -e "${GREEN}Starting server on 0.0.0.0:${PORT}...${NC}"
echo -e "${YELLOW}Press Ctrl+C to stop${NC}"
echo ""

# Start the server
export VYRON_TEAMS="config/teams.csv"
python -m server.app --host 0.0.0.0 --port $PORT
