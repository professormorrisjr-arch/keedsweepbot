import os, time, threading, requests, traceback
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from flask import Flask
from biquote import Biquote

app = Flask(__name__)
last_heartbeat = time.time()

@app.route('/')
def home(): return "KeepSweepBot LIVE"

@app.route('/health')
def health():
    if time.time() - last_heartbeat > 180:
        return "STALE", 500
    return "OK", 200

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

threading.Thread(target=run_flask, daemon=True).start()

# --- CONFIG ---
TOKEN = os.environ.get("TELEGRAM_TOKEN", "") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
FREE_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
VIP_CHAT_ID = os.environ.get("VIP_CHAT_ID", "")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "7279745404")
print(f"FREE set: {bool(FREE_CHAT_ID)} VIP set: {bool(VIP_CHAT_ID)} ADMIN set: {bool(ADMIN_CHAT_ID)}", flush=True)

BROKER_TZ = ZoneInfo("Africa/Johannesburg")

PAIRS = {
    "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY",
    "AUDUSD": "AUDUSD", "GBPJPY": "GBPJPY", "XAUUSD": "XAUUSD",
    "NAS100": "NAS100", "US30": "US30", "BTCUSD": "BTCUSD"
}

PIP_SIZE = {
    "EURUSD": 0.0001, "GBPUSD": 0.0001, "AUDUSD": 0.0001,
    "USDJPY": 0.01, "GBPJPY": 0.01, "XAUUSD": 0.1,
    "NAS100": 1.0, "US30": 1.0, "BTCUSD": 1.0
}

MIN_RANGE_PIPS = {
    "EURUSD": 8, "GBPUSD": 10, "AUDUSD": 8,
    "USDJPY": 8, "GBPJPY": 15, "XAUUSD": 80,
    "NAS100": 30, "US30": 40, "BTCUSD": 200
}

MIN_DAILY_RANGE = {
    "EURUSD": 30, "GBPUSD": 40, "AUDUSD": 30,
    "USDJPY": 30, "GBPJPY": 60, "XAUUSD": 300,
    "NAS100": 150, "US30": 200, "BTCUSD": 800
}

MIN_SL_SCALP = {
    "EURUSD": 3, "GBPUSD": 3, "AUDUSD": 3,
    "USDJPY": 3, "GBPJPY": 5, "XAUUSD": 50,
    "NAS100": 20, "US30": 30, "BTCUSD": 50
}
MAX_SL_SCALP = {
    "EURUSD": 25, "GBPUSD": 30, "AUDUSD": 25,
    "USDJPY": 25, "GBPJPY": 40, "XAUUSD": 300,
    "NAS100": 120, "US30": 150, "BTCUSD": 600
}

MIN_SL_MACRO = {
    "EURUSD": 10, "GBPUSD": 12, "AUDUSD": 10,
    "USDJPY": 10, "GBPJPY": 20, "XAUUSD": 160,
    "NAS100": 60, "US30": 80, "BTCUSD": 150
}
MAX_SL_MACRO = {
    "EURUSD": 60, "GBPUSD": 70, "AUDUSD": 60,
    "USDJPY": 60, "GBPJPY": 90, "XAUUSD": 600,
    "NAS100": 250, "US30": 300, "BTCUSD": 1500
}

MIN_SL_DAILY = {
    "EURUSD": 8, "GBPUSD": 10, "AUDUSD": 8,
    "USDJPY": 8, "GBPJPY": 15, "XAUUSD": 100,
    "NAS100": 40, "US30": 50, "BTCUSD": 100
}
MAX_SL_DAILY = {
    "EURUSD": 50, "GBPUSD": 60, "AUDUSD": 50,
    "USDJPY": 50, "GBPJPY": 80, "XAUUSD": 500,
    "NAS100": 220, "US30": 250, "BTCUSD": 1000
}

MIN_SL_QM = {
    "EURUSD": 8, "GBPUSD": 10, "AUDUSD": 8,
    "USDJPY": 8, "GBPJPY": 15, "XAUUSD": 100,
    "NAS100": 40, "US30": 50, "BTCUSD": 100
}
MAX_SL_QM = {
    "EURUSD": 60, "GBPUSD": 70, "AUDUSD": 60,
    "USDJPY": 60, "GBPJPY": 90, "XAUUSD": 600,
    "NAS100": 250, "US30": 300, "BTCUSD": 1500
}

