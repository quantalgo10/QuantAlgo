"""
Fetch and display all errors from Sentry using the API
Enhanced with filtering, export, and analytics
"""
import os
import sys
import json
import requests
from datetime import datetime
from collections import Counter
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration - Update these with your Sentry details
SENTRY_AUTH_TOKEN = os.getenv('SENTRY_AUTH_TOKEN')
SENTRY_ORG = os.getenv('SENTRY_ORG', 'your-org')
SENTRY_PROJECT = os.getenv('SENTRY_PROJECT', 'quantalgo')

if not SENTRY_AUTH_TOKEN:
    print("❌ SENTRY_AUTH_TOKEN not found in .env")
    print("Get your token from: https://sentry.io/settings/account/api/auth-tokens/")
    exit(1)

def fetch_sentry_issues(stats_period="14d", status="unresolved", limit=100):
    """Fetch issues from Sentry API"""
    url = f"https://sentry.io/api/0/projects/{SENTRY_ORG}/{SENTRY_PROJECT}/issues/"
    
    headers = {
        "Authorization": f"Bearer {SENTRY_AUTH_TOKEN}"
    }
    
    params = {
        "statsPeriod": stats_period,  # 14d, 24h, 30d
        "query": f"is:{status}",      # unresolved, resolved, ignored
        "limit": limit
    }
    
    print(f"🔍 Fetching {status} issues from last {stats_period}...")
    response = requests.get(url, headers=headers, params=params, timeout=30)
    
    if response.status_code != 200:
        print(f"❌ Error: {response.status_code}")
        print(response.text)
        return []
    
    return response.json()

def analyze_errors(issues):
    """Analyze error patterns and provide insights"""
    if not issues:
        return {}
    
    # Helper to safely convert count to int
    def safe_int(value):
        try:
            return int(value) if value else 0
        except (ValueError, TypeError):
            return 0
    
    total_events = sum(safe_int(issue.get('count', 0)) for issue in issues)
    
    # Group by level
    by_level = Counter(issue.get('level', 'unknown') for issue in issues)
    
    # Group by location
    by_location = Counter(issue.get('culprit', 'Unknown') for issue in issues)
    
    # Find top issues by event count
    top_issues = sorted(issues, key=lambda x: safe_int(x.get('count', 0)), reverse=True)[:10]
    
    return {
        'total_issues': len(issues),
        'total_events': total_events,
        'by_level': dict(by_level),
        'top_locations': dict(by_location.most_common(10)),
        'top_issues': [(issue.get('title'), safe_int(issue.get('count', 0))) for issue in top_issues]
    }

def display_issues(issues, show_details=True, filter_level=None):
    """Display issues in readable format with optional filtering"""
    if not issues:
        print("✅ No issues found!")
        return
    
    # Helper to safely convert count to int
    def safe_int(value):
        try:
            return int(value) if value else 0
        except (ValueError, TypeError):
            return 0
    
    # Apply filter
    if filter_level:
        issues = [i for i in issues if i.get('level', '').lower() == filter_level.lower()]
        if not issues:
            print(f"✅ No {filter_level} issues found!")
            return
    
    print(f"\n{'='*100}")
    print(f"Found {len(issues)} issues:")
    print(f"{'='*100}\n")
    
    for i, issue in enumerate(issues, 1):
        # Extract key information
        title = issue.get('title', 'Unknown')
        count = safe_int(issue.get('count', 0))
        user_count = safe_int(issue.get('userCount', 0))
        level = issue.get('level', 'error')
        first_seen = issue.get('firstSeen', '')
        last_seen = issue.get('lastSeen', '')
        status = issue.get('status', 'unknown')
        permalink = issue.get('permalink', '')
        
        # Get culprit (file/function where error occurred)
        culprit = issue.get('culprit', 'Unknown location')
        
        # Format dates
        if last_seen:
            try:
                last_seen_dt = datetime.fromisoformat(last_seen.replace('Z', '+00:00'))
                last_seen = last_seen_dt.strftime('%Y-%m-%d %H:%M:%S')
            except:
                pass
        
        if show_details:
            print(f"[{i}] {level.upper()}: {title}")
            print(f"    Location: {culprit}")
            print(f"    Count: {count} events | Users affected: {user_count}")
            print(f"    Last seen: {last_seen}")
            print(f"    Status: {status}")
            print(f"    URL: {permalink}")
            print()
        else:
            print(f"[{i}] {level.upper()}: {title[:80]} ({count} events)")

def export_to_json(issues, filename="sentry_errors.json"):
    """Export issues to JSON file"""
    try:
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(issues, f, indent=2, default=str)
        print(f"✅ Exported {len(issues)} issues to {filename}")
    except Exception as e:
        print(f"❌ Export failed: {e}")

def main():
    import argparse
    parser = argparse.ArgumentParser(description='Fetch Sentry errors with filtering and analytics')
    parser.add_argument('--period', default='14d', help='Time period (14d, 24h, 30d)')
    parser.add_argument('--limit', type=int, default=100, help='Max issues to fetch')
    parser.add_argument('--level', choices=['error', 'warning', 'info', 'debug'], help='Filter by level')
    parser.add_argument('--export', metavar='FILE', help='Export to JSON file')
    parser.add_argument('--summary', action='store_true', help='Show only summary, not details')
    parser.add_argument('--analytics', action='store_true', help='Show error analytics')
    
    args = parser.parse_args()
    
    print("=" * 100)
    print("SENTRY ERROR REPORT")
    print("=" * 100)
    
    # Fetch unresolved issues
    print(f"\n📊 Unresolved Issues (last {args.period}):")
    unresolved = fetch_sentry_issues(stats_period=args.period, status="unresolved", limit=args.limit)
    
    if args.analytics:
        analysis = analyze_errors(unresolved)
        print(f"\n📈 Analytics:")
        print(f"   Total Issues: {analysis['total_issues']}")
        print(f"   Total Events: {analysis['total_events']}")
        print(f"   By Level: {analysis['by_level']}")
        print(f"\n   Top 5 Issues by Event Count:")
        for title, count in analysis['top_issues'][:5]:
            print(f"      • {title[:70]} ({count} events)")
        print()
    
    display_issues(unresolved, show_details=not args.summary, filter_level=args.level)
    
    if args.export:
        export_to_json(unresolved, args.export)
    
    # Optionally fetch resolved issues
    if not args.summary:
        choice = input("\nFetch resolved issues? (y/n): ").strip().lower()
        if choice == 'y':
            print(f"\n📊 Resolved Issues (last {args.period}):")
            resolved = fetch_sentry_issues(stats_period=args.period, status="resolved", limit=50)
            display_issues(resolved, show_details=True, filter_level=args.level)
    
    # Summary
    print("\n" + "="*100)
    print(f"Summary: {len(unresolved)} unresolved issues")
    if args.level:
        print(f"Filtered by level: {args.level}")
    print("="*100)

if __name__ == "__main__":
    main()
