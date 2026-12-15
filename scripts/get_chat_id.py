"""Get your Telegram Chat ID"""
import os
from dotenv import load_dotenv
import requests

load_dotenv()

token = os.getenv('TELEGRAM_BOT_TOKEN') or os.getenv('TELEGRAM_TOKEN')

print("=" * 50)
print("GET YOUR TELEGRAM CHAT ID")
print("=" * 50)
print("1. Open Telegram and message @QuantAlgoAI_bot")
print("2. Send /start or any message")
print("3. Run this script again")
print("=" * 50)

url = f'https://api.telegram.org/bot{token}/getUpdates'
r = requests.get(url, timeout=10)
data = r.json()

if data.get('ok') and data.get('result'):
    print("\nRecent messages found:")
    seen = set()
    for update in data['result']:
        if 'message' in update:
            chat_id = update['message']['chat']['id']
            name = update['message']['from'].get('first_name', 'Unknown')
            if chat_id not in seen:
                seen.add(chat_id)
                print(f"  Chat ID: {chat_id} - From: {name}")
    
    if seen:
        print(f"\n✅ Update your .env file:")
        print(f"   TELEGRAM_CHAT_ID={list(seen)[0]}")
else:
    print("\n⚠️ No messages found. Please message the bot first!")