sent = {}
active_trades = []
daily_stats = {"wins": 0, "losses": 0, "pips": 0.0}
pair_losses = {}
last_report_day = None
last_sent_clear_day = None
last_update_id = 0

bq = Biquote()

def to_pips(diff, sym):
    return abs(diff) / PIP_SIZE[sym]

def send(msg, is_vip=True):
    target_id = VIP_CHAT_ID if is_vip else FREE_CHAT_ID
    if not TOKEN or not target_id:
        return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": target_id, "text": msg, "parse_mode": "HTML"}, timeout=15)
    except Exception as e:
        print(f"Send fail: {e}", flush=True)

def send_to_admin(msg):
    if not TOKEN or not ADMIN_CHAT_ID:
        return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": ADMIN_CHAT_ID, "text": msg, "parse_mode": "HTML"}, timeout=15)
    except Exception as e:
        print(f"Admin send fail: {e}", flush=True)

def fmt_price(sym, v):
    if sym in ["GBPJPY", "USDJPY", "EURJPY"]: return f"{v:.3f}"
    if sym == "XAUUSD": return f"{v:.2f}"
    if sym in ["NAS100", "US30", "BTCUSD"]: return f"{v:.1f}"
    return f"{v:.5f}"

def format_vip_signal(sym, strategy_name, direction, entry, sl, tp1, tp2, candle_time):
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

def format_free_teaser(sym, strategy_name, direction):
    dir_emoji = "🟢" if "BUY" in direction else "🔴"
    return (
        f"👀 <b>VIP Alert Triggered</b> {dir_emoji}\n"
        f"A <b>{sym}</b> {direction.split()[0]} signal just fired!\n\n"
        f"🔒 <i>Entry, Stop Loss, and Take Profits are hidden from the free channel.</i>\n"
        f"👉 <b>Upgrade to VIP to get instant entries:</b> https://t.me/+1Suu_ZH2IvdmMTFk"
    )

def format_admin_copy(sym, strategy_name, direction, entry, sl, tp1, tp2, candle_time):
    time_str = candle_time.strftime('%H:%M') if hasattr(candle_time, 'strftime') else str(candle_time)
    return (
        f"🔐 <b>ADMIN COPY</b>\n"
        f"Pair: {sym}\n"
        f"Strategy: {strategy_name}\n"
        f"Direction: {direction}\n"
        f"Entry: {fmt_price(sym, entry)}\n"
        f"SL: {fmt_price(sym, sl)}\n"
        f"TP1: {fmt_price(sym, tp1)}\n"
        f"TP2: {fmt_price(sym, tp2)}\n"
        f"Time: {time_str} SAST"
    )

def calculate_ema(df, period):
    if df is None or len(df) < period: return None
    df['ema'] = df['c'].ewm(span=period, adjust=False).mean()
    return float(df.iloc[-1]['ema'])

def get_batch_data(interval):
    valid = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
    alias = {"15min": "15m", "1day": "1d"}
    bq_interval = alias.get(interval, interval)
    if bq_interval not in valid:
        print(f"Unsupported Biquote interval: {interval}", flush=True)
        return {}
    result_dict = {}
    for sym, ticker in PAIRS.items():
        try:
            bars = bq.ohlc(ticker, interval=bq_interval, limit=250)
            if not bars: continue
            df = pd.DataFrame(bars)
            if 'time' in df.columns:
                df = df.rename(columns={'time':'time','open':'o','high':'h','low':'l','close':'c'})
            else:
                df = df.rename(columns={'openTime':'time','open':'o','high':'h','low':'l','close':'c'})
            df['time'] = pd.to_datetime(df['time'])
            df = df.sort_values('time').reset_index(drop=True)
            if df['time'].dt.tz is not None:
                df['broker'] = df['time'].dt.tz_convert(BROKER_TZ)
            else:
                df['broker'] = df['time'].dt.tz_localize('UTC').dt.tz_convert(BROKER_TZ)
            for col in ["o","h","l","c"]:
                df[col] = df[col].astype(float)
            ema_200 = calculate_ema(df, 200) if bq_interval == "1h" else None
            ema_50 = calculate_ema(df, 50) if bq_interval == "1h" else None
            result_dict[sym] = {"df": df[["broker","o","h","l","c"]], "ema_200": ema_200, "ema_50": ema_50}
        except Exception as e:
            print(f"Biquote error {sym}: {e}", flush=True)
    return result_dict

