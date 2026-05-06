"""trading.py — Unified trading interface for .condo"""

import json, os, urllib.request, urllib.parse, time
from pathlib import Path

# Load from .env or environment
def _env(key, default=''):
    env_file = Path(__file__).parent / '.env'
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith(key + '='):
                return line.split('=', 1)[1].strip().strip('"').strip("'")
    return os.environ.get(key, default)

ALPACA_KEY = _env('ALPACA_API_KEY')
ALPACA_SECRET = _env('ALPACA_SECRET_KEY')
ALPACA_BASE = _env('ALPACA_BASE_URL', 'https://paper-api.alpaca.markets')

# Cache
_cache = {}
CACHE_TTL = 30

class AlpacaAPI:
    """Alpaca Markets trading API (paper + live)"""

    def __init__(self):
        self.key = ALPACA_KEY
        self.secret = ALPACA_SECRET
        self.base = ALPACA_BASE.rstrip('/')

    def is_configured(self):
        return bool(self.key and self.secret)

    def _request(self, method, path, data=None):
        url = f'{self.base}{path}'
        headers = {
            'APCA-API-KEY-ID': self.key,
            'APCA-API-SECRET-KEY': self.secret,
            'Content-Type': 'application/json',
        }
        body = json.dumps(data).encode() if data else None
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        resp = urllib.request.urlopen(req, timeout=15)
        raw = resp.read()
        if not raw:
            return {}
        return json.loads(raw)

    def get_account(self):
        """Get account info: balance, buying power, equity, etc."""
        return self._request('GET', '/v2/account')

    def get_positions(self):
        """Get all open positions"""
        return self._request('GET', '/v2/positions')

    def get_position(self, symbol):
        """Get position for a specific symbol"""
        try:
            return self._request('GET', f'/v2/positions/{symbol}')
        except Exception:
            return None

    def place_order(self, symbol, qty, side, order_type='market', time_in_force='day', limit_price=None):
        """Place an order. side='buy'|'sell', order_type='market'|'limit'|'stop'"""
        order = {
            'symbol': symbol,
            'qty': str(qty),
            'side': side,
            'type': order_type,
            'time_in_force': time_in_force,
        }
        if limit_price and order_type == 'limit':
            order['limit_price'] = str(limit_price)
        return self._request('POST', '/v2/orders', order)

    def get_orders(self, status='all', limit=20):
        """Get orders. status='open'|'closed'|'all'"""
        return self._request('GET', f'/v2/orders?status={status}&limit={limit}')

    def cancel_order(self, order_id):
        """Cancel a pending order"""
        return self._request('DELETE', f'/v2/orders/{order_id}')

    def cancel_all_orders(self):
        """Cancel all open orders"""
        return self._request('DELETE', '/v2/orders')

# Broker registry
_brokers = {
    'alpaca': AlpacaAPI,
}

def get_broker(name='alpaca'):
    cls = _brokers.get(name)
    if not cls:
        return None
    return cls()

def trading_status():
    """Return status of all configured trading brokers"""
    status = {}
    for name, cls in _brokers.items():
        broker = cls()
        configured = broker.is_configured()
        connected = False
        account = None
        if configured:
            try:
                account = broker.get_account()
                connected = True
            except Exception:
                pass
        status[name] = {
            'configured': configured,
            'connected': connected,
            'paper': 'paper' in (getattr(broker, 'base', '') or ''),
            'account': {
                'equity': float(account.get('equity', 0)) if account else 0,
                'buying_power': float(account.get('buying_power', 0)) if account else 0,
                'cash': float(account.get('cash', 0)) if account else 0,
            } if account else None,
        }
    return status
