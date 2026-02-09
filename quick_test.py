import requests
import json

print("=" * 80)
print("POLYMARKET QUICK SCANNER")
print("=" * 80)
print()

# Fetch some markets
url = "https://gamma-api.polymarket.com/markets"
params = {"limit": 20, "closed": "false"}

try:
    print("Fetching markets from Polymarket...")
    response = requests.get(url, params=params, timeout=10)
    markets = response.json()
    
    if isinstance(markets, dict):
        markets = markets.get("data", [])
    
    print(f"\nFound {len(markets)} markets\n")
    print("Top markets by volume:\n")
    
    for i, m in enumerate(markets[:10], 1):
        question = m.get("question", "Unknown")
        volume = m.get("volume", 0)
        category = m.get("category", "Unknown")
        
        # Convert volume to float if its a string
        try:
            volume_num = float(volume) if volume else 0
        except (ValueError, TypeError):
            volume_num = 0
        
        print(f"{i}. {question}")
        print(f"   Category: {category} | Volume: ${volume_num:,.0f}\n")
    
    print("✅ Scanner working!")
    print("\nNext steps:")
    print("1. Copy full polymarket_scanner.py from artifacts")
    print("2. Run full scanner to see ALL markets")
    print("3. Run fed_analyzer.py to find arbitrage opportunities")
    
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()

