import os, time, threading, requests, traceback
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from flask import Flask

app = Flask(__name__)

@app.route('/')
def home(): return "KeepSweepBot LIVE"
@app.route('/health')
def health(): return "OK"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

threading.Thread(target=run_flask, daemon=True).start()

# --- CONFIGURATION ---
TOKEN = os.environ.get("TELEGRAM_TOKEN", "") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
TWELVE_KEY = os.environ.get("TWELVEDATA_API_KEY", "")

print(f"TOKEN set: {bool(TOKEN)} CHAT_ID set: {bool(CHAT_ID)} TWELVE_KEY set: {bool(TWELVE_KEY)}", flush=True)

# --- TIMEZONE FIX (Johannesburg / SAST) ---
BROKER_TZ = ZoneInfo("Africa/Johannesburg")

# --- THE 8 OPTIMIZED PAIRS ---
PAIRS = {
    "EURUSD": "EUR/USD",
    "GBPUSD": "GBP/USD",
    "USDJPY": "USD/JPY",
    "AUDUSD": "AUD/USD",
    "USDCAD": "USD/CAD",
    "XAUUSD": "XAU/USD",
    "GBPJPY": "GBP/JPY",
    "EURJPY": "EUR/JPY"
}

PIP_SIZE = {
    "EURUSD": 0.0001, "GBPUSD": 0.0001, "AUDUSD": 0.0001, "USDCAD": 0.0001,
    "USDJPY": 0.01, "EURJPY": 0.01, "GBPJPY": 0.01,
    "XAUUSD": 0.1
}

MIN_RANGE_PIPS = {
    "EURUSD": 8, "GBPUSD": 10, "AUDUSD": 8, "USDCAD": 8,
    "USDJPY": 8, "EURJPY": 10, "GBPJPY": 15,
    "XAUUSD": 80
}

MIN_SL_PIPS = 3.0
sent = {}

def to_pips(diff, sym):
    return abs(diff) / PIP_SIZE[sym]

def send(msg):
    if not TOKEN or not CHAT_ID:
        print("No Telegram creds", flush=True); return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": CHAT_ID, "text": msg}, timeout=15)
    except Exception as e:
        print(f"Send fail: {e}", flush=True)

def fmt_price(sym, v):
    if sym in ["GBPJPY", "USDJPY", "EURJPY"]: return f"{v:.3f}"
    if sym == "XAUUSD": return f"{v:.2f}"
    return f"{v:.5f}"

def format_signal(sym, strat, direction, entry, sl, tp1, tp2, prev_high, prev_low, candle_time):
    sl_p = to_pips(entry - sl, sym)
    tp1_p = to_pips(tp1 - entry, sym)
    tp2_p = to_pips(tp2 - entry, sym)
    rng = to_pips(prev_high - prev_low, sym)
    
    # Format the time nicely in SAST
    time_str = candle_time.strftime('%H:%M') if hasattr(candle_time, 'strftime') else str(candle_time)
    
    return (
        f"🔥 {sym} | {strat} | {direction}\n"
        f"➡️ Entry: {fmt_price(sym, entry)}\n"
        f"🛑 SL: {fmt_price(sym, sl)} ({sl_p:.1f} pips)\n"
        f"🎯 TP1 Mid: {fmt_price(sym, tp1)} ({tp1_p:.1f} pips)\n"
        f"🎯 TP2 Opposite: {fmt_price(sym, tp2)} ({tp2_p:.1f} pips)\n"
        f"📊 Prev H1: H {fmt_price(sym, prev_high)} / L {fmt_price(sym, prev_low)} | Range {rng:.1f} pips\n"
        f"🕯️ Candle: {time_str} SAST\n"
        f"⚠️ Check MT5, use your risk."
    )

# --- TWELVEDATA INTEGRATION ---
def get_data(symbol, interval):
    if not TWELVE_KEY:
        print("Missing TWELVEDATA_API_KEY", flush=True)
        return None
    interval_map = {"5m": "5min", "1m": "1min", "1h": "1h"}
    td_interval = interval_map.get(interval, interval)
    try:
        url = "https://api.twelvedata.com/time_series"
        params = {
            "symbol": symbol,
            "interval": td_interval,
            "outputsize": 100,
            "apikey": TWELVE_KEY,
            "timezone": "UTC"
        }
        r = requests.get(url, params=params, timeout=15)
        j = r.json()
        if j.get("status") == "error":
            print(f"TwelveData error {symbol}: {j.get('message')}", flush=True)
            return None
        values = j.get("values", [])
        if not values: return None
        
        df = pd.DataFrame(values)
        df = df.rename(columns={"datetime": "time", "open": "o", "high": "h", "low": "l", "close": "c"})
        df["time"] = pd.to_datetime(df["time"])
        df = df.sort_values("time").reset_index(drop=True)
        
        # Convert to SAST
        df["broker"] = df["time"].dt.tz_localize("UTC").dt.tz_convert(BROKER_TZ)
        
        for col in ["o", "h", "l", "c"]:
            df[col] = df[col].astype(float)
        return df[["broker", "o", "h", "l", "c"]]
    except Exception as e:
        print(f"get_data error {symbol}: {e}", flush=True)
        return None

def get_just_closed_h1(df5):
    if df5 is None or df5.empty: return None
    df = df5.set_index('broker').resample('1h').agg({'o':'first','h':'max','l':'min','c':'last'}).dropna()
    if len(df) < 2: return None
    row = df.iloc[-2]
    return {"high": float(row["h"]), "low": float(row["l"]), "close": float(row["c"]), "time": df.index[-2]}

