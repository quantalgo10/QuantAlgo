#!/bin/bash
# Rebuild frontend and publish to /var/www/quantalgo (formatTime IssueDetail fix).
# Run on VPS as root:  bash /opt/quantalgo/app/scripts/deploy_fe_formatTime_fix.sh
set -euo pipefail
export TZ=Asia/Kolkata

FE_SRC="/opt/quantalgo/app/frontend"
WWW="/var/www/quantalgo"
STAGE="/tmp/fe_dist_new"
NODE_IMAGE="${NODE_IMAGE:-node:20-bookworm}"

echo "=== $(date '+%F %T %Z') FE deploy (formatTime fix) ==="

# Sanity: fixed source must exist
grep -q 'Module-scoped so IssueDetail' "$FE_SRC/src/components/ErrorDashboard.jsx" \
  || { echo "ERROR: expected formatTime hoist missing in ErrorDashboard.jsx"; exit 1; }

# Build with Docker Node (host has no npm)
echo "=== npm ci + build via $NODE_IMAGE ==="
docker run --rm \
  -v "$FE_SRC:/app" \
  -w /app \
  "$NODE_IMAGE" \
  bash -lc 'npm ci && npm run build'

test -f "$FE_SRC/dist/index.html" || { echo "ERROR: dist/index.html missing after build"; exit 1; }

# Stage clean copy for atomic-ish publish
rm -rf "$STAGE"
mkdir -p "$STAGE"
rsync -a "$FE_SRC/dist/" "$STAGE/"

# Backup live site, then publish
TS=$(date +%Y%m%d_%H%M%S)
echo "=== backup $WWW -> ${WWW}.bak.$TS ==="
cp -a "$WWW" "${WWW}.bak.$TS"

echo "=== rsync -> $WWW ==="
rsync -a --delete "$STAGE/" "$WWW/"
test -f "$WWW/index.html"

# Permissions for Caddy
chown -R caddy:caddy "$WWW" 2>/dev/null || chown -R www-data:www-data "$WWW" 2>/dev/null || true
chmod -R a+rX "$WWW"
systemctl reload caddy 2>/dev/null || true

# Verify fix landed in published Admin chunk
ADMIN_JS=$(ls -1 "$WWW"/assets/Admin-*.js 2>/dev/null | head -1 || true)
echo "Admin chunk: ${ADMIN_JS:-NONE}"
if [[ -n "${ADMIN_JS}" ]] && grep -q 'Asia/Kolkata' "$ADMIN_JS"; then
  echo "VERIFY_OK: Asia/Kolkata present in Admin bundle"
else
  echo "WARN: could not confirm IST formatter in Admin chunk (minified names may differ)"
fi

echo "Live asset refs:"
grep -oE 'assets/Admin-[^"]+\.js' "$WWW/index.html" | head -3 || true
echo "DEPLOYED_OK — hard-refresh https://quantalgo.rudrapriyam.in/admin"
