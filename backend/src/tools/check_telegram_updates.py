"""Check pending Telegram updates"""
import requests
import os
from dotenv import load_dotenv
load_dotenv()

token = os.getenv('TELEGRAM_BOT_TOKEN') or os.getenv('TELEGRAM_TOKEN')
url = f'https://api.telegram.org/bot{token}/getUpdates'
response = requests.get(url, timeout=10)
data = response.json()

print('Full response:', data)
print()
print('Response OK:', data.get('ok'))
print('Updates count:', len(data.get('result', [])))

if data.get('result'):
    print('\nRecent messages:')
    for u in data['result'][-5:]:
        msg = u.get('message', {})
        text = msg.get('text', 'N/A')
        chat_id = msg.get('chat', {}).get('id', 'N/A')
        print(f"  - Update ID: {u['update_id']}")
        print(f"    Chat ID: {chat_id}")
        print(f"    Text: {text}")
        print()
else:
    print('\nNo pending updates (this is normal if bot already processed them)')
