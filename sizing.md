
## Objective

Add dynamic position sizing to the paper trader using confidence-based sizing with liquidity adjustments and exposure caps.

## Current State

Right now all positions are fixed at $10 per side.
Need to make size dynamic based on:
1. Signal confidence (how strong is the opportunity)
2. Market quality (liquidity, spread)
3. Risk limits (exposure caps)

## Sizing Logic

### Step 1: Confidence Score (0-100)
```python
def calculate_confidence_score(market, prices):
    """
    Calculate 0-100 confidence score based on multiple signals.
    Higher score = stronger signal = larger position.
    """
    score = 50  # Start at neutral
    
    # Signal 1: Premium mispricing
    combined = prices['yes_price'] + prices['no_price']
    if combined >= 1.15:
        score += 25  # Extreme mispricing
    elif combined >= 1.10:
        score += 20  # Strong mispricing
    elif combined >= 1.05:
        score += 10  # Moderate mispricing
    
    # Signal 2: Balance (for premium capture)
    spread = abs(prices['yes_price'] - prices['no_price'])
    if spread <= 0.05:
        score += 15  # Very balanced
    elif spread <= 0.10:
        score += 10  # Balanced
    elif spread <= 0.15:
        score += 5   # Somewhat balanced
    
    # Signal 3: Time window
    time_min = market['time_remaining'] / 60
    if 6 <= time_min <= 10:
        score += 15  # Sweet spot
    elif 5 <= time_min <= 12:
        score += 10  # Good window
    elif 4 <= time_min <= 13:
        score += 5   # Acceptable
    
    # Signal 4: Liquidity
    # (Estimate from price ranges - if prices are 10-90¢, decent liquidity)
    if 0.15 <= prices['yes_price'] <= 0.85:
        score += 10
    
    return min(score, 100)
```

### Step 2: Score → Base Size Mapping
```python
BASE_SIZE = 10  # $10 baseline

def score_to_base_size(confidence_score):
    """Map confidence score to base position size."""
    if confidence_score < 55:
        return 0  # Skip trade
    elif confidence_score < 65:
        return BASE_SIZE * 0.5  # $5
    elif confidence_score < 75:
        return BASE_SIZE * 1.0  # $10
    elif confidence_score < 85:
        return BASE_SIZE * 2.0  # $20
    else:  # 85-100
        return BASE_SIZE * 3.0  # $30
```

### Step 3: Liquidity Adjustment
```python
def apply_liquidity_factor(base_size, prices):
    """Reduce size if market conditions are poor."""
    factor = 1.0
    
    # Adjust for spread
    spread = abs(prices['yes_price'] - prices['no_price'])
    if spread > 0.20:
        factor *= 0.5  # Wide spread = cut in half
    elif spread > 0.15:
        factor *= 0.75
    
    # Adjust for extreme prices (low liquidity indicator)
    if prices['yes_price'] < 0.10 or prices['yes_price'] > 0.90:
        factor *= 0.7
    if prices['no_price'] < 0.10 or prices['no_price'] > 0.90:
        factor *= 0.7
    
    return base_size * factor
```

### Step 4: Exposure Caps
```python
MAX_PER_MARKET = 50       # $50 max per market
MAX_TOTAL_EXPOSURE = 200  # $200 total exposure
MAX_CONCURRENT = 10       # 10 positions max

def apply_exposure_limits(proposed_size, market_id):
    """
    Ensure we don't exceed risk limits.
    """
    from database import get_total_paper_exposure, get_market_exposure, count_open_paper_positions
    
    # Check concurrent position limit
    if count_open_paper_positions() >= MAX_CONCURRENT:
        return 0
    
    # Check per-market exposure
    market_exposure = get_market_exposure(market_id)
    if market_exposure + proposed_size > MAX_PER_MARKET:
        proposed_size = MAX_PER_MARKET - market_exposure
    
    # Check total exposure
    total_exposure = get_total_paper_exposure()
    if total_exposure + proposed_size > MAX_TOTAL_EXPOSURE:
        proposed_size = MAX_TOTAL_EXPOSURE - total_exposure
    
    return max(proposed_size, 0)
```

### Complete Pipeline
```python
def calculate_position_size(market, prices):
    """
    Full sizing logic combining all factors.
    Returns size in dollars (for ONE side).
    Total position will be 2× this (YES + NO).
    """
    # Step 1: Calculate confidence
    confidence = calculate_confidence_score(market, prices)
    
    # Step 2: Map to base size
    base_size = score_to_base_size(confidence)
    if base_size == 0:
        return 0
    
    # Step 3: Liquidity adjustment
    adjusted_size = apply_liquidity_factor(base_size, prices)
    
    # Step 4: Exposure limits
    final_size = apply_exposure_limits(adjusted_size, market['id'])
    
    # Step 5: Round to $1 increments
    final_size = round(final_size)
    
    return final_size
```

## Integration Points

### Update paper_trader_worker.py

**In enter_position() method:**
```python
# OLD:
yes_shares = 10.0 / yes_price
no_shares = 10.0 / no_price

# NEW:
size_per_side = calculate_position_size(market, prices)
if size_per_side == 0:
    return  # Skip trade
    
yes_shares = size_per_side / yes_price
no_shares = size_per_side / no_price
```

### Add Database Helpers

Need these helper functions in database.py:
```python
def get_market_exposure(market_id):
    """Return total $ exposure in a specific market."""
    
def get_total_paper_exposure():
    """Return total $ across all open positions."""
    
def count_open_paper_positions():
    """Return count of open positions."""
```

### Update Dashboard Display

Show confidence score in dashboard:
```
BTC 6:15-6:30PM
Confidence: 87/100 ⭐⭐⭐
Size: $30 
```