# --- STRATEGY 1: 5m Sweep ---
def check_s1(sym, df5, prev):
    if prev is None: return None
    ph, pl = prev["high"], prev["low"]
    rng_pips = to_pips(ph - pl, sym)
    if rng_pips < MIN_RANGE_PIPS[sym]: return None

    now_b = datetime.now(BROKER_TZ)
    hour_start = now_b.replace(minute=0, second=0, microsecond=0)
    df = df5[(df5["broker"] >= hour_start) & (df5["broker"] + pd.Timedelta(minutes=5) <= now_b)].copy()
    if df.empty: return None
    
    current_5m = df.iloc[-1]
    c_high, c_low, c_open, c_close = float(current_5m["h"]), float(current_5m["l"]), float(current_5m["o"]), float(current_5m["c"])
    
    if current_5m["broker"].minute > 45: return None

    if c_low < pl and c_close > pl:
        if c_close > c_open:
            entry = c_close; sl = c_low - (2 * PIP_SIZE[sym])
            tp1 = (ph + pl) / 2; tp2 = ph
            if entry >= tp1: return None
            if to_pips(entry - sl, sym) < MIN_SL_PIPS: return None
            if to_pips(entry - sl, sym) > 40: return None
            return ("STRATEGY 1", "BUY 🟢", entry, sl, tp1, tp2, current_5m["broker"])

    if c_high > ph and c_close < ph:
        if c_close < c_open:
            entry = c_close; sl = c_high + (2 * PIP_SIZE[sym])
            tp1 = (ph + pl) / 2; tp2 = pl
            if entry <= tp1: return None
            if to_pips(sl - entry, sym) < MIN_SL_PIPS: return None
            if to_pips(sl - entry, sym) > 40: return None
            return ("STRATEGY 1", "SELL 🔴", entry, sl, tp1, tp2, current_5m["broker"])
    return None

# --- STRATEGY 2: 1m Double Top/Bottom + Neckline ---
def check_s2(sym, df1, prev):
    if prev is None or df1 is None: return None
    ph, pl = prev["high"], prev["low"]
    mid = (ph + pl) / 2
    tolerance = 2 * PIP_SIZE[sym]
    
    now_b = datetime.now(BROKER_TZ)
    df1 = df1[df1["broker"] + pd.Timedelta(minutes=1) <= now_b].copy()
    if len(df1) < 15: return None

    recent_1m = df1.tail(20)
    structure = recent_1m.iloc[:-1] 
    neckline_sell = float(structure["l"].min())
    neckline_buy = float(structure["h"].max())

    current_1m = df1.iloc[-1]
    c_high, c_low, c_open, c_close = float(current_1m["h"]), float(current_1m["l"]), float(current_1m["o"]), float(current_1m["c"])

    if current_1m["broker"].minute > 55: return None

    recent_high = recent_1m["h"].max()
    if recent_high >= (ph - tolerance):
        if c_close < neckline_sell and c_open > neckline_sell and c_close < c_open:
            entry = c_close; sl = recent_high + (2 * PIP_SIZE[sym])
            tp1 = mid; tp2 = pl
            if entry <= tp1: return None
            if to_pips(sl - entry, sym) < MIN_SL_PIPS: return None
            if to_pips(sl - entry, sym) > 40: return None
            return ("STRATEGY 2", "SELL 🔴", entry, sl, tp1, tp2, current_1m["broker"])

    recent_low = recent_1m["l"].min()
    if recent_low <= (pl + tolerance):
        if c_close > neckline_buy and c_open < neckline_buy and c_close > c_open:
            entry = c_close; sl = recent_low - (2 * PIP_SIZE[sym])
            tp1 = mid; tp2 = ph
            if entry >= tp1: return None
            if to_pips(entry - sl, sym) < MIN_SL_PIPS: return None
            if to_pips(entry - sl, sym) > 40: return None
            return ("STRATEGY 2", "BUY 🟢", entry, sl, tp1, tp2, current_1m["broker"])
    return None

# --- MAIN LOOP ---
def bot_loop():
    send("✅ KeepSweepBot LIVE - TwelveData Active | SAST Timezone Fixed")
    print("Bot loop started", flush=True)
    
    while True:
        try:
            for sym, ticker in PAIRS.items():
                try:
                    # Fetch 5m for S1 and H1 context
                    df5 = get_data(ticker, "5m")
                    if df5 is None: 
                        time.sleep(2) 
                        continue
                    
                    prev = get_just_closed_h1(df5)
                    if prev is None: continue
                    
                    key_base = f"{sym}_{prev['time']}"
                    
                    # Check S1
                    s1 = check_s1(sym, df5, prev)
                    if s1:
                        key = key_base + "_S1_" + s1[1]
                        if key not in sent:
                            sent[key] = True
                            _, direction, entry, sl, tp1, tp2, c_time = s1
                            send(format_signal(sym, "S1 (5m Sweep)", direction, entry, sl, tp1, tp2, prev["high"], prev["low"], c_time))
                    
                    # Fetch 1m for S2
                    time.sleep(2)
                    df1 = get_data(ticker, "1m")
                    if df1 is None: continue
                    
                    # Check S2
                    s2 = check_s2(sym, df1, prev)
                    if s2:
                        key = key_base + "_S2_" + s2[1]
                        if key not in sent:
                            sent[key] = True
                            _, direction, entry, sl, tp1, tp2, c_time = s2
                            send(format_signal(sym, "S2 (1m Double)", direction, entry, sl, tp1, tp2, prev["high"], prev["low"], c_time))

                except Exception as e:
                    print(f"Pair err {sym}: {e}", flush=True)
                    traceback.print_exc()
                    
        except Exception as e:
            print(f"Loop err: {e}", flush=True)
            traceback.print_exc()
            
        time.sleep(120) 

threading.Thread(target=bot_loop, daemon=True).start()

if __name__ == "__main__":
    while True:
        time.sleep(3600)
