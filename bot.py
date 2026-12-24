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
    if time.time() - last_heartbeat > 180: return "STALE", 500
    return "OK", 200

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

threading.Thread(target=run_flask, daemon=True).start()

TOKEN = os.environ.get("TELEGRAM_TOKEN", "") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
FREE_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
VIP_CHAT_ID = os.environ.get("VIP_CHAT_ID", "")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "7279745404")
print(f"FREE:{bool(FREE_CHAT_ID)} VIP:{bool(VIP_CHAT_ID)} ADMIN:{bool(ADMIN_CHAT_ID)}", flush=True)

BROKER_TZ = ZoneInfo("Africa/Johannesburg")

PAIRS = {
    "EURUSD":"EURUSD","GBPUSD":"GBPUSD","USDJPY":"USDJPY","AUDUSD":"AUDUSD",
    "GBPJPY":"GBPJPY","XAUUSD":"XAUUSD","NAS100":"NAS100","US30":"US30","BTCUSD":"BTCUSD"
}
PIP_SIZE = {"EURUSD":0.0001,"GBPUSD":0.0001,"AUDUSD":0.0001,"USDJPY":0.01,"GBPJPY":0.01,"XAUUSD":0.1,"NAS100":1.0,"US30":1.0,"BTCUSD":1.0}
MIN_RANGE_PIPS = {"EURUSD":8,"GBPUSD":10,"AUDUSD":8,"USDJPY":8,"GBPJPY":15,"XAUUSD":80,"NAS100":30,"US30":40,"BTCUSD":200}
MIN_DAILY_RANGE = {"EURUSD":30,"GBPUSD":40,"AUDUSD":30,"USDJPY":30,"GBPJPY":60,"XAUUSD":300,"NAS100":150,"US30":200,"BTCUSD":800}
MIN_SL_SCALP = {"EURUSD":3,"GBPUSD":3,"AUDUSD":3,"USDJPY":3,"GBPJPY":5,"XAUUSD":50,"NAS100":20,"US30":30,"BTCUSD":50}
MAX_SL_SCALP = {"EURUSD":25,"GBPUSD":30,"AUDUSD":25,"USDJPY":25,"GBPJPY":40,"XAUUSD":300,"NAS100":120,"US30":150,"BTCUSD":600}
MIN_SL_MACRO = {"EURUSD":10,"GBPUSD":12,"AUDUSD":10,"USDJPY":10,"GBPJPY":20,"XAUUSD":160,"NAS100":60,"US30":80,"BTCUSD":150}
MAX_SL_MACRO = {"EURUSD":60,"GBPUSD":70,"AUDUSD":60,"USDJPY":60,"GBPJPY":90,"XAUUSD":600,"NAS100":250,"US30":300,"BTCUSD":1500}
MIN_SL_DAILY = {"EURUSD":8,"GBPUSD":10,"AUDUSD":8,"USDJPY":8,"GBPJPY":15,"XAUUSD":100,"NAS100":40,"US30":50,"BTCUSD":100}
MAX_SL_DAILY = {"EURUSD":50,"GBPUSD":60,"AUDUSD":50,"USDJPY":50,"GBPJPY":80,"XAUUSD":500,"NAS100":220,"US30":250,"BTCUSD":1000}
MIN_SL_QM = {"EURUSD":8,"GBPUSD":10,"AUDUSD":8,"USDJPY":8,"GBPJPY":15,"XAUUSD":100,"NAS100":40,"US30":50,"BTCUSD":100}
MAX_SL_QM = {"EURUSD":60,"GBPUSD":70,"AUDUSD":60,"USDJPY":60,"GBPJPY":90,"XAUUSD":600,"NAS100":250,"US30":300,"BTCUSD":1500}

sent = {}
active_trades = []
daily_stats = {"wins":0,"losses":0,"pips":0.0}
pair_losses = {}
last_report_day = None
last_sent_clear_day = None
last_update_id = 0
bq = Biquote()

def to_pips(diff, sym): return abs(diff) / PIP_SIZE[sym]

def send(msg, is_vip=True):
    target_id = VIP_CHAT_ID if is_vip else FREE_CHAT_ID
    if not TOKEN or not target_id: return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": target_id, "text": msg, "parse_mode": "HTML"}, timeout=15)
    except Exception as e:
        print(f"Send fail: {e}", flush=True)

