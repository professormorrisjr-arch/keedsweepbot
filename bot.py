import os, time, threading, requests, traceback
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from flask import Flask
from biquote import Biquote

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
FREE_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "") 
VIP_CHAT_ID = os.environ.get("VIP_CHAT_ID", "")       

print(f"FREE set: {bool(FREE_CHAT_ID)} VIP set: {bool(VIP_CHAT_ID)}", flush=True)

BROKER_TZ = ZoneInfo("Africa/Johannesburg")

# --- THE 15 MASTER PAIRS ---
PAIRS = {
    "EURUSD": "EURUSD",
    "GBPUSD": "GBPUSD",
    "USDJPY": "USDJPY",
    "AUDUSD": "AUDUSD",
    "NZDUSD": "NZDUSD",
    "USDCAD": "USDCAD",
    "USDCHF": "USDCHF",
    "GBPJPY": "GBPJPY",
    "EURJPY": "EURJPY",
    "EURGBP": "EURGBP",
    "XAUUSD": "XAUUSD",
    "NAS100": "NAS100",
    "US30": "US30",
    "BTCUSD": "BTCUSD"
}

PIP_SIZE = {
    "EURUSD": 0.0001, "GBPUSD": 0.0001, "AUDUSD": 0.0001, "NZDUSD": 0.0001, 
    "USDCAD": 0.0001, "USDCHF": 0.0001, "EURGBP": 0.0001,
    "USDJPY": 0.01, "GBPJPY": 0.01, "EURJPY": 0.01,
    "XAUUSD": 0.1,
    "NAS100": 1.0, "US30": 1.0, "BTCUSD": 1.0
}

MIN_RANGE_PIPS = {
    "EURUSD": 8, "GBPUSD": 10, "AUDUSD": 8, "NZDUSD": 8,
    "USDCAD": 8, "USDCHF": 8, "EURGBP": 8,
    "USDJPY": 8, "GBPJPY": 15, "EURJPY": 10,
    "XAUUSD": 80,
    "NAS100": 30, "US30": 40, "BTCUSD": 200
}

MIN_SL_PIPS = 3.0
sent = {}
active_trades = [] 

# --- DAILY STATS TRACKER ---
daily_stats = {"wins": 0, "losses": 0, "pips": 0.0}
last_report_day = None
last_update_id = 0 

bq = Biquote()

def to_pips(diff, sym):
    return abs(diff) / PIP_SIZE[sym]

def send(msg, is_vip=True):
    target_id = VIP_CHAT_ID if is_vip else FREE_CHAT_ID
    if not TOKEN or not target_id:
        print(f"Missing creds for {'VIP' if is_vip else 'Free'}", flush=True); return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": target_id, "text": msg, "parse_mode": "HTML"}, timeout=15)
    except Exception as e:
        print(f"Send fail to {'VIP' if is_vip else 'Free'}: {e}", flush=True)

def fmt_price(sym, v):
    if sym in ["GBPJPY", "USDJPY", "EURJPY"]: return f"{v:.3f}"
    if sym == "XAUUSD": return f"{v:.2f}"
    if sym in ["NAS100", "US30", "BTCUSD"]: return f"{v:.1f}"
    return f"{v:.5f}"

def format_vip_signal(sym, direction, entry, sl, tp1, tp2, candle_time):
    sl_p = to_pips(entry - sl, sym)
    tp1_p = to_pips(tp1 - entry, sym)
    tp2_p = to_pips(tp2 - entry, sym)
    time_str = candle_time.strftime('%H:%M') if hasattr(candle_time, 'strftime') else str(candle_time)
    dir_emoji = "🟢" if "BUY" in direction else "🔴"
    unit = "points" if sym in ["NAS100", "US30", "BTCUSD"] else "pips"
    
    return (
        f"🚨 <b>{sym} | {direction} {dir_emoji}</b>\n"
        f"💎 <b>VIP Premium Setup</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"➡️ <b>Entry:</b> <code>{fmt_price(sym, entry)}</code>\n"
        f"🛑 <b>SL:</b> <code>{fmt_price(sym, sl)}</code> ({sl_p:.1f} {unit})\n"
        f"🎯 <b>TP1:</b> <code>{fmt_price(sym, tp1)}</code> ({tp1_p:.1f} {unit})\n"
        f"🎯 <b>TP2:</b> <code>{fmt_price(sym, tp2)}</code> ({tp2_p:.1f} {unit})\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🕒 <b>Time:</b> {time_str} SAST\n\n"
        f"⚠️ <i>Manage your risk. Not financial advice.</i>"
    )

