"""
Polymarket Fed Rate Decision Analyzer
Compares Polymarket Fed markets to CME FedWatch Tool
"""

import requests
import pandas as pd
from datetime import datetime
import json

class FedRateAnalyzer:
    def __init__(self):
        self.gamma_api = "https://gamma-api.polymarket.com"
        self.clob_api = "https://clob.polymarket.com"
        
    def get_fed_markets(self):
        """Find all Fed rate decision markets"""
        print("🔍 Searching for Fed rate markets on Polymarket...")
        
        url = f"{self.gamma_api}/markets"
        params = {"limit": 100, "closed": "false"}
        
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            markets = response.json()
            
            if not isinstance(markets, list):
                markets = markets.get("data", [])
            
            # Filter for Fed-related markets
            fed_markets = []
            for market in markets:
                question = market.get("question", "").lower()
                if any(keyword in question for keyword in ["fed", "federal reserve", "fomc", "interest rate decision", "rate decision"]):
                    fed_markets.append(market)
            
            print(f"✅ Found {len(fed_markets)} Fed rate markets\n")
            return fed_markets
            
        except Exception as e:
            print(f"❌ Error: {e}")
            return []
    
    def get_cme_fedwatch_probabilities(self):
        """Get CME FedWatch probabilities (manually entered for now)"""
        print("📊 CME FedWatch probabilities (January 2026 meeting)...")
        
        # TODO: Scrape this from CME FedWatch Tool
        # For now, manually enter latest probabilities
        cme_probs = {
            "meeting_date": "2026-01-29",
            "probabilities": {
                "no_change": 0.96,
                "rate_cut_25bp": 0.03,
                "rate_hike_25bp": 0.01
            },
            "current_rate": "4.25-4.50",
            "source": "CME FedWatch Tool (Manual Entry)",
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
        print(f"   No Change: {cme_probs['probabilities']['no_change']*100:.1f}%")
        print(f"   Rate Cut 25bp: {cme_probs['probabilities']['rate_cut_25bp']*100:.1f}%")
        print(f"   Rate Hike 25bp: {cme_probs['probabilities']['rate_hike_25bp']*100:.1f}%\n")
        
        return cme_probs
    
    def analyze_fed_opportunities(self):
        """Find Fed arbitrage opportunities"""
        print("=" * 80)
        print("POLYMARKET FED RATE ARBITRAGE ANALYZER")
        print("=" * 80)
        print()
        
        fed_markets = self.get_fed_markets()
        cme_data = self.get_cme_fedwatch_probabilities()
        
        if not fed_markets:
            print("❌ No Fed markets found")
            return pd.DataFrame()
        
        opportunities = []
        
        for market in fed_markets:
            question = market.get("question", "")
            volume_raw = market.get("volume", 0)
            
            try:
                volume = float(volume_raw) if volume_raw else 0.0
            except:
                volume = 0.0
            
            print(f"📈 {question}")
            print(f"   Volume: ${volume:,.0f}")
            print(f"   ⚠️  Price data requires CLOB API integration")
            print()
        
        print("\n" + "=" * 80)
        print("✅ Analysis complete!")
        print("\nNOTE: Full price analysis requires:")
        print("1. CLOB API token integration")
        print("2. Live CME FedWatch scraping")
        print("3. Orderbook price fetching")
        print("\nFor now, browse these markets on Polymarket.com manually")
        print("=" * 80)
        
        return pd.DataFrame()

def main():
    analyzer = FedRateAnalyzer()
    analyzer.analyze_fed_opportunities()

if __name__ == "__main__":
    main()

