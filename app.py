
import streamlit as st
import pandas as pd
import numpy as np
import requests
import plotly.graph_objects as go
from datetime import datetime
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET
import re
import time
from pathlib import Path
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Kernix Market AI DEFINITIVA", layout="wide")

CAPITALE_DEFAULT = 150.0
SIGNALS_FILE = Path("storico_segnali.csv")
ITALY_TZ = ZoneInfo("Europe/Rome")

SYMBOLS = {
    "S&P 500": "^GSPC",
    "Nasdaq 100": "^NDX",
    "Oro": "GC=F",
    "Bitcoin": "BTC-USD",
    "EUR/USD": "EURUSD=X",
    "Apple": "AAPL",
    "Tesla": "TSLA",
    "Nvidia": "NVDA",
    "Microsoft": "MSFT",
    "Amazon": "AMZN",
}

NEWS_FEEDS = [
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC,%5ENDX,AAPL,TSLA,NVDA,MSFT,AMZN,BTC-USD,GC=F&region=US&lang=en-US",
    "https://www.investing.com/rss/news_25.rss",
    "https://www.investing.com/rss/news_301.rss",
    "https://www.investing.com/rss/news_1.rss",
]

BULLISH_WORDS = [
    "rally","gain","gains","higher","surge","surges","beat","beats","growth",
    "optimism","positive","bullish","record","strong","rebound","upbeat",
    "rate cut","cuts rates","soft landing","approval","inflows","upgrade",
    "outperform","buyback"
]

BEARISH_WORDS = [
    "fall","falls","drop","drops","lower","plunge","plunges","miss","misses",
    "recession","inflation","hawkish","bearish","war","risk","selloff",
    "crash","tariff","default","outflows","lawsuit","probe","downgrade",
    "underperform","warning","weak"
]

HIGH_IMPACT_WORDS = [
    "fed","federal reserve","powell","ecb","bce","cpi","inflation","payrolls",
    "jobs","unemployment","rates","rate","fomc","earnings","guidance","war",
    "oil","bitcoin","crypto","gdp","pce","treasury","yields","bond"
]

def play_alert_sound():
    components.html(
        """
        <script>
        try {
            const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            const oscillator = audioCtx.createOscillator();
            const gainNode = audioCtx.createGain();
            oscillator.type = "sine";
            oscillator.frequency.setValueAtTime(880, audioCtx.currentTime);
            gainNode.gain.setValueAtTime(0.0001, audioCtx.currentTime);
            gainNode.gain.exponentialRampToValueAtTime(0.40, audioCtx.currentTime + 0.03);
            gainNode.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.55);
            oscillator.connect(gainNode);
            gainNode.connect(audioCtx.destination);
            oscillator.start();
            oscillator.stop(audioCtx.currentTime + 0.6);
        } catch(e) { console.log(e); }
        </script>
        """,
        height=0,
    )

def clean_text(x):
    if not x:
        return ""
    x = re.sub("<.*?>", " ", x)
    x = re.sub(r"\s+", " ", x)
    return x.strip()

def fetch_news():
    articles = []
    for feed in NEWS_FEEDS:
        try:
            r = requests.get(feed, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:25]:
                title = clean_text(item.findtext("title"))
                desc = clean_text(item.findtext("description"))
                text = f"{title} {desc}".lower()
                bull = sum(1 for w in BULLISH_WORDS if w in text)
                bear = sum(1 for w in BEARISH_WORDS if w in text)
                impact = sum(1 for w in HIGH_IMPACT_WORDS if w in text)
                articles.append({"Titolo": title, "Sentiment": bull - bear, "Impatto": impact, "Testo": text})
        except Exception:
            continue
    return articles

def global_news_score(articles):
    if not articles:
        return 0, 0, "news non disponibili"
    sentiment = max(-20, min(20, sum(a["Sentiment"] for a in articles)))
    impact = min(20, sum(a["Impatto"] for a in articles))
    if sentiment >= 6:
        mood = "news globali positive"
    elif sentiment <= -6:
        mood = "news globali negative"
    else:
        mood = "news globali miste/neutre"
    if impact >= 12:
        mood += " + rischio eventi macro elevato"
    return sentiment, impact, mood