def send_to_admin(msg):
    if not TOKEN or not ADMIN_CHAT_ID: return
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": ADMIN_CHAT_ID, "text": msg, "parse_mode": "HTML"}, timeout=15)
    except Exception as e:
        print(f"Admin send fail: {e}", flush=True)

def fmt_price(sym, v):
    if sym in ["GBPJPY","USDJPY","EURJPY"]: return f"{v:.3f}"
    if sym == "XAUUSD": return f"{v:.2f}"
    if sym in ["NAS100","US30","BTCUSD"]: return f"{v:.1f}"
    return f"{v:.5f}"

def format_vip_signal(sym, strategy_name, direction, entry, sl, tp1, tp2, ct):
    sl_p = to_pips(entry - sl, sym); tp1_p = to_pips(tp1 - entry, sym); tp2_p = to_pips(tp2 - entry, sym)
    t = ct.strftime('%H:%M') if hasattr(ct,'strftime') else str(ct)
    d = "🟢" if "BUY" in direction else "🔴"
    u = "points" if sym in ["NAS100","US30","BTCUSD"] else "pips"
    return (f"🚨 <b>{sym} | {direction} {d}</b>\n💎 <b>VIP Premium Setup</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"➡️ <b>Entry:</b> <code>{fmt_price(sym,entry)}</code>\n🛑 <b>SL:</b> <code>{fmt_price(sym,sl)}</code> ({sl_p:.1f} {u})\n"
            f"🎯 <b>TP1:</b> <code>{fmt_price(sym,tp1)}</code> ({tp1_p:.1f} {u})\n🎯 <b>TP2:</b> <code>{fmt_price(sym,tp2)}</code> ({tp2_p:.1f} {u})\n"
            f"━━━━━━━━━━━━━━━━━━\n🕒 <b>Time:</b> {t} SAST\n\n⚠️ <i>Manage your risk. Not financial advice.</i>")

def format_free_teaser(sym, strategy_name, direction):
    d = "🟢" if "BUY" in direction else "🔴"
    return (f"👀 <b>VIP Alert Triggered</b> {d}\nA <b>{sym}</b> {direction.split()[0]} signal just fired!\n\n"
            f"🔒 <i>Entry, Stop Loss, and Take Profits are hidden from the free channel.</i>\n"
            f"👉 <b>Upgrade to VIP to get instant entries:</b> https://t.me/+1Suu_ZH2IvdmMTFk")

def format_admin_copy(sym, strategy_name, direction, entry, sl, tp1, tp2, ct):
    t = ct.strftime('%H:%M') if hasattr(ct,'strftime') else str(ct)
    return (f"🔐 <b>ADMIN COPY</b>\nPair: {sym}\nStrategy: {strategy_name}\nDirection: {direction}\n"
            f"Entry: {fmt_price(sym,entry)}\nSL: {fmt_price(sym,sl)}\nTP1: {fmt_price(sym,tp1)}\nTP2: {fmt_price(sym,tp2)}\nTime: {t} SAST")

def calculate_ema(df, period):
    if df is None or len(df) < period: return None
    df['ema'] = df['c'].ewm(span=period, adjust=False).mean()
    return float(df.iloc[-1]['ema'])

def get_batch_data(interval):
    valid = {"1m","5m","15m","30m","1h","4h","1d"}
    alias = {"15min":"15m","1day":"1d"}
    bq_interval = alias.get(interval, interval)
    if bq_interval not in valid:
        print(f"Unsupported interval: {interval}", flush=True); return {}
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
            if df['time'].dt.tz is not None: df['broker'] = df['time'].dt.tz_convert(BROKER_TZ)
            else: df['broker'] = df['time'].dt.tz_localize('UTC').dt.tz_convert(BROKER_TZ)
            for c in ["o","h","l","c"]: df[c] = df[c].astype(float)
            e200 = calculate_ema(df,200) if bq_interval == "1h" else None
            e50 = calculate_ema(df,50) if bq_interval == "1h" else None
            result_dict[sym] = {"df": df[["broker","o","h","l","c"]], "ema_200": e200, "ema_50": e50}
        except Exception as e:
            print(f"Biquote error {sym}: {e}", flush=True)
    return result_dict

