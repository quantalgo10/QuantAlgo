"""Test bot response directly"""
import requests
import time

token = '7836552815:AAGBTWZfgEBdlertEpLcIW_KaY-bPdqKhQI'
chat_id = '7904363041'

# First, clear old updates by getting them with offset
url = f'https://api.telegram.org/bot{token}/getUpdates'
r = requests.get(url, timeout=10)
data = r.json()
if data.get('result'):
    last_id = data['result'][-1]['update_id']
    # Mark as read
    requests.get(f'{url}?offset={last_id + 1}', timeout=10)
    print(f'Cleared {len(data["result"])} old updates')

# Send help response directly
help_text = """📱 <b>AVAILABLE COMMANDS</b>
━━━━━━━━━━━━━━━━━━
<b>📊 Information:</b>
/status - System status
/position - Active trade details
/pnl - Today's P&L
/stats - Trade statistics
/mode - Current trading mode
/health - System health check
━━━━━━━━━━━━━━━━━━
<b>⚙️ Control:</b>
/pause - Pause trading
/resume - Resume trading
/exit - Force exit position
━━━━━━━━━━━━━━━━━━
/help - Show this message"""

send_url = f'https://api.telegram.org/bot{token}/sendMessage'
payload = {
    'chat_id': chat_id,
    'text': help_text,
    'parse_mode': 'HTML'
}
r = requests.post(send_url, json=payload, timeout=10)
print('Send response:', r.json().get('ok'))
if r.json().get('ok'):
    print('✅ Help message sent! Check Telegram!')
else:
    print('Error:', r.json())
