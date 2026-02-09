# test_api.py
import requests

# Test if Gamma API works from US
try:
    response = requests.get(
        "https://gamma-api.polymarket.com/markets",
        params={"limit": 5},
        timeout=10
    )
    print(f"Status: {response.status_code}")
    
    if response.status_code == 200:
        print("✅ API WORKS FROM US!")
        data = response.json()
        if isinstance(data, list):
            print(f"📊 Got {len(data)} markets")
            print(f"Example: {data[0].get('question', 'N/A')}")
    else:
        print(f"❌ Error: {response.text}")
        
except Exception as e:
    print(f"❌ Failed: {e}")
    print("Likely geo-blocked - need VPN")