#!/bin/bash
# .condo — Start all services
# Usage: ./start.sh [--stop]

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
YACY_DIR="/usr/share/yacy"

stop_all() {
    echo "[.condo] Stopping services..."
    pkill -f "python3 server.py" 2>/dev/null
    sudo pkill -f "net.yacy.yacy" 2>/dev/null
    sleep 2
    echo "[.condo] Stopped."
}

if [ "$1" = "--stop" ]; then
    stop_all
    exit 0
fi

# Stop any existing instances first
stop_all

echo "[.condo] Starting admin console (port 8787)..."
cd "$SCRIPT_DIR"
python3 server.py > /tmp/condo-admin.log 2>&1 &
ADMIN_PID=$!

echo "[.condo] Starting YaCy search engine (port 8090)..."
cd "$YACY_DIR"
CLASSPATH=$(find lib -name "*.jar" | tr '\n' ':')
sudo -u yacy java -server -Xss256k -Xmx512m \
    -Djava.net.preferIPv4Stack=true \
    -Djava.awt.headless=true \
    -classpath "$CLASSPATH" net.yacy.yacy > /tmp/condo-yacy.log 2>&1 &
YACY_PID=$!

echo "[.condo] Waiting for services..."

# Wait for admin
for i in $(seq 1 10); do
    curl -s --max-time 2 -o /dev/null http://127.0.0.1:8787/login && break
    sleep 1
done
echo "[.condo] Admin:  http://localhost:8787  (PID $ADMIN_PID)"

# Wait for YaCy
for i in $(seq 1 20); do
    code=$(curl -s --max-time 2 -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/ 2>/dev/null)
    [ "$code" = "200" ] && break
    sleep 3
done
echo "[.condo] Search: http://localhost:8090  (PID $YACY_PID)"
echo "[.condo] Docs:   http://localhost:8787/docs/en/"
echo "[.condo] Login:  see admin/login (admin/admin on first run)"
echo ""
echo "[.condo] All services running. Use './start.sh --stop' to stop."