def format_free_teaser(sym, direction):
    dir_emoji = "🟢" if "BUY" in direction else "🔴"
    return (
        f"👀 <b>VIP Alert Triggered</b> {dir_emoji}\n"
        f"A <b>{sym}</b> {direction.split()[0]} signal just fired!\n\n"
        f"🔒 <i>Entry, Stop Loss, and Take Profits are hidden from the free channel.</i>\n"
        f"👉 <b>Upgrade to VIP to get instant entries:</b> https://t.me/+1Suu_ZH2IvdmMTFk"
    )

# --- DUAL EMA CALCULATION (50 & 200) ---
def calculate_emas(df):
    if df is None or len(df) < 200:
        return None, None
    df['ema_50'] = df['c'].ewm(span=50, adjust=False).mean()
    df['ema_200'] = df['c'].ewm(span=200, adjust=False).mean()
    return float(df.iloc[-1]['ema_50']), float(df.iloc[-1]['ema_200'])

def get_batch_data(interval):
    interval_map = {"5m": "5m", "1m": "1m", "1h": "1h"}
    bq_interval = interval_map.get(interval, interval)
    
    result_dict = {}
    for sym, ticker in PAIRS.items():
        try:
            bars = bq.ohlc(ticker, interval=bq_interval, limit=250) 
            if not bars: continue
                
            df = pd.DataFrame(bars)
            if 'time' in df.columns:
                df = df.rename(columns={'time': 'time', 'open': 'o', 'high': 'h', 'low': 'l', 'close': 'c'})
            else:
                df = df.rename(columns={'openTime': 'time', 'open': 'o', 'high': 'h', 'low': 'l', 'close': 'c'})
            
            df['time'] = pd.to_datetime(df['time'])
            df = df.sort_values('time').reset_index(drop=True)
            
            if df['time'].dt.tz is not None:
                df['broker'] = df['time'].dt.tz_convert(BROKER_TZ)
            else:
                df['broker'] = df['time'].dt.tz_localize('UTC').dt.tz_convert(BROKER_TZ)
            
            for col in ["o", "h", "l", "c"]:
                df[col] = df[col].astype(float)
                
            ema_50, ema_200 = (None, None)
            if interval == "1h":
                ema_50, ema_200 = calculate_emas(df)
                
            result_dict[sym] = {"df": df[["broker", "o", "h", "l", "c"]], "ema_50": ema_50, "ema_200": ema_200}
            
        except Exception as e:
            print(f"Biquote error {sym}: {e}", flush=True)
            
    return result_dict

def get_just_closed_h1(df5):
    if df5 is None or df5.empty: return None
    df = df5.set_index('broker').resample('1h').agg({'o':'first','h':'max','l':'min','c':'last'}).dropna()
    if len(df) < 2: return None
    row = df.iloc[-2]
    return {"high": float(row["h"]), "low": float(row["l"]), "close": float(row["c"]), "time": df.index[-2]}

# --- NEW DUAL EMA CHECK ---
def check_trend(sym, c_close, ema_50, ema_200):
    if not ema_50 or not ema_200: return None
    # Bullish Trend: Price > 50 > 200
    if c_close > ema_50 and ema_50 > ema_200:
        return "BULLISH"
    # Bearish Trend: Price < 50 < 200
    if c_close < ema_50 and ema_50 < ema_200:
        return "BEARISH"
    return "CHOP" # Tangled or mixed

