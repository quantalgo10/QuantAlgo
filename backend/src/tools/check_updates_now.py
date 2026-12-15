import requests
token = '7836552815:AAGBTWZfgEBdlertEpLcIW_KaY-bPdqKhQI'

# Check for updates
url = f'https://api.telegram.org/bot{token}/getUpdates'
r = requests.get(url, timeout=10)
data = r.json()
print('OK:', data.get('ok'))
print('Updates:', len(data.get('result', [])))
for u in data.get('result', []):
    msg = u.get('message', {})
    text = msg.get('text', 'N/A')
    chat_id = msg.get('chat', {}).get('id')
    print(f"  Update ID: {u.get('update_id')}, Chat: {chat_id}, Text: {text}")