def get_just_closed_h1(df5):
    if df5 is None or df5.empty: return None
    df = df5.set_index('broker').resample('1h').agg({'o':'first','h':'max','l':'min','c':'last'}).dropna()
    if len(df) < 2: return None
    row = df.iloc[-2]
    return {"high": float(row["h"]), "low": float(row["l"]), "close": float(row["c"]), "time": df.index[-2]}

# --- S1 ---
def check_s1(sym, df5, prev, ema_200):
    if prev is None or ema_200 is None: return None
    ph, pl = prev["high"], prev["low"]
    if to_pips(ph - pl, sym) < MIN_RANGE_PIPS[sym]: return None
    now_b = datetime.now(BROKER_TZ)
    hour_start = now_b.replace(minute=0, second=0, microsecond=0)
    df = df5[(df5["broker"] >= hour_start) & (df5["broker"] + pd.Timedelta(minutes=5) <= now_b)].copy()
    if df.empty or len(df) < 2: return None
    current = df.iloc[-1]; past = df.iloc[:-1]
    c_high, c_low, c_open, c_close = float(current["h"]), float(current["l"]), float(current["o"]), float(current["c"])
    if current["broker"].minute > 45: return None
    closed_out_low = (past["c"] < pl).any()
    closed_out_high = (past["c"] > ph).any()
    if c_low < pl and c_close > pl:
        if closed_out_low and c_close < pl + (MIN_RANGE_PIPS[sym] * PIP_SIZE[sym]): return None
        if c_close < ema_200: return None
        entry = c_close; sl = c_low - 2*PIP_SIZE[sym]; tp1 = (ph+pl)/2; tp2 = ph
        rp = to_pips(entry-sl,sym)
        if entry >= tp1 or rp < MIN_SL_SCALP[sym] or rp > MAX_SL_SCALP[sym]: return None
        return ("5M Sweep (S1)", "BUY 🟢", entry, sl, tp1, tp2, current["broker"])
    if c_high > ph and c_close < ph:
        if closed_out_high and c_close > ph - (MIN_RANGE_PIPS[sym] * PIP_SIZE[sym]): return None
        if c_close > ema_200: return None
        entry = c_close; sl = c_high + 2*PIP_SIZE[sym]; tp1 = (ph+pl)/2; tp2 = pl
        rp = to_pips(sl-entry,sym)
        if entry <= tp1 or rp < MIN_SL_SCALP[sym] or rp > MAX_SL_SCALP[sym]: return None
        return ("5M Sweep (S1)", "SELL 🔴", entry, sl, tp1, tp2, current["broker"])
    return None

# --- S2 DAILY CRT ---
def check_daily_crt(sym, df_d, df_15, ema_200):
    if df_d is None or len(df_d) < 3 or df_15 is None or ema_200 is None: return None
    yday = df_d.iloc[-2]
    ydh = float(yday["h"]); ydl = float(yday["l"])
    if to_pips(ydh - ydl, sym) < MIN_DAILY_RANGE[sym]: return None
    mid = (ydh + ydl) / 2
    current = df_15.iloc[-1]
    c_high, c_low, c_open, c_close = float(current["h"]), float(current["l"]), float(current["o"]), float(current["c"])
    chop_band = (ydh - ydl) * 0.10
    if abs(c_close - mid) <= chop_band: return None
    if c_close > mid:
        if c_high > ydh and c_close < ydh and c_close < c_open:
            entry = c_close; sl = c_high + 2*PIP_SIZE[sym]; risk = sl - entry
            rp = to_pips(risk, sym)
            if rp < MIN_SL_DAILY[sym] or rp > MAX_SL_DAILY[sym]: return None
            if c_close > ema_200: return None
            tp1 = mid; tp2 = ydl
            if entry <= tp1 or entry <= tp2: return None
            return ("Daily CRT (S2)", "SELL 🔴", entry, sl, tp1, tp2, current["broker"], ydh)
    if c_close < mid:
        if c_low < ydl and c_close > ydl and c_close > c_open:
            entry = c_close; sl = c_low - 2*PIP_SIZE[sym]; risk = entry - sl
            rp = to_pips(risk, sym)
            if rp < MIN_SL_DAILY[sym] or rp > MAX_SL_DAILY[sym]: return None
            if c_close < ema_200: return None
            tp1 = mid; tp2 = ydh
            if entry >= tp1 or entry >= tp2: return None
            return ("Daily CRT (S2)", "BUY 🟢", entry, sl, tp1, tp2, current["broker"], ydl)
    return None