# --- S1: FIRST TOUCH ONLY ---
def check_s1(sym, df5, prev, ema_50, ema_200):
    if prev is None: return None
    ph, pl = prev["high"], prev["low"]
    if to_pips(ph - pl, sym) < MIN_RANGE_PIPS[sym]: return None

    now_b = datetime.now(BROKER_TZ)
    hour_start = now_b.replace(minute=0, second=0, microsecond=0)
    df = df5[(df5["broker"] >= hour_start) & (df5["broker"] + pd.Timedelta(minutes=5) <= now_b)].copy()
    if df.empty: return None
    if len(df) < 2: return None
    
    current_5m = df.iloc[-1]
    past_5m = df.iloc[:-1]
    
    c_high, c_low, c_open, c_close = float(current_5m["h"]), float(current_5m["l"]), float(current_5m["o"]), float(current_5m["c"])
    
    if current_5m["broker"].minute > 45: return None

    already_touched_low = (past_5m["l"] <= pl).any()
    already_touched_high = (past_5m["h"] >= ph).any()

    trend = check_trend(sym, c_close, ema_50, ema_200)
    if trend == "CHOP": return None # Block choppy markets

    if c_low < pl and c_close > pl and c_close > c_open:
        if already_touched_low: return None 
        if trend != "BULLISH": return None # Must be strong bullish
        
        entry = c_close; sl = c_low - (2 * PIP_SIZE[sym]); tp1 = (ph + pl) / 2; tp2 = ph
        if entry >= tp1 or to_pips(entry - sl, sym) < MIN_SL_PIPS or to_pips(entry - sl, sym) > 40: return None
        return ("BUY 🟢", entry, sl, tp1, tp2, current_5m["broker"])

    if c_high > ph and c_close < ph and c_close < c_open:
        if already_touched_high: return None 
        if trend != "BEARISH": return None # Must be strong bearish
        
        entry = c_close; sl = c_high + (2 * PIP_SIZE[sym]); tp1 = (ph + pl) / 2; tp2 = pl
        if entry <= tp1 or to_pips(sl - entry, sym) < MIN_SL_PIPS or to_pips(sl - entry, sym) > 40: return None
        return ("SELL 🔴", entry, sl, tp1, tp2, current_5m["broker"])
        
    return None

# --- S2: FIRST TOUCH + FVG + DUAL EMA ---
def check_s2(sym, df1, prev, ema_50, ema_200):
    if prev is None or df1 is None: return None
    ph, pl = prev["high"], prev["low"]
    mid = (ph + pl) / 2
    tolerance = 2 * PIP_SIZE[sym]
    
    now_b = datetime.now(BROKER_TZ)
    hour_start = now_b.replace(minute=0, second=0, microsecond=0)
    
    df_hour = df1[(df1["broker"] >= hour_start) & (df1["broker"] + pd.Timedelta(minutes=1) <= now_b)].copy()
    if len(df_hour) < 5: return None 

    current_1m = df_hour.iloc[-1]
    past_1m = df_hour.iloc[:-1] 
    
    c_high, c_low, c_open, c_close = float(current_1m["h"]), float(current_1m["l"]), float(current_1m["o"]), float(current_1m["c"])
    
    if current_1m["broker"].minute > 55: return None

    already_touched_low = (past_1m["l"] <= (pl + tolerance)).any()
    already_touched_high = (past_1m["h"] >= (ph - tolerance)).any()

    recent_1m = df_hour.tail(20)
    structure = recent_1m.iloc[:-1] 
    neckline_sell = float(structure["l"].min())
    neckline_buy = float(structure["h"].max())

    # FVG Check (3 candles)
    c1 = df_hour.iloc[-3]
    c2 = df_hour.iloc[-2]
    c3 = df_hour.iloc[-1]
    fvg_sell = float(c1["l"]) > float(c3["h"])
    fvg_buy = float(c1["h"]) < float(c3["l"])

    trend = check_trend(sym, c_close, ema_50, ema_200)
    if trend == "CHOP": return None

    # SELL SIGNAL
    recent_high = recent_1m["h"].max()
    if recent_high >= (ph - tolerance) and c_close < neckline_sell and c_open > neckline_sell and c_close < c_open:
        if already_touched_high: return None
        if not fvg_sell: return None
        if trend != "BEARISH": return None
        
        entry = c_close; sl = recent_high + (2 * PIP_SIZE[sym]); tp1 = mid; tp2 = pl
        if entry <= tp1 or to_pips(sl - entry, sym) < MIN_SL_PIPS or to_pips(sl - entry, sym) > 40: return None
        return ("SELL 🔴", entry, sl, tp1, tp2, current_1m["broker"])

    # BUY SIGNAL
    recent_low = recent_1m["l"].min()
    if recent_low <= (pl + tolerance) and c_close > neckline_buy and c_open < neckline_buy and c_close > c_open:
        if already_touched_low: return None 
        if not fvg_buy: return None
        if trend != "BULLISH": return None
        
        entry = c_close; sl = recent_low - (2 * PIP_SIZE[sym]); tp1 = mid; tp2 = ph
        if entry >= tp1 or to_pips(entry - sl, sym) < MIN_SL_PIPS or to_pips(entry - sl, sym) > 40: return None
        return ("BUY 🟢", entry, sl, tp1, tp2, current_1m["broker"])
    return None