def get_just_closed_h1(df5):
    if df5 is None or df5.empty: return None
    df = df5.set_index('broker').resample('1h').agg({'o':'first','h':'max','l':'min','c':'last'}).dropna()
    if len(df) < 2: return None
    row = df.iloc[-2]
    return {"high":float(row["h"]), "low":float(row["l"]), "close":float(row["c"]), "time":df.index[-2]}

def check_s1(sym, df5, prev, ema_200):
    if prev is None or ema_200 is None: return None
    ph, pl = prev["high"], prev["low"]
    if to_pips(ph - pl, sym) < MIN_RANGE_PIPS[sym]: return None
    now_b = datetime.now(BROKER_TZ)
    hs = now_b.replace(minute=0, second=0, microsecond=0)
    df = df5[(df5["broker"] >= hs) & (df5["broker"] + pd.Timedelta(minutes=5) <= now_b)].copy()
    if df.empty or len(df) < 2: return None
    cur = df.iloc[-1]; past = df.iloc[:-1]
    ch, cl, co, cc = float(cur["h"]), float(cur["l"]), float(cur["o"]), float(cur["c"])
    if cur["broker"].minute > 45: return None
    out_l = (past["c"] < pl).any(); out_h = (past["c"] > ph).any()
    if cl < pl and cc > pl:
        if out_l and cc < pl + (MIN_RANGE_PIPS[sym]*PIP_SIZE[sym]): return None
        if cc < ema_200: return None
        e = cc; sl = cl - 2*PIP_SIZE[sym]; tp1 = (ph+pl)/2; tp2 = ph
        rp = to_pips(e-sl,sym)
        if e >= tp1 or rp < MIN_SL_SCALP[sym] or rp > MAX_SL_SCALP[sym]: return None
        return ("5M Sweep (S1)","BUY 🟢",e,sl,tp1,tp2,cur["broker"])
    if ch > ph and cc < ph:
        if out_h and cc > ph - (MIN_RANGE_PIPS[sym]*PIP_SIZE[sym]): return None
        if cc > ema_200: return None
        e = cc; sl = ch + 2*PIP_SIZE[sym]; tp1 = (ph+pl)/2; tp2 = pl
        rp = to_pips(sl-e,sym)
        if e <= tp1 or rp < MIN_SL_SCALP[sym] or rp > MAX_SL_SCALP[sym]: return None
        return ("5M Sweep (S1)","SELL 🔴",e,sl,tp1,tp2,cur["broker"])
    return None

def check_daily_crt(sym, dfd, df15, ema_200):
    if dfd is None or len(dfd) < 3 or df15 is None or ema_200 is None: return None
    yd = dfd.iloc[-2]; ydh, ydl = float(yd["h"]), float(yd["l"])
    if to_pips(ydh - ydl, sym) < MIN_DAILY_RANGE[sym]: return None
    mid = (ydh + ydl)/2
    cur = df15.iloc[-1]; ch, cl, co, cc = float(cur["h"]), float(cur["l"]), float(cur["o"]), float(cur["c"])
    if abs(cc - mid) <= (ydh - ydl)*0.10: return None
    if cc > mid and ch > ydh and cc < ydh and cc < co:
        e = cc; sl = ch + 2*PIP_SIZE[sym]; rp = to_pips(sl-e, sym)
        if rp < MIN_SL_DAILY[sym] or rp > MAX_SL_DAILY[sym] or cc > ema_200: return None
        if e <= mid or e <= ydl: return None
        return ("Daily CRT (S2)","SELL 🔴",e,sl,mid,ydl,cur["broker"],ydh)
    if cc < mid and cl < ydl and cc > ydl and cc > co:
        e = cc; sl = cl - 2*PIP_SIZE[sym]; rp = to_pips(e-sl, sym)
        if rp < MIN_SL_DAILY[sym] or rp > MAX_SL_DAILY[sym] or cc < ema_200: return None
        if e >= mid or e >= ydh: return None
        return ("Daily CRT (S2)","BUY 🟢",e,sl,mid,ydh,cur["broker"],ydl)
    return None

