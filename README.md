# HITL Agentic Mean-Reversion Signal Engine

A Streamlit dashboard that combines a deterministic Bollinger Band
mean-reversion signal with a Claude 3.5 Sonnet execution agent, gated by a
human-in-the-loop (HITL) approval step. No trade is ever auto-executed.

## Architecture

```
yfinance (2y OHLCV)
      │  @st.cache_data(ttl="1h")
      ▼
Bollinger Bands + oversold Signal (Pandas 3.0, no inplace mutation)
      │
      ├─▶ Vectorized backtest → Cumulative Return / Max Drawdown / Sharpe
      │
      └─▶ If Signal fires on latest bar:
                │
                ▼
          Claude 3.5 Sonnet execution agent
          (bounded to strict JSON: Trade_Action, Proposed_Size,
           Take_Profit_Target, Reasoning)
                │
                ▼
          @st.fragment staging area
          Approve / Reject (human decision required)
```

The agent never originates a trade — it only sizes/reasons about a signal the
quant layer already flagged, and the result sits in a staging area until a
human clicks Approve. The staging area is a `@st.fragment`, so clicking
Approve/Reject reruns only that block, not the data pull or the Claude call.

## Setup

```bash
pip install -r requirements.txt
streamlit run app.py
```

You'll need an [Anthropic API key](https://console.anthropic.com/) — enter it
in the sidebar (`type="password"`, never persisted to disk).

## Usage

1. Enter your Anthropic API key and a ticker (e.g. `AAPL`, `NVDA`) in the sidebar.
2. Click **Run Signal Engine**.
3. Review the backtest metrics and candlestick/Bollinger chart.
4. If the latest bar is oversold (Close < Lower Band), Claude proposes a
   trade in the staging area below the chart — Approve or Reject it.

## Design notes

- **Fragment execution for performance**: in standard Streamlit, interacting
  with *any* widget triggers a full-script rerun, top to bottom — including
  the yfinance pull and, worse, a fresh (billable) Claude API call. The
  approval buttons live inside a function decorated with `@st.fragment`,
  which gives the app finer-grained control over its execution flow: an
  Approve/Reject click reruns *only* that fragment's block. The staging area
  updates instantly while the data pipeline and the rest of the page are left
  completely untouched.
- **Plotly gap removal**: financial markets are closed Saturday and Sunday,
  which leaves ugly blank gaps stretched across every weekend in a naive
  candlestick plot. `fig.update_xaxes(rangebreaks=[dict(bounds=["sat",
  "mon"])])` tells the x-axis to skip those non-trading days entirely, so the
  candlesticks sit flush against each other with no dead space.
- **Strict data mutations (Pandas 3.0)**: the entire pipeline — the 20-day
  SMA, the 20-day rolling standard deviation, the Bollinger Band columns, and
  every `dropna`/`sort_index` call — is written with explicit reassignment
  (`df["col"] = ...`, `df = df.dropna()`). `inplace=True` is never used
  anywhere in the codebase, since inplace mutation is unreliable under
  Pandas 3.0's Copy-on-Write default; explicit reassignment is the only
  pattern guaranteed to behave correctly.
- **Backtest**: vectorized entry/exit state machine (oversold entry, SMA
  crossover exit) built with `.ffill()` over boolean series, then shifted one
  bar to avoid lookahead bias. No Python `for` loops.
- **Caching**: `@st.cache_data(ttl="1h")` keeps yfinance calls off the hot
  path so UI interactions (including Approve/Reject) don't re-trigger network
  I/O.

## Disclaimer

This is a research/educational tool. It does not place real orders and is
not investment advice.
