# Polymarket Multi-Category Arbitrage System

**QUICK START GUIDE**

## What This Does
Scans Polymarket for mispriced prediction markets across multiple categories (Fed rates, weather, commodities, sports, crypto) by comparing to authoritative data sources.

## Files

### 1. polymarket_scanner.py
Scans all active markets and categorizes them.

Usage: `python polymarket_scanner.py`

### 2. fed_analyzer.py  
Finds Fed rate arbitrage by comparing Polymarket to CME FedWatch.

Usage: `python fed_analyzer.py`

## How To Run

1. Open terminal in this directory
2. Run: `python polymarket_scanner.py` to see all markets
3. Run: `python fed_analyzer.py` to find Fed opportunities
4. Review CSV files generated

## Next Steps
- Review opportunities in CSV files
- Set up Polymarket account to place bets
- Build weather and commodity analyzers

## The Edge
Retail Polymarket traders misprice events with clear professional data sources. We calculate true probabilities and trade the difference.

**See full documentation in artifacts above**

