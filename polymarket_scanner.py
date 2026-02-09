"""
Polymarket Market Scanner
Multi-category prediction market opportunity finder
"""

import requests
import pandas as pd
from datetime import datetime
import json
import time

class PolymarketScanner:
    def __init__(self):
        self.gamma_api = "https://gamma-api.polymarket.com"
        self.clob_api = "https://clob.polymarket.com"
        
    def get_markets(self, limit=100, offset=0, active=True):
        """Fetch markets from Polymarket Gamma API"""
        url = f"{self.gamma_api}/markets"
        params = {
            "limit": limit,
            "offset": offset,
            "closed": "false" if active else None
        }
        
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, list) else data.get("data", [])
        except Exception as e:
            print(f"Error fetching markets: {e}")
            return []
    
    def scan_all_markets(self, max_markets=500):
        """Scan all active markets"""
        print(f"🔍 Scanning Polymarket for active markets...")
        print(f"⏳ This may take a minute...\n")
        
        all_markets = []
        offset = 0
        limit = 100
        
        while len(all_markets) < max_markets:
            markets = self.get_markets(limit=limit, offset=offset)
            if not markets:
                break
            all_markets.extend(markets)
            offset += limit
            time.sleep(0.5)
            
            if len(markets) < limit:
                break
        
        print(f"✅ Found {len(all_markets)} active markets\n")
        
        # Convert to DataFrame
        market_data = []
        for m in all_markets:
            # Convert volume to float
            volume_raw = m.get("volume", 0)
            try:
                volume = float(volume_raw) if volume_raw else 0.0
            except (ValueError, TypeError):
                volume = 0.0
            
            # Convert liquidity to float
            liquidity_raw = m.get("liquidity", 0)
            try:
                liquidity = float(liquidity_raw) if liquidity_raw else 0.0
            except (ValueError, TypeError):
                liquidity = 0.0
            
            # Extract category
            category = m.get("category") or m.get("Category") or "Uncategorized"
            if not category or category == "":
                category = "Uncategorized"
            
            market_data.append({
                "condition_id": m.get("conditionId") or m.get("condition_id"),
                "question": m.get("question"),
                "category": category,
                "end_date": m.get("endDateIso") or m.get("end_date_iso") or m.get("endDate"),
                "volume": volume,
                "liquidity": liquidity,
                "active": m.get("active", False),
                "closed": m.get("closed", False),
                "slug": m.get("slug", "")
            })
        
        df = pd.DataFrame(market_data)
        return df
    
    def find_high_value_markets(self, df, min_volume=10000):
        """Filter for high-volume markets"""
        high_value = df[
            (df["volume"] >= min_volume) &
            (df["active"] == True) &
            (df["closed"] == False)
        ].copy()
        
        high_value = high_value.sort_values("volume", ascending=False)
        return high_value
    
    def categorize_markets(self, markets):
        """Categorize markets by type for analysis"""
        categories = {
            "fed_rates": [],
            "commodities": [],
            "weather": [],
            "sports_nfl": [],
            "sports_nba": [],
            "crypto": [],
            "politics": [],
            "other": []
        }
        
        for market in markets:
            question = market.get("question", "").lower()
            category = market.get("category", "").lower()
            
            if "fed" in question or "federal reserve" in question or "interest rate" in question or "fomc" in question:
                categories["fed_rates"].append(market)
            elif any(word in question for word in ["silver", "gold", "oil", "commodity", "copper", "platinum"]):
                categories["commodities"].append(market)
            elif any(word in question for word in ["temperature", "weather", "rain", "snow", "climate", "hottest", "coldest"]):
                categories["weather"].append(market)
            elif "nfl" in question or "super bowl" in question or "football" in question:
                categories["sports_nfl"].append(market)
            elif "nba" in question or "basketball" in question:
                categories["sports_nba"].append(market)
            elif any(word in question for word in ["bitcoin", "ethereum", "crypto", "btc", "eth", "sol", "solana"]):
                categories["crypto"].append(market)
            elif "politics" in category or "election" in question or "trump" in question or "deport" in question:
                categories["politics"].append(market)
            else:
                categories["other"].append(market)
        
        return categories
    
    def export_scan_results(self, df, filename=None):
        """Export results to CSV"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"polymarket_scan_{timestamp}.csv"
        
        filepath = f"D:/fantasy_bot/scripts/polymarket/{filename}"
        df.to_csv(filepath, index=False)
        print(f"💾 Results saved to: {filepath}")
        return filepath

def main():
    """Run the market scanner"""
    scanner = PolymarketScanner()
    
    # Scan all markets
    df = scanner.scan_all_markets(max_markets=500)
    
    # Show summary statistics
    print("=" * 80)
    print("POLYMARKET MARKET SUMMARY")
    print("=" * 80)
    print(f"\nTotal Active Markets: {len(df)}")
    print(f"\nTop Categories:")
    if len(df) > 0:
        print(df["category"].value_counts().head(10))
    
    # Find high-value markets
    high_value = scanner.find_high_value_markets(df, min_volume=50000)
    print(f"\n\nHigh-Value Markets (Volume > $50K): {len(high_value)}")
    
    if len(high_value) > 0:
        print("\nTop 20 by Volume:")
        display_cols = ["question", "volume", "liquidity", "category"]
        print(high_value[display_cols].head(20).to_string())
    
    # Categorize for analysis
    categories = scanner.categorize_markets(df.to_dict("records"))
    print("\n\n📊 Markets by Analysis Category:")
    print(f"Fed Rates: {len(categories['fed_rates'])}")
    print(f"Commodities: {len(categories['commodities'])}")
    print(f"Weather/Climate: {len(categories['weather'])}")
    print(f"NFL Sports: {len(categories['sports_nfl'])}")
    print(f"NBA Sports: {len(categories['sports_nba'])}")
    print(f"Crypto: {len(categories['crypto'])}")
    print(f"Politics: {len(categories['politics'])}")
    print(f"Other: {len(categories['other'])}")
    
    # Export results
    scanner.export_scan_results(df)
    scanner.export_scan_results(high_value, "polymarket_high_value_markets.csv")
    
    print("\n✅ Scan complete!")
    print("\nNext steps:")
    print("1. Review CSV files for opportunities")
    print("2. Check high_value_markets.csv for best targets")
    print("3. Run fed_analyzer.py for Fed rate arbitrage")

if __name__ == "__main__":
    main()