def check_active_trades(batch_1m):
    global active_trades, daily_stats
    trades_to_keep = []
    
    for trade in active_trades:
        sym, direction, tp1, tp2, sl = trade["sym"], trade["direction"], trade["tp1"], trade["tp2"], trade["sl"]
        
        if sym not in batch_1m: trades_to_keep.append(trade); continue
        df = batch_1m[sym]["df"]
        if df is None or df.empty: trades_to_keep.append(trade); continue
            
        current_price = float(df.iloc[-1]["c"])
        
        if not trade["tp1_hit"]:
            if (direction == "BUY" and current_price >= tp1) or (direction == "SELL" and current_price <= tp1):
                send(f"✅ <b>VIP TP1 HIT</b> on <b>{sym}</b>!\nPrice: <code>{fmt_price(sym, current_price)}</code>\n\n<i>Secure partial profits and move SL to Break-Even!</i>", is_vip=True)
                trade["tp1_hit"] = True
        
        if (direction == "BUY" and current_price >= tp2) or (direction == "SELL" and current_price <= tp2):
            msg = f"🏆 <b>TP2 HIT</b> on <b>{sym}</b>! Full Trade Closed.\nPrice: <code>{fmt_price(sym, current_price)}</code>"
            send(msg, is_vip=True)
            send(msg + "\n\n👉 <i>Want these entries in real-time? Join VIP!</i>", is_vip=False) 
            
            daily_stats["wins"] += 1
            tp_pips = to_pips(abs(tp2 - trade["entry"]), sym)
            daily_stats["pips"] += tp_pips
            continue 
            
        if (direction == "BUY" and current_price <= sl) or (direction == "SELL" and current_price >= sl):
            send(f"🛑 <b>VIP SL HIT</b> on <b>{sym}</b>. Trade Closed.\nPrice: <code>{fmt_price(sym, current_price)}</code>", is_vip=True)
            
            daily_stats["losses"] += 1
            sl_pips = to_pips(abs(trade["entry"] - sl), sym)
            daily_stats["pips"] -= sl_pips
            continue 
            
        trades_to_keep.append(trade)
        
    active_trades = trades_to_keep

def send_daily_report():
    global daily_stats, last_report_day
    today = datetime.now(BROKER_TZ).date()
    now_b = datetime.now(BROKER_TZ)
    
    if now_b.hour == 23 and now_b.minute >= 55 and last_report_day != today:
        total_trades = daily_stats["wins"] + daily_stats["losses"]
        if total_trades > 0:
            win_rate = (daily_stats["wins"] / total_trades) * 100
            pips = daily_stats["pips"]
            
            report = (
                f"📊 <b>SWEEP MASTER DAILY REPORT</b>\n"
                f"🗓️ Date: {today.strftime('%d %b %Y')}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"✅ Wins: {daily_stats['wins']}\n"
                f"🛑 Losses: {daily_stats['losses']}\n"
                f"📈 Total Pips/Points: {pips:+.1f}\n"
                f"🎯 Win Rate: {win_rate:.0f}%\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🤖 <i>The algorithm never sleeps.</i>"
            )
            
            send(report, is_vip=True)
            send(report.replace("SWEEP MASTER DAILY REPORT", "FREE CHANNEL SUMMARY") + "\n\n🔒 <i>Want the exact entries? Join VIP.</i>", is_vip=False)
            
            daily_stats = {"wins": 0, "losses": 0, "pips": 0.0}
            last_report_day = today

def check_telegram_commands():
    global last_update_id
    if not TOKEN: return
    try:
        url = f"https://api.telegram.org/bot{TOKEN}/getUpdates?offset={last_update_id}"
        r = requests.get(url, timeout=10)
        data = r.json()
        
        if data.get("ok") and data.get("result"):
            for update in data["result"]:
                last_update_id = update["update_id"] + 1 
                
                msg = update.get("message") or update.get("channel_post")
                
                if msg and "text" in msg:
                    text = msg["text"].lower().strip()
                    
                    if text == "/report":
                        print("✅ /report command received! Sending report...", flush=True)
                        force_daily_report()
                        
    except Exception:
        pass 