# --- S3 BREAKOUT ---
def check_s3_breakout(sym, df1h, df5, ema_50):
    if df1h is None or len(df1h) < 60 or df5 is None or ema_50 is None: return None
    zone = df1h.tail(60).copy()
    structure = zone.iloc[:-10]
    if len(structure) < 20: return None
    major_high = float(structure["h"].max())
    major_low = float(structure["l"].min())
    if to_pips(major_high - major_low, sym) < MIN_RANGE_PIPS[sym] * 3: return None
    recent_h1 = zone.tail(20)
    broke_high = (recent_h1["h"] > major_high).any()
    broke_low = (recent_h1["l"] < major_low).any()
    current = df5.iloc[-1]
    c_high, c_low, c_open, c_close = float(current["h"]), float(current["l"]), float(current["o"]), float(current["c"])
    tol = 5 * PIP_SIZE[sym]
    macro_floor = MIN_SL_MACRO[sym] * PIP_SIZE[sym]
    max_macro = MAX_SL_MACRO[sym] * PIP_SIZE[sym]
    if broke_high and c_close > ema_50:
        if abs(c_low - major_high) <= tol and c_close > major_high and c_close > c_open:
            entry = c_close; sl = c_low - 2*PIP_SIZE[sym]
            if (entry - sl) < macro_floor: sl = entry - macro_floor
            risk = entry - sl
            if risk > max_macro: return None
            return ("1H Breakout/Retest (S3)", "BUY 🟢", entry, sl, entry+1.5*risk, entry+3*risk, current["broker"], major_high)
    if broke_low and c_close < ema_50:
        if abs(c_high - major_low) <= tol and c_close < major_low and c_close < c_open:
            entry = c_close; sl = c_high + 2*PIP_SIZE[sym]
            if (sl - entry) < macro_floor: sl = entry + macro_floor
            risk = sl - entry
            if risk > max_macro: return None
            return ("1H Breakout/Retest (S3)", "SELL 🔴", entry, sl, entry-1.5*risk, entry-3*risk, current["broker"], major_low)
    return None

# --- S4 STRICT QM ---
def check_s4_strict_qm(sym, df1h, df5, ema_50):
    if df1h is None or len(df1h) < 80 or df5 is None or ema_50 is None: return None
    zone = df1h.tail(80).copy()
    swings = zone.iloc[:-5]
    if len(swings) < 30: return None
    left_zone = swings.iloc[:-10]
    if len(left_zone) < 15: return None
    left_low = float(left_zone["l"].min())
    left_high = float(left_zone["h"].max())
    head_zone = swings.iloc[-10:]
    head_high = float(head_zone["h"].max())
    head_low = float(head_zone["l"].min())
    recent = zone.tail(15)
    broke_low = (recent["l"] < left_low).any()
    broke_high = (recent["h"] > left_high).any()
    current = df5.iloc[-1]
    c_high, c_low, c_open, c_close = float(current["h"]), float(current["l"]), float(current["o"]), float(current["c"])
    tol = 5 * PIP_SIZE[sym]
    if head_high > left_high and broke_low and c_close < ema_50:
        if abs(c_high - left_low) <= tol and c_close < left_low and c_close < c_open:
            entry = c_close; sl = c_high + 2*PIP_SIZE[sym]; risk = sl - entry
            rp = to_pips(risk, sym)
            if MIN_SL_QM[sym] <= rp <= MAX_SL_QM[sym]:
                return ("Strict 1H QM (S4)", "SELL 🔴", entry, sl, entry-1.5*risk, entry-3*risk, current["broker"], left_low)
    if head_low < left_low and broke_high and c_close > ema_50:
        if abs(c_low - left_high) <= tol and c_close > left_high and c_close > c_open:
            entry = c_close; sl = c_low - 2*PIP_SIZE[sym]; risk = entry - sl
            rp = to_pips(risk, sym)
            if MIN_SL_QM[sym] <= rp <= MAX_SL_QM[sym]:
                return ("Strict 1H QM (S4)", "BUY 🟢", entry, sl, entry+1.5*risk, entry+3*risk, current["broker"], left_high)
    return None

