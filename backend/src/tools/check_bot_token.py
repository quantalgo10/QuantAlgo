"""Check Telegram bot token validity"""
import requests
import os
from dotenv import load_dotenv
load_dotenv()

token = os.getenv('TELEGRAM_BOT_TOKEN') or os.getenv('TELEGRAM_TOKEN')
print(f'Token length: {len(token) if token else 0}')
print(f'Token preview: {token[:15]}... (hidden)')

# Test getMe endpoint
url = f'https://api.telegram.org/bot{token}/getMe'
response = requests.get(url, timeout=10)
data = response.json()
print(f'\ngetMe response:')
print(f'  OK: {data.get("ok")}')
if data.get('ok'):
    result = data.get('result', {})
    print(f'  Bot ID: {result.get("id")}')
    print(f'  Bot Name: {result.get("first_name")}')
    print(f'  Bot Username: @{result.get("username")}')
else:
    print(f'  Error: {data.get("description")}')