def check_s3_breakout(sym, df1h, df5, ema_50):
    if df1h is None or len(df1h) < 60 or df5 is None or ema_50 is None: return None
    zone = df1h.tail(60).copy(); st = zone.iloc[:-10]
    if len(st) < 20: return None
    mh, ml = float(st["h"].max()), float(st["l"].min())
    if to_pips(mh - ml, sym) < MIN_RANGE_PIPS[sym]*3: return None
    rec = zone.tail(20); bh = (rec["h"] > mh).any(); bl = (rec["l"] < ml).any()
    cur = df5.iloc[-1]; ch, cl, co, cc = float(cur["h"]), float(cur["l"]), float(cur["o"]), float(cur["c"])
    tol = 5*PIP_SIZE[sym]; floor = MIN_SL_MACRO[sym]*PIP_SIZE[sym]; cap = MAX_SL_MACRO[sym]*PIP_SIZE[sym]
    if bh and cc > ema_50 and abs(cl - mh) <= tol and cc > mh and cc > co:
        e = cc; sl = cl - 2*PIP_SIZE[sym]
        if e - sl < floor: sl = e - floor
        r = e - sl
        if r <= cap: return ("1H Breakout/Retest (S3)","BUY 🟢",e,sl,e+1.5*r,e+3*r,cur["broker"],mh)
    if bl and cc < ema_50 and abs(ch - ml) <= tol and cc < ml and cc < co:
        e = cc; sl = ch + 2*PIP_SIZE[sym]
        if sl - e < floor: sl = e + floor
        r = sl - e
        if r <= cap: return ("1H Breakout/Retest (S3)","SELL 🔴",e,sl,e-1.5*r,e-3*r,cur["broker"],ml)
    return None

def check_s4_strict_qm(sym, df1h, df5, ema_50):
    if df1h is None or len(df1h) < 80 or df5 is None or ema_50 is None: return None
    zone = df1h.tail(80).copy(); sw = zone.iloc[:-5]
    if len(sw) < 30: return None
    lz = sw.iloc[:-10]
    if len(lz) < 15: return None
    ll, lh = float(lz["l"].min()), float(lz["h"].max())
    hz = sw.iloc[-10:]; hh, hl = float(hz["h"].max()), float(hz["l"].min())
    rec = zone.tail(15); bl = (rec["l"] < ll).any(); bh = (rec["h"] > lh).any()
    cur = df5.iloc[-1]; ch, cl, co, cc = float(cur["h"]), float(cur["l"]), float(cur["o"]), float(cur["c"])
    tol = 5*PIP_SIZE[sym]
    if hh > lh and bl and cc < ema_50 and abs(ch - ll) <= tol and cc < ll and cc < co:
        e = cc; sl = ch + 2*PIP_SIZE[sym]; r = sl - e; rp = to_pips(r,sym)
        if MIN_SL_QM[sym] <= rp <= MAX_SL_QM[sym]:
            return ("Strict 1H QM (S4)","SELL 🔴",e,sl,e-1.5*r,e-3*r,cur["broker"],ll)
    if hl < ll and bh and cc > ema_50 and abs(cl - lh) <= tol and cc > lh and cc > co:
        e = cc; sl = cl - 2*PIP_SIZE[sym]; r = e - sl; rp = to_pips(r,sym)
        if MIN_SL_QM[sym] <= rp <= MAX_SL_QM[sym]:
            return ("Strict 1H QM (S4)","BUY 🟢",e,sl,e+1.5*r,e+3*r,cur["broker"],lh)
    return None

def check_active_trades(batch_1m):
    global active_trades, daily_stats, pair_losses
    keep = []
    for t in active_trades:
        sym, d, tp1, tp2, sl = t["sym"], t["direction"], t["tp1"], t["tp2"], t["sl"]
        if sym not in batch_1m: keep.append(t); continue
        df = batch_1m[sym]["df"]
        if df is None or df.empty: keep.append(t); continue
        p = float(df.iloc[-1]["c"])
        if not t["tp1_hit"]:
            if (d=="BUY" and p>=tp1) or (d=="SELL" and p<=tp1):
                send(f"✅ <b>VIP TP1 HIT</b> on <b>{sym}</b>!\nPrice: <code>{fmt_price(sym,p)}</code>\n\n<i>Secure partial profits and move SL to Break-Even!</i>", True)
                t["tp1_hit"] = True
        if (d=="BUY" and p>=tp2) or (d=="SELL" and p<=tp2):
            msg = f"🏆 <b>TP2 HIT</b> on <b>{sym}</b>! Full Trade Closed.\nPrice: <code>{fmt_price(sym,p)}</code>"
            send(msg, True); send(msg+"\n\n👉 <i>Join VIP for live entries!</i>", False)
            daily_stats["wins"] += 1; daily_stats["pips"] += to_pips(abs(tp2-t["entry"]), sym); continue
        if (d=="BUY" and p<=sl) or (d=="SELL" and p>=sl):
            send(f"🛑 <b>VIP SL HIT</b> on <b>{sym}</b>. Trade Closed.\nPrice: <code>{fmt_price(sym,p)}</code>", True)
            daily_stats["losses"] += 1; daily_stats["pips"] -= to_pips(abs(t["entry"]-sl), sym)
            pair_losses[sym] = pair_losses.get(sym,0) + 1; continue
        keep.append(t)
    active_trades = keep

