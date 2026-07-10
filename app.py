"""
Human-in-the-Loop (HITL) Agentic Mean-Reversion Signal Engine
================================================================
Architecture summary (for interview talking points):

1. DATA LAYER: yfinance -> @st.cache_data(ttl="1h") so the expensive network
   pull only happens once an hour per ticker, not on every widget interaction.
2. QUANT LAYER: Pandas 3.0-compliant vectorized indicator math. No
   `inplace=True` anywhere -- Pandas 3.0 ships Copy-on-Write by default, and
   inplace mutation on a CoW-backed DataFrame is unreliable / deprecated, so
   every transformation below uses explicit reassignment (df = df.assign(...)
   or df["col"] = ...).
3. AGENT LAYER: Claude 3.5 Sonnet is invoked ONLY when a quantitative signal
   (oversold Bollinger break) already fired. The LLM is not a decision-maker
   from scratch -- it's a constrained "execution agent" that sizes/reasons
   about a signal a deterministic system already produced. This is the AI
   safety pattern: the model's authority is bounded to structured JSON output
   over a narrow decision space, not free-form control.
4. HITL LAYER: st.fragment isolates the approve/reject staging UI so a human
   must explicitly click "Approve Trade" before anything is treated as
   executed. Because it's a fragment, clicking Approve/Reject only reruns
   that fragment's script block -- NOT the full page -- so the yfinance pull
   and the Claude API call (both expensive/slow) do not re-fire just because
   a human is reviewing the proposal. This is what makes the HITL gate cheap
   enough to actually use.
"""

import json
from datetime import datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf
from anthropic import Anthropic

# ---------------------------------------------------------------------------
# App config
# ---------------------------------------------------------------------------
st.set_page_config(page_title="HITL Mean-Reversion Signal Engine", layout="wide")

CLAUDE_MODEL = "claude-3-5-sonnet-20241022"
BOLLINGER_WINDOW = 20
BOLLINGER_STD_MULT = 2.0
TRADING_DAYS_PER_YEAR = 252


# ---------------------------------------------------------------------------
# 1. DATA INGESTION  (@st.cache_data keeps yfinance calls off the hot path)
# ---------------------------------------------------------------------------
@st.cache_data(ttl="1h", show_spinner="Pulling market data...")
def fetch_price_history(ticker: str) -> pd.DataFrame:
    """Pull 2 years of daily OHLCV data for `ticker` via yfinance.

    Pandas 3.0 compliance note: every step below uses explicit reassignment
    (`df = df.something()`), never `inplace=True`. Under Pandas 3.0's
    Copy-on-Write engine, inplace ops on a frame that may share a data buffer
    with another object are unsafe / silently no-op in some cases, so
    reassignment is the only pattern guaranteed to behave correctly.
    """
    raw = yf.download(
        ticker,
        period="2y",
        interval="1d",
        auto_adjust=True,
        progress=False,
    )

    if raw is None or raw.empty:
        return pd.DataFrame()

    df = raw.copy()

    # yfinance sometimes returns MultiIndex columns (Ticker, Field) even for
    # a single symbol depending on version -- flatten defensively.
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    # Explicit reassignment, no inplace=True.
    df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
    df = df.sort_index()

    return df


# ---------------------------------------------------------------------------
# 2. QUANTITATIVE MATH: Bollinger Bands + oversold signal
# ---------------------------------------------------------------------------
def compute_bollinger_signals(df: pd.DataFrame) -> pd.DataFrame:
    """Compute SMA/Bollinger Bands and the oversold mean-reversion signal.

    Again: no inplace mutation. Each derived column is produced via
    `.assign()`-style explicit reassignment so the transformation pipeline
    stays a clean, referentially-transparent chain -- important under
    Pandas 3.0 Copy-on-Write semantics where chained inplace calls can break.
    """
    if df.empty:
        return df

    out = df.copy()

    sma = out["Close"].rolling(window=BOLLINGER_WINDOW).mean()
    rolling_std = out["Close"].rolling(window=BOLLINGER_WINDOW).std()

    out["SMA20"] = sma
    out["RollingStd20"] = rolling_std
    out["UpperBand"] = sma + (BOLLINGER_STD_MULT * rolling_std)
    out["LowerBand"] = sma - (BOLLINGER_STD_MULT * rolling_std)

    # Boolean signal: oversold / mean-reversion buy candidate.
    out["Signal"] = out["Close"] < out["LowerBand"]

    return out


