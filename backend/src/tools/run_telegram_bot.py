"""
Run Telegram Bot standalone for testing
Press Ctrl+C to stop
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv(override=True)

# Force the correct credentials
os.environ['TELEGRAM_BOT_TOKEN'] = '7836552815:AAGBTWZfgEBdlertEpLcIW_KaY-bPdqKhQI'
os.environ['TELEGRAM_CHAT_ID'] = '7904363041'

from utils.notifier import get_bot_controller, get_notifier
import time

print("=" * 50)
print("🤖 QUANTALGO TELEGRAM BOT (Unified)")
print("=" * 50)

# Get notifier and bot controller
notifier = get_notifier()
notifier.telegram_token = '7836552815:AAGBTWZfgEBdlertEpLcIW_KaY-bPdqKhQI'
notifier.telegram_chat_id = '7904363041'
notifier.telegram_enabled = True

bot = get_bot_controller()
bot.token = '7836552815:AAGBTWZfgEBdlertEpLcIW_KaY-bPdqKhQI'
bot.chat_id = '7904363041'
bot.enabled = True

print(f"Token: {bot.token[:20]}...")
print(f"Chat ID: {bot.chat_id}")
print("=" * 50)
print("Bot starting... Send commands in Telegram!")
print("Press Ctrl+C to stop")
print("=" * 50)

bot.start()

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("\nStopping bot...")
    bot.stop()
    print("Bot stopped.")