def check_active_trades(batch_1m):
    global active_trades, daily_stats, pair_losses
    keep = []
    for trade in active_trades:
        sym = trade["sym"]; direction = trade["direction"]; tp1 = trade["tp1"]; tp2 = trade["tp2"]; sl = trade["sl"]
        if sym not in batch_1m: keep.append(trade); continue
        df = batch_1m[sym]["df"]
        if df is None or df.empty: keep.append(trade); continue
        price = float(df.iloc[-1]["c"])
        if not trade["tp1_hit"]:
            if (direction=="BUY" and price>=tp1) or (direction=="SELL" and price<=tp1):
                send(f"✅ <b>VIP TP1 HIT</b> on <b>{sym}</b>!\nPrice: <code>{fmt_price(sym,price)}</code>\n\n<i>Secure partial profits and move SL to Break-Even!</i>", True)
                trade["tp1_hit"] = True
        if (direction=="BUY" and price>=tp2) or (direction=="SELL" and price<=tp2):
            msg = f"🏆 <b>TP2 HIT</b> on <b>{sym}</b>! Full Trade Closed.\nPrice: <code>{fmt_price(sym,price)}</code>"
            send(msg, True); send(msg + "\n\n👉 <i>Join VIP for live entries!</i>", False)
            daily_stats["wins"] += 1; daily_stats["pips"] += to_pips(abs(tp2-trade["entry"]), sym)
            continue
        if (direction=="BUY" and price<=sl) or (direction=="SELL" and price>=sl):
            send(f"🛑 <b>VIP SL HIT</b> on <b>{sym}</b>. Trade Closed.\nPrice: <code>{fmt_price(sym,price)}</code>", True)
            daily_stats["losses"] += 1; daily_stats["pips"] -= to_pips(abs(trade["entry"]-sl), sym)
            pair_losses[sym] = pair_losses.get(sym, 0) + 1
            continue
        keep.append(trade)
    active_trades = keep

def send_daily_report():
    global daily_stats, last_report_day
    today = datetime.now(BROKER_TZ).date()
    now_b = datetime.now(BROKER_TZ)
    if now_b.hour == 23 and now_b.minute >= 55 and last_report_day != today:
        total = daily_stats["wins"] + daily_stats["losses"]
        if total > 0:
            wr = (daily_stats["wins"]/total)*100
            report = (
                f"📊 <b>SWEEP MASTER DAILY REPORT</b>\n"
                f"🗓️ Date: {today.strftime('%d %b %Y')}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"✅ Wins: {daily_stats['wins']}\n"
                f"🛑 Losses: {daily_stats['losses']}\n"
                f"📈 Total Pips/Points: {daily_stats['pips']:+.1f}\n"
                f"🎯 Win Rate: {wr:.0f}%\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🤖 <i>The algorithm never sleeps.</i>"
            )
            send(report, True)
            send(report.replace("SWEEP MASTER DAILY REPORT","FREE CHANNEL SUMMARY") + "\n\n🔒 <i>Join VIP for exact entries.</i>", False)
            daily_stats = {"wins":0,"losses":0,"pips":0.0}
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
                if msg and "text" in msg and msg["text"].lower().strip() == "/report":
                    force_daily_report()
    except Exception:
        pass

def force_daily_report():
    today = datetime.now(BROKER_TZ).date()
    total = daily_stats["wins"] + daily_stats["losses"]
    wr = (daily_stats["wins"]/total)*100 if total > 0 else 0
    pips = daily_stats["pips"] if total > 0 else 0.0
    report = (
        f"📊 <b>SWEEP MASTER LIVE REPORT</b>\n"
        f"🗓️ Date: {today.strftime('%d %b %Y')}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"✅ Wins: {daily_stats['wins']}\n"
        f"🛑 Losses: {daily_stats['losses']}\n"
        f"📈 Total Pips/Points: {pips:+.1f}\n"
        f"🎯 Win Rate: {wr:.0f}%\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🤖 <i>Report generated on demand.</i>"
    )
    send(report, True)