# ---------------------------------------------------------------------------
# 3. VECTORIZED BACKTEST (no explicit for-loops)
# ---------------------------------------------------------------------------
def run_backtest(df: pd.DataFrame) -> dict:
    """Vectorized backtest of the Bollinger mean-reversion strategy.

    State machine (built with vectorized ops, not a Python loop):
      - Entry: Close crosses below the Lower Band (oversold, `Signal`=True)
      - Exit:  Close crosses back above the SMA (reversion to the mean)
      - Position is forward-filled between entry/exit events, then shifted
        one day forward to avoid lookahead bias (we can only act on a
        signal the day AFTER it was observed at the close).
    """
    if df.empty or len(df) < BOLLINGER_WINDOW + 1:
        return {"cumulative_return": 0.0, "max_drawdown": 0.0, "sharpe_ratio": 0.0}

    work = df.copy()

    entries = work["Signal"]
    exits = work["Close"] > work["SMA20"]

    raw_state = pd.Series(np.nan, index=work.index)
    raw_state[entries] = 1.0
    raw_state[exits & ~entries] = 0.0
    raw_state = raw_state.ffill().fillna(0.0)

    # Shift by 1 to trade on the next bar, not the signal bar itself.
    position = raw_state.shift(1).fillna(0.0)

    daily_returns = work["Close"].pct_change().fillna(0.0)
    strategy_returns = position * daily_returns

    wealth_curve = (1.0 + strategy_returns).cumprod()
    cumulative_return = float(wealth_curve.iloc[-1] - 1.0)

    running_max = wealth_curve.cummax()
    drawdown_series = (wealth_curve - running_max) / running_max
    max_drawdown = float(drawdown_series.min())

    return_std = strategy_returns.std()
    if return_std and return_std > 0:
        sharpe_ratio = float(
            (strategy_returns.mean() / return_std) * np.sqrt(TRADING_DAYS_PER_YEAR)
        )
    else:
        sharpe_ratio = 0.0

    return {
        "cumulative_return": cumulative_return,
        "max_drawdown": max_drawdown,
        "sharpe_ratio": sharpe_ratio,
    }


# ---------------------------------------------------------------------------
# 4. AGENTIC WORKFLOW: Claude as a bounded execution agent
# ---------------------------------------------------------------------------
def build_agent_prompt(ticker: str, recent: pd.DataFrame) -> str:
    """Serialize the last 5 trading days of price/band data into a prompt."""
    recent_records = recent[
        ["Close", "SMA20", "UpperBand", "LowerBand", "Signal"]
    ].tail(5)

    lines = []
    for idx, row in recent_records.iterrows():
        lines.append(
            f"{idx.date()}: Close={row['Close']:.2f}, SMA20={row['SMA20']:.2f}, "
            f"UpperBand={row['UpperBand']:.2f}, LowerBand={row['LowerBand']:.2f}, "
            f"Signal={bool(row['Signal'])}"
        )
    history_block = "\n".join(lines)

    prompt = f"""You are a disciplined execution agent for a systematic mean-reversion
strategy on {ticker}. A quantitative Bollinger Band model has ALREADY fired an
oversold buy signal on the most recent trading day (Close < Lower Band). Your
job is not to invent a new thesis -- it is to evaluate the SEVERITY of this
specific band break using the data below and propose a bounded, sensible trade.

Last 5 trading days:
{history_block}

Evaluate how far price has broken below the lower band relative to recent
volatility, and propose a conservative trade sized for a single-name mean
reversion position (not a full-conviction bet).

Respond with ONLY a strict JSON object -- no markdown fences, no prose before
or after -- using exactly these keys:
{{
  "Trade_Action": "Buy" or "Hold",
  "Proposed_Size": "<e.g. '100 shares'>",
  "Take_Profit_Target": <a specific numeric price, e.g. 187.50>,
  "Reasoning": "<1-2 sentence justification>"
}}
"""
    return prompt


