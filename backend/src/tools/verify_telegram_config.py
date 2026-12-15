"""
Quick test script to verify Telegram notifications are working
"""
import sys
import os

# Add parent directories to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from utils.notifier import NotificationManager

def test_telegram():
    print("=" * 50)
    print("🔔 TELEGRAM NOTIFICATION TEST")
    print("=" * 50)
    
    notifier = NotificationManager()
    
    print(f"\n📋 Configuration:")
    print(f"   Telegram Token: {'✅ Set' if notifier.telegram_token else '❌ Missing'}")
    print(f"   Telegram Chat ID: {'✅ Set' if notifier.telegram_chat_id else '❌ Missing'}")
    print(f"   Telegram Enabled: {'✅ Yes' if notifier.telegram_enabled else '❌ No'}")
    
    if not notifier.telegram_enabled:
        print("\n❌ Telegram is NOT enabled. Check your .env file:")
        print("   TELEGRAM_BOT_TOKEN=your_bot_token")
        print("   TELEGRAM_CHAT_ID=your_chat_id")
        return False
    
    print("\n📤 Sending test message...")
    
    # Send a simple test message
    result = notifier.send_telegram(
        "🧪 <b>TEST MESSAGE</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "This is a test from QuantAlgo!\n"
        "If you see this, Telegram notifications are working! ✅\n"
        "━━━━━━━━━━━━━━━━━━",
        priority=True
    )
    
    if result:
        print("✅ Test message sent successfully!")
        print("   Check your Telegram for the message.")
        return True
    else:
        print("❌ Failed to send test message.")
        return False

if __name__ == "__main__":
    success = test_telegram()
    sys.exit(0 if success else 1)
