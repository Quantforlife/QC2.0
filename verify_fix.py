#!/usr/bin/env python
"""Quick verification that the server starts correctly"""

import sys
import asyncio
from pathlib import Path

# Add project to path
sys.path.insert(0, str(Path(__file__).parent))

async def test_server():
    """Test that server components load correctly"""
    print("Testing server startup...")
    
    # Test 1: Import modules
    print("  ✓ Importing modules...")
    from server.app import create_app, ExchangeServer
    from engine.matching import MatchingEngine
    from engine.simulation import RoundSimulator
    from engine.robots import RobotManager
    
    # Test 2: Create server instance
    print("  ✓ Creating server instance...")
    server = ExchangeServer(admin_token="test-token", seed="test-seed")
    
    # Test 3: Create web app
    print("  ✓ Creating web application...")
    app = create_app()
    
    # Test 4: Check routes
    routes = list(app.router.routes())
    print(f"  ✓ Registered {len(routes)} routes")
    
    # Test 5: Verify key endpoints
    route_paths = [route.resource.canonical for route in routes if hasattr(route.resource, 'canonical')]
    expected = [
        '/health',
        '/ws/team',
        '/ws/admin',
        '/ws/board',
        '/api/login/team',
        '/api/login/admin',
        '/api/logout',
        '/api/admin/credentials.csv',
        '/',
        '/terminal',
        '/admin',
        '/board'
    ]
    
    for path in expected:
        if any(path in str(r) for r in route_paths):
            print(f"  ✓ Route exists: {path}")
        else:
            print(f"  ✗ Missing route: {path}")
            return False
    
    print("\n✅ All tests passed! Server is ready.")
    return True

if __name__ == "__main__":
    result = asyncio.run(test_server())
    sys.exit(0 if result else 1)