def send_daily_report():
    global daily_stats, last_report_day
    today = datetime.now(BROKER_TZ).date(); now_b = datetime.now(BROKER_TZ)
    if now_b.hour == 23 and now_b.minute >= 55 and last_report_day != today:
        tot = daily_stats["wins"] + daily_stats["losses"]
        if tot > 0:
            wr = (daily_stats["wins"]/tot)*100
            rep = (f"📊 <b>SWEEP MASTER DAILY REPORT</b>\n🗓️ Date: {today.strftime('%d %b %Y')}\n━━━━━━━━━━━━━━━━━━\n"
                   f"✅ Wins: {daily_stats['wins']}\n🛑 Losses: {daily_stats['losses']}\n"
                   f"📈 Total Pips/Points: {daily_stats['pips']:+.1f}\n🎯 Win Rate: {wr:.0f}%\n"
                   f"━━━━━━━━━━━━━━━━━━\n🤖 <i>The algorithm never sleeps.</i>")
            send(rep, True)
            send(rep.replace("SWEEP MASTER DAILY REPORT","FREE CHANNEL SUMMARY")+"\n\n🔒 <i>Join VIP for exact entries.</i>", False)
            daily_stats = {"wins":0,"losses":0,"pips":0.0}; last_report_day = today

def check_telegram_commands():
    global last_update_id
    if not TOKEN: return
    try:
        r = requests.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates?offset={last_update_id}", timeout=10)
        data = r.json()
        if data.get("ok") and data.get("result"):
            for u in data["result"]:
                last_update_id = u["update_id"] + 1
                msg = u.get("message") or u.get("channel_post")
                if msg and "text" in msg and msg["text"].lower().strip() == "/report":
                    force_daily_report()
    except Exception: pass

def force_daily_report():
    today = datetime.now(BROKER_TZ).date()
    tot = daily_stats["wins"] + daily_stats["losses"]
    wr = (daily_stats["wins"]/tot)*100 if tot > 0 else 0
    pips = daily_stats["pips"] if tot > 0 else 0.0
    rep = (f"📊 <b>SWEEP MASTER LIVE REPORT</b>\n🗓️ Date: {today.strftime('%d %b %Y')}\n━━━━━━━━━━━━━━━━━━\n"
           f"✅ Wins: {daily_stats['wins']}\n🛑 Losses: {daily_stats['losses']}\n"
           f"📈 Total Pips/Points: {pips:+.1f}\n🎯 Win Rate: {wr:.0f}%\n"
           f"━━━━━━━━━━━━━━━━━━\n🤖 <i>Report generated on demand.</i>")
    send(rep, True)