def call_claude_agent(api_key: str, ticker: str, recent: pd.DataFrame) -> dict | None:
    """Call the Anthropic API and parse the agent's strict JSON response.

    Safety note: this function is deliberately called ONLY when a
    deterministic signal has already fired (see main() below). The agent
    cannot originate a trade on its own -- it can only annotate/size a trade
    the quant layer already flagged, and even then the result lands in a
    staging area that requires an explicit human click to "approve." That
    three-stage gate (signal -> agent proposal -> human approval) is the
    core HITL safety property of this app.
    """
    client = Anthropic(api_key=api_key)
    prompt = build_agent_prompt(ticker, recent)

    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=400,
        messages=[{"role": "user", "content": prompt}],
    )

    raw_text = response.content[0].text.strip()

    # Defensive parsing: strip accidental markdown fences if the model adds them.
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`")
        raw_text = raw_text.replace("json\n", "", 1).strip()

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        st.error("Agent did not return valid JSON. Raw response shown below.")
        st.code(raw_text)
        return None

    return parsed


# ---------------------------------------------------------------------------
# 5. PLOTLY VISUALIZATION
# ---------------------------------------------------------------------------
def render_price_chart(df: pd.DataFrame, ticker: str) -> go.Figure:
    fig = go.Figure()

    fig.add_trace(
        go.Candlestick(
            x=df.index,
            open=df["Open"],
            high=df["High"],
            low=df["Low"],
            close=df["Close"],
            name=ticker,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df.index, y=df["SMA20"], mode="lines",
            name="20-day SMA", line=dict(color="orange", width=1.5),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df.index, y=df["UpperBand"], mode="lines",
            name="Upper Band", line=dict(color="gray", width=1, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df.index, y=df["LowerBand"], mode="lines",
            name="Lower Band", line=dict(color="gray", width=1, dash="dot"),
            fill="tonexty", fillcolor="rgba(128,128,128,0.08)",
        )
    )

    fig.update_layout(
        title=f"{ticker} — Price with Bollinger Bands",
        xaxis_title="Date",
        yaxis_title="Price ($)",
        template="plotly_white",
        height=550,
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )

    # Crucial fix: remove weekend gaps from the candlestick x-axis.
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])

    return fig


# ---------------------------------------------------------------------------
# 6. HITL STAGING AREA (@st.fragment)
# ---------------------------------------------------------------------------
# Why a fragment: the staging area re-renders every time the human clicks
# Approve/Reject. Without @st.fragment, each click triggers a FULL script
# rerun -- re-fetching yfinance data (even if cached, still overhead) and,
# worse, would re-trigger Claude API calls and re-run the backtest. The
# fragment decorator scopes reruns to just this block, so the human can
# freely interact with the approval controls at zero cost to the rest of
# the pipeline. This is what makes a HITL gate practical rather than
# prohibitively slow/expensive to use on every click.
@st.fragment
def trade_staging_fragment():
    proposal = st.session_state.get("trade_proposal")
    status = st.session_state.get("trade_status", "pending")

    st.subheader("🧑‍⚖️ Human-in-the-Loop Trade Staging")

    if proposal is None:
        st.info("No pending trade proposal. Signal engine has not flagged an actionable setup.")
        return

    st.json(proposal)

    if status == "approved":
        st.success("Trade APPROVED by human reviewer. (Paper/staging only — no live order routed.)")
    elif status == "rejected":
        st.error("Trade REJECTED by human reviewer.")
    else:
        col1, col2 = st.columns(2)
        with col1:
            if st.button("✅ Approve Trade", use_container_width=True):
                # Only this fragment reruns -- no data re-fetch, no new API call.
                st.session_state["trade_status"] = "approved"
                st.rerun(scope="fragment")
        with col2:
            if st.button("❌ Reject Trade", use_container_width=True):
                st.session_state["trade_status"] = "rejected"
                st.rerun(scope="fragment")


# ---------------------------------------------------------------------------
# 7. MAIN APP
# ---------------------------------------------------------------------------
def main():
    st.title("📉 HITL Agentic Mean-Reversion Signal Engine")
    st.caption(
        "Deterministic Bollinger signal → bounded Claude execution agent → "
        "human approval gate. No trade is ever auto-executed."
    )

    # --- Sidebar inputs ---
    with st.sidebar:
        st.header("Configuration")
        api_key = st.text_input("Anthropic API Key", type="password")
        ticker = st.text_input("Ticker", value="NVDA").strip().upper()
        run_clicked = st.button("Run Signal Engine", type="primary", use_container_width=True)

    if "trade_proposal" not in st.session_state:
        st.session_state["trade_proposal"] = None
    if "trade_status" not in st.session_state:
        st.session_state["trade_status"] = "pending"
    if "last_ticker" not in st.session_state:
        st.session_state["last_ticker"] = None

    if not ticker:
        st.warning("Enter a ticker in the sidebar to begin.")
        return

    # Re-run the (cached) data pipeline when the user clicks Run, or on first load.
    should_load = run_clicked or st.session_state["last_ticker"] != ticker
    if not should_load and "price_df" not in st.session_state:
        should_load = True

    if should_load:
        raw_df = fetch_price_history(ticker)
        if raw_df.empty:
            st.error(f"No data returned for '{ticker}'. Check the symbol and try again.")
            return

        signal_df = compute_bollinger_signals(raw_df)
        st.session_state["price_df"] = signal_df
        st.session_state["last_ticker"] = ticker
        # New ticker/run clears any stale trade proposal.
        st.session_state["trade_proposal"] = None
        st.session_state["trade_status"] = "pending"

        # If today's bar is a buy signal, invoke the bounded execution agent.
        latest_row = signal_df.iloc[-1]
        if bool(latest_row["Signal"]):
            if not api_key:
                st.warning(
                    "Buy signal detected, but no Anthropic API key was provided — "
                    "cannot generate an agent proposal."
                )
            else:
                with st.spinner("Signal detected — consulting execution agent..."):
                    proposal = call_claude_agent(api_key, ticker, signal_df)
                if proposal is not None:
                    st.session_state["trade_proposal"] = proposal
                    st.session_state["trade_status"] = "pending"

    df = st.session_state.get("price_df")
    if df is None or df.empty:
        st.info("Click **Run Signal Engine** in the sidebar to load data.")
        return

    # --- Backtest metrics ---
    stats = run_backtest(df)
    m1, m2, m3 = st.columns(3)
    m1.metric("Cumulative Strategy Return", f"{stats['cumulative_return'] * 100:.2f}%")
    m2.metric("Max Drawdown", f"{stats['max_drawdown'] * 100:.2f}%")
    m3.metric("Annualized Sharpe Ratio", f"{stats['sharpe_ratio']:.2f}")

    # --- Chart ---
    fig = render_price_chart(df, ticker)
    st.plotly_chart(fig, use_container_width=True)

    # --- Latest signal status ---
    latest = df.iloc[-1]
    if bool(latest["Signal"]):
        st.warning(
            f"⚠️ Oversold signal active as of {df.index[-1].date()}: "
            f"Close {latest['Close']:.2f} < Lower Band {latest['LowerBand']:.2f}"
        )
    else:
        st.success(f"No active signal as of {df.index[-1].date()}.")

    st.divider()

    # --- HITL staging area (fragment-scoped reruns) ---
    trade_staging_fragment()

    st.caption(f"Data as of {datetime.now().strftime('%Y-%m-%d %H:%M')} · Model: {CLAUDE_MODEL}")


if __name__ == "__main__":
    main()