def asset_news_score(name, articles):
    keys = {
        "S&P 500": ["s&p", "sp500", "stocks", "wall street", "market"],
        "Nasdaq 100": ["nasdaq", "tech", "technology", "ai"],
        "Oro": ["gold", "xau", "precious"],
        "Bitcoin": ["bitcoin", "btc", "crypto"],
        "EUR/USD": ["euro", "dollar", "eur", "usd", "ecb", "fed"],
        "Apple": ["apple", "aapl", "iphone"],
        "Tesla": ["tesla", "tsla", "musk"],
        "Nvidia": ["nvidia", "nvda", "chips", "semiconductor", "ai"],
        "Microsoft": ["microsoft", "msft"],
        "Amazon": ["amazon", "amzn"],
    }.get(name, [])
    selected = [a for a in articles if any(k in a["Testo"] for k in keys)]
    if not selected:
        return 0, "news specifiche non decisive"
    s = max(-12, min(12, sum(a["Sentiment"] for a in selected)))
    if s >= 3:
        return s, "news specifiche positive"
    if s <= -3:
        return s, "news specifiche negative"
    return s, "news specifiche neutre"

def download(symbol, rng="6mo", interval="1d"):
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {"range": rng, "interval": interval}
        r = requests.get(url, params=params, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        data = r.json()
        result = data["chart"]["result"][0]
        timestamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
        df = pd.DataFrame({
            "Open": quote["open"],
            "High": quote["high"],
            "Low": quote["low"],
            "Close": quote["close"],
            "Volume": quote.get("volume", [0] * len(timestamps))
        })
        df["Date"] = pd.to_datetime(timestamps, unit="s")
        df = df.set_index("Date").dropna()
        if len(df) < 40:
            return None
        return df
    except Exception:
        return None

def rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def macd(close):
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    line = ema12 - ema26
    signal = line.ewm(span=9, adjust=False).mean()
    hist = line - signal
    return hist

def atr(df, period=14):
    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def timeframe_state(df):
    if df is None or len(df) < 40:
        return 0, "timeframe non disponibile"
    close = df["Close"]
    last = float(close.iloc[-1])
    ma9 = close.rolling(9).mean()
    ma21 = close.rolling(21).mean()
    r = rsi(close).iloc[-1]
    hist = macd(close)
    score = 0
    notes = []
    if last > float(ma9.iloc[-1]) > float(ma21.iloc[-1]):
        score += 2
        notes.append("trend positivo")
    elif last < float(ma9.iloc[-1]) < float(ma21.iloc[-1]):
        score -= 2
        notes.append("trend negativo")
    else:
        notes.append("trend misto")
    if 45 <= float(r) <= 68:
        score += 1
        notes.append("RSI sano")
    elif float(r) > 72:
        score -= 1
        notes.append("RSI tirato")
    elif float(r) < 35:
        score -= 1
        notes.append("RSI debole")
    if float(hist.iloc[-1]) > 0:
        score += 1
        notes.append("MACD positivo")
    else:
        score -= 1
        notes.append("MACD negativo")
    return score, ", ".join(notes)

def backtest_simple(df):
    if df is None or len(df) < 80:
        return 0, 0, "backtest non disponibile"
    close = df["Close"]
    ma10 = close.rolling(10).mean()
    ma20 = close.rolling(20).mean()
    r = rsi(close)
    trades = []
    in_trade = False
    entry = 0
    for i in range(25, len(df)-1):
        price = float(close.iloc[i])
        if not in_trade:
            cond = price > float(ma10.iloc[i]) > float(ma20.iloc[i]) and 45 <= float(r.iloc[i]) <= 70
            if cond:
                in_trade = True
                entry = float(close.iloc[i+1])
        else:
            exit_cond = price < float(ma10.iloc[i]) or float(r.iloc[i]) > 76
            if exit_cond:
                exit_price = float(close.iloc[i+1])
                trades.append((exit_price / entry - 1) * 100)
                in_trade = False
    if len(trades) < 3:
        return len(trades), 0, "pochi trade storici"
    winrate = sum(1 for t in trades if t > 0) / len(trades) * 100
    avg = sum(trades) / len(trades)
    return len(trades), round(winrate, 1), f"backtest: {len(trades)} trade, winrate {winrate:.1f}%, media {avg:.2f}%"

def position_size(risk_euro, entry, stop):
    dist = abs(entry - stop)
    if dist <= 0:
        return 0, 0
    qty = risk_euro / dist
    exposure = qty * entry
    return qty, exposure

def analyze_asset(name, symbol, articles, global_s, impact_level, global_note):
    daily = download(symbol, "6mo", "1d")
    hourly = download(symbol, "1mo", "60m")
    intraday = download(symbol, "5d", "15m")
    if daily is None:
        return None, None

    df = daily
    close = df["Close"]
    volume = df["Volume"]
    last = float(close.iloc[-1])
    ma10 = close.rolling(10).mean()
    ma20 = close.rolling(20).mean()
    ma50 = close.rolling(50).mean()
    rsi14 = rsi(close)
    hist = macd(close)
    atr14 = atr(df)

    mom3 = (last / float(close.iloc[-4]) - 1) * 100
    mom5 = (last / float(close.iloc[-6]) - 1) * 100
    mom20 = (last / float(close.iloc[-21]) - 1) * 100
    volatility = float(close.pct_change().rolling(10).std().iloc[-1] * np.sqrt(252) * 100)
    avg_vol = float(volume.rolling(20).mean().iloc[-1]) if float(volume.rolling(20).mean().iloc[-1]) > 0 else 0
    volume_ratio = float(volume.iloc[-1] / avg_vol) if avg_vol else 1

    score = 50
    notes = []

    if last > float(ma20.iloc[-1]):
        score += 7; notes.append("daily sopra media 20")
    else:
        score -= 7; notes.append("daily sotto media 20")

    if last > float(ma50.iloc[-1]):
        score += 7; notes.append("daily sopra media 50")
    else:
        score -= 6; notes.append("daily sotto media 50")

    if float(ma10.iloc[-1]) > float(ma20.iloc[-1]):
        score += 4; notes.append("spinta daily positiva")
    else:
        score -= 4; notes.append("spinta daily debole")

    rsi_value = float(rsi14.iloc[-1])
    if 45 <= rsi_value <= 66:
        score += 6; notes.append("RSI daily sano")
    elif rsi_value > 72:
        score -= 9; notes.append("RSI daily troppo alto")
    elif rsi_value < 35:
        score -= 7; notes.append("RSI daily debole")

    if mom3 > 0 and mom5 > 0 and mom20 > 0:
        score += 7; notes.append("momentum daily coerente positivo")
    elif mom3 < 0 and mom5 < 0 and mom20 < 0:
        score -= 8; notes.append("momentum daily negativo")
    else:
        score -= 1; notes.append("momentum daily misto")

    if float(hist.iloc[-1]) > 0:
        score += 5; notes.append("MACD daily positivo")
    else:
        score -= 5; notes.append("MACD daily negativo")

    if volume_ratio > 1.3:
        score += 3; notes.append("volume daily sopra media")
    elif volume_ratio < 0.6:
        score -= 4; notes.append("volume daily debole")

    if volatility > 50:
        score -= 11; risk = "ALTO"; notes.append("volatilità alta")
    elif volatility > 32:
        score -= 6; risk = "MEDIO/ALTO"; notes.append("volatilità elevata")
    elif volatility > 20:
        score -= 2; risk = "MEDIO"; notes.append("volatilità media")
    else:
        score += 3; risk = "BASSO/MEDIO"; notes.append("volatilità gestibile")

    h_score, h_note = timeframe_state(hourly)
    i_score, i_note = timeframe_state(intraday)
    score += h_score * 4
    score += i_score * 3
    notes.append("1H: " + h_note)
    notes.append("15M: " + i_note)

    n_trades, winrate, bt_note = backtest_simple(daily)
    if winrate >= 55:
        score += 5
    elif winrate and winrate < 45:
        score -= 5
    notes.append(bt_note)

    asset_s, asset_note = asset_news_score(name, articles)
    score += int(global_s * 0.2)
    score += asset_s
    notes.append(global_note)
    notes.append(asset_note)

    if impact_level >= 14:
        score -= 6
        notes.append("rischio news/macro alto")

    score = max(0, min(96, int(round(score))))

    block = []
    if rsi_value > 76:
        block.append("RSI estremo")
    if volatility > 55:
        block.append("volatilità eccessiva")
    if h_score < 0 and i_score < 0:
        block.append("timeframe intraday contrari")
    if impact_level >= 28:
        block.append("news/macro molto pesanti")

    if score >= 82 and not block:
        direction = "LONG PRIORITARIO"
        action = "POSSIBILE SOLO SU CONFERMA 15M/1H"
        alert = "ALTA ATTENZIONE"
    elif score >= 72 and not block:
        direction = "LONG"
        action = "ATTENDI CONFERMA"
        alert = "INTERESSANTE"
    elif score >= 58:
        direction = "ATTENDI"
        action = "NO INGRESSO AGGRESSIVO"
        alert = "ATTESA"
    elif score >= 42:
        direction = "DEBOLE"
        action = "EVITA"
        alert = "EVITA"
    else:
        direction = "SHORT / EVITA LONG"
        action = "NON ANDARE LONG"
        alert = "NEGATIVO"

    if block:
        direction = "ATTENDI" if score > 40 else direction
        action = "BLOCCO: " + ", ".join(block)
        alert = "BLOCCATO"

    atr_value = float(atr14.iloc[-1]) if not np.isnan(atr14.iloc[-1]) else last * 0.015
    stop_dist = max(atr_value * 1.1, last * 0.008)
    if risk in ["ALTO", "MEDIO/ALTO"]:
        stop_dist = max(stop_dist, last * 0.015)

    result = {
        "Ora": datetime.now(ITALY_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "Mercato": name,
        "Ticker": symbol,
        "Prezzo": round(last, 4),
        "Direzione": direction,
        "Azione": action,
        "Alert": alert,
        "Score": score,
        "Rischio": risk,
        "RSI": round(rsi_value, 2),
        "MACD": round(float(hist.iloc[-1]), 4),
        "Mom 3g %": round(mom3, 2),
        "Mom 5g %": round(mom5, 2),
        "Mom 20g %": round(mom20, 2),
        "Volatilità %": round(volatility, 2),
        "Volume ratio": round(volume_ratio, 2),
        "1H score": h_score,
        "15M score": i_score,
        "Backtest trade": n_trades,
        "Backtest winrate": winrate,
        "Stop LONG": round(last - stop_dist, 4),
        "Take LONG": round(last + stop_dist * 1.8, 4),
        "Stop SHORT": round(last + stop_dist, 4),
        "Take SHORT": round(last - stop_dist * 1.8, 4),
        "Motivi": " | ".join(notes)
    }
    return result, intraday if intraday is not None else daily

def append_signal(best):
    row = pd.DataFrame([best])
    if SIGNALS_FILE.exists():
        old = pd.read_csv(SIGNALS_FILE)
        combo = pd.concat([old, row], ignore_index=True)
    else:
        combo = row
    combo.tail(500).to_csv(SIGNALS_FILE, index=False)

st.title("KERNIX MARKET AI — DEFINITIVA")
st.caption("Refresh reale + alert sonoro + Daily/1H/15M + news/sentiment + rischio + stop/take + size + storico segnali.")

with st.sidebar:
    st.header("Impostazioni")
    capitale = st.number_input("Capitale disponibile (€)", min_value=10.0, value=CAPITALE_DEFAULT, step=10.0)
    rischio_pct = st.selectbox("Rischio massimo per operazione", [0.5, 1.0, 1.5, 2.0], index=1)
    refresh_seconds = st.selectbox("Refresh automatico", [15, 30, 60, 120, 300], index=1)
    auto_refresh = st.checkbox("Auto refresh reale", value=True)
    sound_alert = st.checkbox("Suono alert", value=True)
    save_history = st.checkbox("Salva storico segnali", value=True)
    risk_euro = capitale * rischio_pct / 100
    st.write(f"Rischio massimo stimato: **€ {risk_euro:.2f}**")

if auto_refresh:
    refresh_count = st_autorefresh(interval=refresh_seconds * 1000, key="kernix_refresh_counter")
else:
    refresh_count = 0

st.info(f"Ultimo aggiornamento reale ITALIA: {datetime.now(ITALY_TZ).strftime('%d/%m/%Y %H:%M:%S')} — Refresh automatici eseguiti: {refresh_count}")

with st.spinner("Analisi completa in corso..."):
    articles = fetch_news()
    global_s, impact_level, global_note = global_news_score(articles)
    rows = []
    charts = {}
    for name, symbol in SYMBOLS.items():
        res, chart = analyze_asset(name, symbol, articles, global_s, impact_level, global_note)
        if res is not None:
            rows.append(res)
            charts[name] = chart
        time.sleep(0.1)

if not rows:
    st.error("Nessun dato disponibile.")
    st.stop()

ranking = pd.DataFrame(rows).sort_values("Score", ascending=False).reset_index(drop=True)
best = ranking.iloc[0].to_dict()

if save_history:
    append_signal(best)

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Migliore", best["Mercato"])
c2.metric("Direzione", best["Direzione"])
c3.metric("Alert", best["Alert"])
c4.metric("Score", f'{best["Score"]}/96')
c5.metric("Rischio", best["Rischio"])
c6.metric("Rischio €", f"{risk_euro:.2f}")

if best["Alert"] in ["ALTA ATTENZIONE", "INTERESSANTE"]:
    st.success("Setup interessante: osserva su XTB, ma entra solo con conferma e size piccola.")
    if sound_alert:
        play_alert_sound()
elif best["Alert"] == "BLOCCATO":
    st.error("Setup bloccato: il sistema vede rischio e consiglia attesa.")
else:
    st.warning("Nessun ingresso aggressivo consigliato.")

entry = float(best["Prezzo"])
stop = float(best["Stop LONG"]) if "LONG" in best["Direzione"] else float(best["Stop SHORT"])
qty, exposure = position_size(risk_euro, entry, stop)

st.subheader("Decisione operativa migliore")
st.markdown(f"""
### {best['Mercato']} — {best['Direzione']} — {best['Alert']}

**Azione:** {best['Azione']}  
**Prezzo:** {best['Prezzo']}  
**Score:** {best['Score']}/96  
**Rischio strumento:** {best['Rischio']}  
**Rischio massimo:** € {risk_euro:.2f}  
**Size teorica:** {qty:.6f}  
**Esposizione teorica:** € {exposure:.2f}

### Scenario LONG
- Stop: {best['Stop LONG']}
- Take: {best['Take LONG']}

### Scenario SHORT
- Stop: {best['Stop SHORT']}
- Take: {best['Take SHORT']}

### Motivazione completa
{best['Motivi']}
""")

st.subheader("Classifica operativa completa")
cols = [
    "Mercato", "Prezzo", "Direzione", "Azione", "Alert", "Score", "Rischio",
    "RSI", "MACD", "Mom 3g %", "Mom 5g %", "Mom 20g %",
    "Volatilità %", "Volume ratio", "1H score", "15M score",
    "Backtest winrate", "Stop LONG", "Take LONG", "Stop SHORT", "Take SHORT"
]
st.dataframe(ranking[cols], use_container_width=True)

selected = st.selectbox("Grafico", list(charts.keys()))
df = charts[selected]

fig = go.Figure()
fig.add_trace(go.Candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name=selected))
fig.add_trace(go.Scatter(x=df.index, y=df["Close"].rolling(20).mean(), mode="lines", name="Media 20"))
fig.add_trace(go.Scatter(x=df.index, y=df["Close"].rolling(50).mean(), mode="lines", name="Media 50"))
fig.update_layout(height=600, xaxis_rangeslider_visible=False)
st.plotly_chart(fig, use_container_width=True)

st.subheader("News lette")
if articles:
    st.dataframe(pd.DataFrame(articles)[["Titolo", "Sentiment", "Impatto"]].head(30), use_container_width=True)
else:
    st.info("News non disponibili.")

st.subheader("Storico segnali")
if SIGNALS_FILE.exists():
    hist = pd.read_csv(SIGNALS_FILE)
    st.dataframe(hist.tail(50), use_container_width=True)
    st.download_button(
        "Scarica storico segnali CSV",
        hist.to_csv(index=False).encode("utf-8"),
        "storico_segnali.csv",
        "text/csv"
    )

st.subheader("Regole operative obbligatorie")
st.markdown("""
- Non entrare se Alert = BLOCCATO.
- Non entrare se Azione contiene BLOCCO.
- Con 150€ rischiare massimo 1€ / 1,50€ per trade.
- Una sola operazione alla volta.
- Stop già deciso prima dell'ingresso.
- Dopo 2 perdite giornaliere: fermarsi.
- Se XTB mostra spread alto o leva eccessiva: non entrare.
""")
