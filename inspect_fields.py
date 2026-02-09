import requests
import json

print("=" * 80)
print("POLYMARKET API FIELD INSPECTOR")
print("=" * 80)
print()

url = "https://gamma-api.polymarket.com/markets"
params = {"limit": 1}

response = requests.get(url, params=params, timeout=10)
data = response.json()

if isinstance(data, dict):
    markets = data.get("data", [])
else:
    markets = data

if markets:
    print("Available fields in market data:\n")
    first_market = markets[0]
    for key, value in first_market.items():
        print(f"  {key}: {type(value).__name__} = {str(value)[:100]}")
    
    print("\n" + "=" * 80)
    print("Full first market JSON:")
    print(json.dumps(first_market, indent=2)[:2000])