def bot_loop():
    global last_heartbeat, sent, last_sent_clear_day, pair_losses
    send("👋 <b>Welcome to Professor's Sweep VIP!</b>\n\n📊 <b>Pairs:</b> 9 Pairs\n⚡ <b>Premium Setups Only</b>\n🕒 <b>Timezone:</b> SAST\n\n<i>Manage your risk. Let's hunt!</i>", True)
    send("👋 <b>Welcome to the Free Channel!</b>\n\n🏆 VIP TP hits posted here.\n🔒 <b>Get exact entries:</b>\n👉 https://t.me/+1Suu_ZH2IvdmMTFk", False)
    print("Bot loop started: S1 Sweep, S2 Daily CRT, S3 Breakout, S4 Strict QM", flush=True)
    while True:
        try:
            last_heartbeat = time.time()
            check_telegram_commands()
            now_b = datetime.now(BROKER_TZ); today = now_b.date()
            if last_sent_clear_day != today:
                sent = {}; pair_losses = {}; last_sent_clear_day = today
            is_forex = 8 <= now_b.hour < 18
            is_nas = 16 <= now_b.hour < 22
            b5 = get_batch_data("5m"); time.sleep(1)
            b1 = get_batch_data("1m"); time.sleep(1)
            b1h = get_batch_data("1h"); time.sleep(1)
            b15 = get_batch_data("15m"); time.sleep(1)
            b1d = get_batch_data("1d")
            check_active_trades(b1)
            send_daily_report()
            for sym in PAIRS.keys():
                try:
                    if pair_losses.get(sym, 0) >= 2: continue
                    if sym in ["NAS100","US30"] and not is_nas: continue
                    elif sym not in ["NAS100","US30","BTCUSD"] and not is_forex: continue
                    d5, d1, d1h, d15, dd = b5.get(sym), b1.get(sym), b1h.get(sym), b15.get(sym), b1d.get(sym)
                    if not d5 or not d1 or not d1h or not d15 or not dd: continue
                    df5, df1h, df15, dfd = d5["df"], d1h["df"], d15["df"], dd["df"]
                    e200, e50 = d1h["ema_200"], d1h["ema_50"]
                    prev = get_just_closed_h1(df5)
                    if prev:
                        s1 = check_s1(sym, df5, prev, e200)
                        if s1:
                            st, dr, e, sl, t1, t2, ct = s1
                            k = f"{sym}_{prev['time']}_S1_{dr}"
                            if k not in sent:
                                sent[k] = True
                                send(format_vip_signal(sym,st,dr,e,sl,t1,t2,ct), True)
                                send(format_free_teaser(sym,st,dr), False)
                                send_to_admin(format_admin_copy(sym,st,dr,e,sl,t1,t2,ct))
                                active_trades.append({"sym":sym,"direction":dr.split()[0],"entry":e,"tp1":t1,"tp2":t2,"sl":sl,"tp1_hit":False})
                    s2 = check_daily_crt(sym, dfd, df15, e200)
                    if s2:
                        st, dr, e, sl, t1, t2, ct, qm = s2
                        k = f"{sym}_S2_{dr}_{round(qm,2)}"
                        if k not in sent:
                            sent[k] = True
                            send(format_vip_signal(sym,st,dr,e,sl,t1,t2,ct), True)
                            send(format_free_teaser(sym,st,dr), False)
                            send_to_admin(format_admin_copy(sym,st,dr,e,sl,t1,t2,ct))
                            active_trades.append({"sym":sym,"direction":dr.split()[0],"entry":e,"tp1":t1,"tp2":t2,"sl":sl,"tp1_hit":False})
                    s3 = check_s3_breakout(sym, df1h, df5, e50)
                    if s3:
                        st, dr, e, sl, t1, t2, ct, qm = s3
                        k = f"{sym}_S3_{dr}_{round(qm,2)}"
                        if k not in sent:
                            sent[k] = True
                            send(format_vip_signal(sym,st,dr,e,sl,t1,t2,ct), True)
                            send(format_free_teaser(sym,st,dr), False)
                            send_to_admin(format_admin_copy(sym,st,dr,e,sl,t1,t2,ct))
                            active_trades.append({"sym":sym,"direction":dr.split()[0],"entry":e,"tp1":t1,"tp2":t2,"sl":sl,"tp1_hit":False})
                    s4 = check_s4_strict_qm(sym, df1h, df5, e50)
                    if s4:
                        st, dr, e, sl, t1, t2, ct, qm = s4
                        k = f"{sym}_S4_{dr}_{round(qm,2)}"
                        if k not in sent:
                            sent[k] = True
                            send(format_vip_signal(sym,st,dr,e,sl,t1,t2,ct), True)
                            send(format_free_teaser(sym,st,dr), False)
                            send_to_admin(format_admin_copy(sym,st,dr,e,sl,t1,t2,ct))
                            active_trades.append({"sym":sym,"direction":dr.split()[0],"entry":e,"tp1":t1,"tp2":t2,"sl":sl,"tp1_hit":False})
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