def bot_loop():
    global last_heartbeat, sent, last_sent_clear_day, pair_losses
    send("👋 <b>Welcome to Professor's Sweep VIP!</b>\n\n📊 <b>Pairs:</b> 9 Pairs\n⚡ <b>Premium Setups Only</b>\n🕒 <b>Timezone:</b> SAST\n\n<i>Manage your risk. Let's hunt!</i>", True)
    send("👋 <b>Welcome to the Free Channel!</b>\n\n🏆 VIP TP hits posted here.\n🔒 <b>Get exact entries:</b>\n👉 https://t.me/+1Suu_ZH2IvdmMTFk", False)
    print("Bot loop started: S1 Sweep, S2 Daily CRT, S3 Breakout, S4 Strict QM", flush=True)
    while True:
        try:
            last_heartbeat = time.time()
            check_telegram_commands()
            now_b = datetime.now(BROKER_TZ)
            today = now_b.date()
            if last_sent_clear_day != today:
                sent = {}
                pair_losses = {}
                last_sent_clear_day = today
            is_forex = 8 <= now_b.hour < 18
            is_nas = 16 <= now_b.hour < 22
            batch_5m = get_batch_data("5m"); time.sleep(1)
            batch_1m = get_batch_data("1m"); time.sleep(1)
            batch_1h = get_batch_data("1h"); time.sleep(1)
            batch_15m = get_batch_data("15m"); time.sleep(1)
            batch_1d = get_batch_data("1d")
            check_active_trades(batch_1m)
            send_daily_report()
            for sym in PAIRS.keys():
                try:
                    if pair_losses.get(sym, 0) >= 2: continue
                    if sym in ["NAS100","US30"] and not is_nas: continue
                    elif sym not in ["NAS100","US30","BTCUSD"] and not is_forex: continue
                    d5 = batch_5m.get(sym); d1 = batch_1m.get(sym); d1h = batch_1h.get(sym)
                    d15 = batch_15m.get(sym); dd = batch_1d.get(sym)
                    if not d5 or not d1 or not d1h or not d15 or not dd: continue
                    df5 = d5["df"]; df1 = d1["df"]; df1h = d1h["df"]
                    df15 = d15["df"]; dfd = dd["df"]
                    ema_200 = d1h["ema_200"]; ema_50 = d1h["ema_50"]
                    prev = get_just_closed_h1(df5)
                    if prev:
                        s1 = check_s1(sym, df5, prev, ema_200)
                        if s1:
                            strat, direction, entry, sl, tp1, tp2, ct = s1
                            key = f"{sym}_{prev['time']}_S1_{direction}"
                            if key not in sent:
                                sent[key] = True
                                send(format_vip_signal(sym,strat,direction,entry,sl,tp1,tp2,ct), True)
                                send(format_free_teaser(sym,strat,direction), False)
                                send_to_admin(format_admin_copy(sym,strat,direction,entry,sl,tp1,tp2,ct))
                                active_trades.append({"sym":sym,"direction":direction.split()[0],"entry":entry,"tp1":tp1,"tp2":tp2,"sl":sl,"tp1_hit":False})
                    s2 = check_daily_crt(sym, dfd, df15, ema_200)
                    if s2:
                        strat, direction, entry, sl, tp1, tp2, ct, qm_level = s2
                        key = f"{sym}_S2_{direction}_{round(qm_level, 2)}"
                        if key not in sent:
                            sent[key] = True
                            send(format_vip_signal(sym,strat,direction,entry,sl,tp1,tp2,ct), True)
                            send(format_free_teaser(sym,strat,direction), False)
                            send_to_admin(format_admin_copy(sym,strat,direction,entry,sl,tp1,tp2,ct))
                            active_trades.append({"sym":sym,"direction":direction.split()[0],"entry":entry,"tp1":tp1,"tp2":tp2,"sl":sl,"tp1_hit":False})
                    s3 = check_s3_breakout(sym, df1h, df5, ema_50)
                    if s3:
                        strat, direction, entry, sl, tp1, tp2, ct, qm_level = s3
                        key = f"{sym}_S3_{direction}_{round(qm_level, 2)}"
                        if key not in sent:
                            sent[key] = True
                            send(format_vip_signal(sym,strat,direction,entry,sl,tp1,tp2,ct), True)
                            send(format_free_teaser(sym,strat,direction), False)
                            send_to_admin(format_admin_copy(sym,strat,direction,entry,sl,tp1,tp2,ct))
                            active_trades.append({"sym":sym,"direction":direction.split()[0],"entry":entry,"tp1":tp1,"tp2":tp2,"sl":sl,"tp1_hit":False})
                    s4 = check_s4_strict_qm(sym, df1h, df5, ema_50)
                    if s4:
                        strat, direction, entry, sl, tp1, tp2, ct, qm_level = s4
                        key = f"{sym}_S4_{direction}_{round(qm_level, 2)}"
                        if key not in sent:
                            sent[key] = True
                            send(format_vip_signal(sym,strat,direction,entry,