def force_daily_report():
    today = datetime.now(BROKER_TZ).date()
    total_trades = daily_stats["wins"] + daily_stats["losses"]
    
    if total_trades > 0:
        win_rate = (daily_stats["wins"] / total_trades) * 100
        pips = daily_stats["pips"]
    else:
        win_rate = 0
        pips = 0.0

    report = (
        f"📊 <b>SWEEP MASTER LIVE REPORT</b>\n"
        f"🗓️ Date: {today.strftime('%d %b %Y')}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"✅ Wins: {daily_stats['wins']}\n"
        f"🛑 Losses: {daily_stats['losses']}\n"
        f"📈 Total Pips/Points: {pips:+.1f}\n"
        f"🎯 Win Rate: {win_rate:.0f}%\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🤖 <i>Report generated on demand.</i>"
    )
    send(report, is_vip=True)

def bot_loop():
    send("👋 <b>Welcome to Professor's Sweep VIP!</b>\n\n📊 <b>Pairs:</b> 14 Majors, Crosses, Gold, Indices & BTC\n⚡ <b>Dual EMA + FVG + First Touch</b>\n🕒 <b>Timezone:</b> SAST\n\n<i>Please manage your risk. Let's hunt!</i>", is_vip=True)
    send("👋 <b>Welcome to the Free Channel!</b>\n\nWant to see proof of our algorithm?\n🏆 Every time our VIPs hit TP2, we will post the results here.\n\n🔒 <b>Ready to get the exact Entry, SL, and TP?</b>\n👉 https://t.me/+1Suu_ZH2IvdmMTFk", is_vip=False)
    
    print("Bot loop started with 14 Pairs, Dual EMA, & FVG", flush=True)
    
    while True:
        try:
            check_telegram_commands() 
            
            now_b = datetime.now(BROKER_TZ)
            
            is_forex_time = 8 <= now_b.hour < 18
            is_nas_time = 16 <= now_b.hour < 22
            is_btc_time = True 
            
            if not is_forex_time and not is_nas_time and not is_btc_time:
                time.sleep(10)
                continue
            
            batch_5m = get_batch_data("5m")
            time.sleep(1) 
            batch_1m = get_batch_data("1m")
            time.sleep(1)
            batch_1h = get_batch_data("1h") 
            
            check_active_trades(batch_1m)
            send_daily_report()
            
            for sym in PAIRS.keys():
                try:
                    if sym in ["NAS100", "US30"] and not is_nas_time: continue 
                    elif sym == "BTCUSD" and not is_btc_time: continue
                    elif sym not in ["NAS100", "US30", "BTCUSD"] and not is_forex_time: continue 

                    data_5m = batch_5m.get(sym)
                    data_1m = batch_1m.get(sym)
                    data_1h = batch_1h.get(sym)
                    
                    if not data_5m or not data_1m or not data_1h: continue
                    
                    df5 = data_5m["df"]
                    df1 = data_1m["df"]
                    ema_50 = data_1h["ema_50"]
                    ema_200 = data_1h["ema_200"]
                    
                    prev = get_just_closed_h1(df5)
                    if prev is None: continue
                    
                    key_base = f"{sym}_{prev['time']}"
                    
                    s1 = check_s1(sym, df5, prev, ema_50, ema_200)
                    if s1:
                        key = key_base + "_S1_" + s1[0]
                        if key not in sent:
                            sent[key] = True
                            direction, entry, sl, tp1, tp2, c_time = s1
                            send(format_vip_signal(sym, direction, entry, sl, tp1, tp2, c_time), is_vip=True)
                            send(format_free_teaser(sym, direction), is_vip=False)
                            active_trades.append({"sym": sym, "direction": direction.split()[0], "entry": entry, "tp1": tp1, "tp2": tp2, "sl": sl, "tp1_hit": False})
                    
                    s2 = check_s2(sym, df1, prev, ema_50, ema_200)
                    if s2:
                        key = key_base + "_S2_" + s2[0]
                        if key not in sent:
                            sent[key] = True
                            direction, entry, sl, tp1, tp2, c_time = s2
                            send(format_vip_signal(sym, direction, entry, sl, tp1, tp2, c_time), is_vip=True)
                            send(format_free_teaser(sym, direction), is_vip=False)
                            active_trades.append({"sym": sym, "direction": direction.split()[0], "entry": entry, "tp1": tp1, "tp2": tp2, "sl": sl, "tp1_hit": False})

                except Exception as e:
                    print(f"Pair err {sym}: {e}", flush=True)
                    
        except Exception as e:
            print(f"Loop err: {e}", flush=True)
            traceback.print_exc()
            
        time.sleep(75) 

threading.Thread(target=bot_loop, daemon=True).start()

if __name__ == "__main__":
    while True:
        time.sleep(3600)
