"""
Quick test script to verify Telegram Bot Commands are working
"""
import sys
import os

# Add parent directories to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from utils.telegram_bot import TelegramBotHandler

def test_bot():
    print("=" * 50)
    print("🤖 TELEGRAM BOT COMMAND TEST")
    print("=" * 50)
    
    bot = TelegramBotHandler()
    
    print(f"\n📋 Configuration:")
    print(f"   Bot Token: {'✅ Set' if bot.token else '❌ Missing'}")
    print(f"   Chat ID: {'✅ Set' if bot.chat_id else '❌ Missing'}")
    print(f"   Bot Enabled: {'✅ Yes' if bot.enabled else '❌ No'}")
    
    if not bot.enabled:
        print("\n❌ Bot is NOT enabled. Check your .env file.")
        return False
    
    print("\n📤 Starting bot (will listen for 30 seconds)...")
    print("   Send /help to your bot to test!")
    print("   Press Ctrl+C to stop early.\n")
    
    bot.start()
    
    try:
        import time
        for i in range(30, 0, -1):
            print(f"\r   Listening... {i}s remaining", end="", flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\n   Stopped by user.")
    
    bot.stop()
    print("\n✅ Bot test complete!")
    return True

if __name__ == "__main__":
    test_bot()
