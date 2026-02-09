# test_webhook.py
import requests
import os
from dotenv import load_dotenv

load_dotenv()

webhook_url = os.getenv("DISCORD_WEBHOOK_URL")

if not webhook_url:
    print("❌ DISCORD_WEBHOOK_URL not found in .env")
else:
    print(f"✅ Webhook URL found: {webhook_url[:50]}...")
    
    # Send test message
    payload = {
        "content": "🧪 Test from Polymarket Scanner",
        "embeds": [{
            "title": "🎉 Discord Connected!",
            "description": "If you see this, webhook is working!",
            "color": 0x00ff00,
            "fields": [
                {"name": "Status", "value": "✅ Online", "inline": True},
                {"name": "Test", "value": "Success", "inline": True}
            ]
        }]
    }
    
    response = requests.post(webhook_url, json=payload)
    
    if response.status_code == 204:
        print("✅ Message sent successfully!")
    else:
        print(f"❌ Failed: {response.status_code}")
        print(f"Response: {response.text}")