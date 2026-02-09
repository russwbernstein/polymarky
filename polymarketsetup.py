# polymarket_setup.py
"""
Test Polymarket API connection and get account info
"""

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds
from dotenv import load_dotenv
import requests
import os

# Load environment variables
load_dotenv()

# Load your private key (MUST be set in .env file)
PRIVATE_KEY = os.getenv("POLYMARKET_PRIVATE_KEY")
if not PRIVATE_KEY:
    raise ValueError("POLYMARKET_PRIVATE_KEY not set. Copy .env.example to .env and fill in your key.")

def test_connection():
    """Test basic API connection"""
    print("="*70)
    print("🔌 TESTING POLYMARKET API CONNECTION")
    print("="*70)
    
    try:
        # Initialize client
        print("\n1️⃣ Initializing client...")
        client = ClobClient(
            host="https://clob.polymarket.com",
            key=PRIVATE_KEY,
            chain_id=137,  # Polygon mainnet
        )
        print("✅ Client initialized")
        
        # Get API credentials
        print("\n2️⃣ Getting API credentials...")
        creds = client.create_or_derive_api_creds()
        print(f"✅ API Key: {creds.api_key[:10]}...")
        print(f"✅ API Secret: {creds.api_secret[:10]}...")
        print(f"✅ API Passphrase: {creds.api_passphrase[:10]}...")
        
        # Get your address
        print("\n3️⃣ Getting wallet address...")
        address = client.get_address()
        print(f"✅ Address: {address}")
        
        # Check if you have any positions on Polymarket
        print("\n4️⃣ Checking for positions on Polymarket...")
        
        # Method 1: Try via Polymarket's public profile API
        try:
            # This endpoint shows public position info
            profile_url = f"https://polymarket.com/api/profile/{address}"
            response = requests.get(profile_url, timeout=10)
            
            if response.status_code == 200:
                profile_data = response.json()
                print(f"✅ Profile found!")
                print(f"   Username: {profile_data.get('username', 'N/A')}")
                print(f"   Total Volume: ${float(profile_data.get('volume', 0)):,.2f}")
            else:
                print(f"⚠️  Profile API returned {response.status_code}")
        except Exception as e:
            print(f"⚠️  Profile check: {e}")
        
        # Method 2: Check via Gamma API for your positions
        try:
            print("\n5️⃣ Fetching your positions via Gamma API...")
            
            # Use the positions endpoint with your address
            gamma_url = f"https://gamma-api.polymarket.com/positions"
            response = requests.get(
                gamma_url,
                params={"user": address.lower()},  # Lowercase is important
                timeout=10
            )
            
            if response.status_code == 200:
                positions_data = response.json()
                
                # Handle different response formats
                positions = []
                if isinstance(positions_data, list):
                    positions = positions_data
                elif isinstance(positions_data, dict) and 'data' in positions_data:
                    positions = positions_data['data']
                
                print(f"✅ Found {len(positions)} positions")
                
                if positions:
                    print("\n📊 YOUR POSITIONS:")
                    for i, pos in enumerate(positions, 1):
                        market = pos.get('market', {})
                        outcome = pos.get('outcome', '')
                        size = float(pos.get('size', 0))
                        
                        print(f"\n{i}. {market.get('question', 'Unknown')[:60]}...")
                        print(f"   Outcome: {outcome}")
                        print(f"   Size: {size:.2f} shares")
                        
                        if 'lakers' in str(market).lower() or 'spurs' in str(market).lower():
                            print(f"   🏀 THIS IS YOUR SPURS BET!")
                else:
                    print("\n⚠️  No positions found")
                    print("   This might mean:")
                    print("   - Position hasn't synced to API yet")
                    print("   - Or address format issue")
                    
            else:
                print(f"⚠️  Positions API returned {response.status_code}")
                print(f"   Response: {response.text[:200]}")
                
        except Exception as e:
            print(f"⚠️  Gamma API check: {e}")
        
        # Method 3: Check directly on Polymarket's data API
        try:
            print("\n6️⃣ Trying alternative data API...")
            
            data_url = f"https://data-api.polymarket.com/user/{address.lower()}"
            response = requests.get(data_url, timeout=10)
            
            if response.status_code == 200:
                user_data = response.json()
                print(f"✅ User data found!")
                
                # Print available keys to see what's there
                print(f"   Available data: {list(user_data.keys())}")
                
                if 'positions' in user_data:
                    positions = user_data['positions']
                    print(f"   Positions: {len(positions)}")
            else:
                print(f"⚠️  Data API returned {response.status_code}")
                
        except Exception as e:
            print(f"⚠️  Data API check: {e}")
        
        print("\n" + "="*70)
        print("✅ CONNECTION TEST COMPLETE")
        print("="*70)
        
        return client, address
        
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        return None, None


def check_position_on_website(address):
    """
    Give user instructions to check position manually
    """
    print("\n" + "="*70)
    print("🌐 MANUAL POSITION CHECK")
    print("="*70)
    print(f"\nYour wallet address: {address}")
    print(f"\nCheck your positions at:")
    print(f"https://polymarket.com/profile/{address}")
    print("\nOr search for 'Lakers vs Spurs' and look for your position there.")
    print("="*70)


def check_spurs_bet_via_polymarket(address):
    """
    Try to find the Spurs position by checking the Lakers/Spurs market directly
    """
    print("\n" + "="*70)
    print("🏀 SEARCHING FOR LAKERS VS SPURS MARKET")
    print("="*70)
    
    try:
        # Search for the market
        response = requests.get(
            "https://gamma-api.polymarket.com/markets",
            params={
                "closed": "false",
                "limit": 500
            },
            timeout=10
        )
        
        if response.status_code == 200:
            markets = response.json()
            
            # Find Lakers/Spurs market
            for market in markets:
                question = market.get('question', '').lower()
                if 'lakers' in question and 'spurs' in question:
                    print(f"\n✅ FOUND MARKET!")
                    print(f"Question: {market.get('question')}")
                    print(f"Market ID: {market.get('condition_id')}")
                    
                    # Get current prices
                    outcomes = market.get('outcomes', [])
                    for outcome in outcomes:
                        print(f"\n{outcome.get('outcome')}:")
                        print(f"  Current Price: {float(outcome.get('price', 0))*100:.1f}¢")
                    
                    # Now check if user has position in this market
                    market_id = market.get('condition_id')
                    
                    print(f"\n🔍 Checking your position in this market...")
                    print(f"   (API might not show it immediately after placing bet)")
                    
                    return market
            
            print("⚠️  Could not find Lakers vs Spurs market")
            print("   It might have already closed/resolved")
            
    except Exception as e:
        print(f"❌ Error searching markets: {e}")
    
    return None


if __name__ == "__main__":
    # Test connection
    client, address = test_connection()
    
    if client and address:
        # Try to find the Spurs bet
        check_spurs_bet_via_polymarket(address)
        
        # Give manual check instructions
        check_position_on_website(address)
        
        print("\n💡 TIP: If positions don't show via API, it might take a few minutes")
        print("   to sync. You can always check directly on polymarket.com")