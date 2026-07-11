const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  LevelFormat, convertInchesToTwip, BorderStyle,
} = require("docx");

const H1 = (num, text) => new Paragraph({
  heading: HeadingLevel.HEADING_1,
  spacing: { before: 360, after: 160 },
  children: [new TextRun({ text: `${num}. ${text}`, bold: true })],
});

const H2 = (num, text) => new Paragraph({
  heading: HeadingLevel.HEADING_2,
  spacing: { before: 280, after: 120 },
  children: [new TextRun({ text: `${num} ${text}`, bold: true })],
});

const P = (text, opts = {}) => new Paragraph({
  spacing: { after: 200, line: 300 },
  children: Array.isArray(text) ? text : [new TextRun(text)],
  ...opts,
});

const BULLET = (children, level = 0) => new Paragraph({
  numbering: { reference: "bullet-list", level },
  spacing: { after: 140, line: 300 },
  children: Array.isArray(children) ? children : [new TextRun(children)],
});

const BOLD = (t) => new TextRun({ text: t, bold: true });
const ITAL = (t) => new TextRun({ text: t, italics: true });
const REG = (t) => new TextRun(t);
const TECHNOTE = (t) => new Paragraph({
  spacing: { after: 200, line: 300 },
  children: [new TextRun({ text: "Technical note: ", bold: true, italics: true }), new TextRun({ text: t, italics: true })],
});

const doc = new Document({
  numbering: {
    config: [
      {
        reference: "bullet-list",
        levels: [
          { level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: convertInchesToTwip(0.35), hanging: convertInchesToTwip(0.2) } } } },
          { level: 1, format: LevelFormat.BULLET, text: "◦", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: convertInchesToTwip(0.7), hanging: convertInchesToTwip(0.2) } } } },
        ],
      },
    ],
  },
  sections: [{
    properties: {
      page: { size: { width: 12240, height: 15840 }, margin: { top: 1440, bottom: 1440, left: 1440, right: 1440 } },
    },
    children: [

      new Paragraph({
        spacing: { after: 80 },
        children: [new TextRun({ text: "Human-in-the-Loop (HITL) Agentic Mean-Reversion Signal Engine", bold: true, size: 32 })],
      }),
      new Paragraph({
        spacing: { after: 200 },
        children: [new TextRun({ text: "Project Guide: The Problem and the Approach", size: 26 })],
      }),
      new Paragraph({
        border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: "999999", space: 8 } },
        spacing: { after: 240 },
        children: [new TextRun({
          text: "A walkthrough of the design decisions behind this project, written for a hiring audience with finance expertise but not necessarily a coding background.",
          italics: true,
        })],
      }),

      // 1. Executive Summary
      H1("1", "Executive Summary"),
      P("Every discretionary or systematic trader eventually runs into the same two problems in tension with each other. First, how do you detect, without emotion or guesswork, when a stock has moved statistically far enough away from its recent trend that a reversion back toward the mean is a reasonable bet? Second, once a large language model is capable enough to reason usefully about that signal, how do you use it without simply handing it the trading account?"),
      P("This project builds a working tool that answers both questions together. A deterministic, rules-based signal engine watches a stock's price relative to its own 20-day Bollinger Bands and flags statistically oversold conditions with no ambiguity and no model involved. Only after that signal has already fired is Claude 3.5 Sonnet brought in — not to decide whether to trade, but to size and reason about a decision the quantitative layer already made, constrained to a fixed JSON output. And even then, nothing is executed until a human reviewer explicitly approves it in a staging area."),
      P("The result is not just a signal generator, and not just an AI demo — it's a worked example of how to place a capable but non-deterministic model inside a financial workflow without giving up control over real capital. That control architecture is the harder and more important engineering problem, and it's the one this project is really built to showcase."),

      // 2. The Problem
      H1("2", "The Problem"),
      P("The project addresses two distinct problems that are often blurred together in less careful “AI trading bot” projects:"),

      H2("2.1", "The Signal Problem"),
      P("Identify, for a single equity, when the price has moved far enough below its own recent average — relative to its own recent volatility — that a reversion back toward the mean is statistically notable. The signal has to be objective and repeatable: the same price history should always produce the same signal, with no discretion or vibes involved."),

      H2("2.2", "The AI Control Problem"),
      P("A large language model is a genuinely useful tool for reasoning about ambiguous, qualitative context around a trade — how severe is this break, what's a sensible position size, where's a reasonable take-profit. But it is also non-deterministic, occasionally wrong with total confidence, and not something any responsible desk would let originate or execute trades unsupervised."),
      P("The harder problem this project is really built to solve is: how do you get the benefit of that reasoning — without ever letting the model be the thing that pulls the trigger? That requires three separate design choices working together: the model is only ever invoked after a deterministic signal already fired (it can't originate a trade idea from nothing), its output is constrained to a strict, narrow JSON schema (it can't take an open-ended action), and its proposal sits in a staging area until a human explicitly approves it (it can't execute anything on its own). Remove any one of those three and the safety property breaks."),

      // 3. The Approach
      H1("3", "The Approach, Step by Step"),

      H2("3.1", "Data Acquisition"),
      P("The engine pulls two years of daily OHLCV (open/high/low/close/volume) price history for a user-selected ticker from Yahoo Finance via the yfinance library, using adjusted prices so stock splits and dividends don't distort the calculations."),
      TECHNOTE("The fetch is wrapped in Streamlit's data cache with a one-hour time-to-live. This means the (comparatively slow) network call to Yahoo Finance only actually happens once per hour per ticker — every other interaction with the dashboard in that window reuses the already-downloaded data instead of re-fetching it."),

      H2("3.2", "Turning Prices into a Signal"),
      P("For each trading day, the engine computes a 20-day simple moving average (SMA) of the closing price and the 20-day rolling standard deviation — a measure of how much the price has been swinging recently. The Upper and Lower Bollinger Bands are then set at two standard deviations above and below that moving average."),
      P("In plain terms: the bands widen when the stock has been volatile and narrow when it's been calm, so a move outside them means something statistically unusual just happened, not just an arbitrary dollar-amount move. The signal itself is a simple boolean check: is today's closing price below the Lower Band? If yes, the stock is flagged as oversold — a candidate for a mean-reversion bounce."),

      H2("3.3", "The Execution Agent"),
      P("When — and only when — the signal above fires on the most recent trading day, the engine constructs a prompt containing the last five days of price and band data and sends it to Claude 3.5 Sonnet. The model is explicitly instructed that a quantitative signal has already fired; its job is not to second-guess whether to trade, but to judge how severe this particular band break is and propose a bounded, conservative response."),
      P("The model is required to answer with nothing but a strict JSON object containing exactly four fields:"),
      BULLET([BOLD("Trade_Action"), REG(" — Buy or Hold.")]),
      BULLET([BOLD("Proposed_Size"), REG(" — a specific, human-readable position size (e.g. “100 shares”).")]),
      BULLET([BOLD("Take_Profit_Target"), REG(" — a specific numeric exit price.")]),
      BULLET([BOLD("Reasoning"), REG(" — one to two sentences justifying the call.")]),
      P("Constraining the output to this shape — rather than letting the model respond in free-form prose — is itself a safety decision: a fixed schema is easy to validate, easy to display, and impossible for the model to use to smuggle in an instruction to do something outside its remit."),

      H2("3.4", "Why the Agent Can't Be Trusted to Act Alone"),
      P("Even with a narrow schema, an LLM call is still a probabilistic process: the same input can occasionally produce a different or malformed output, and the model has no actual accountability for the capital at risk. Treating its JSON output as an instruction to be executed automatically would reintroduce exactly the kind of ungoverned risk the rest of the architecture is designed to avoid."),

      H2("3.5", "The Fix: The Human Approval Gate"),
      P("Claude's proposal is written to a staging area, not to an order ticket. A human reviewer sees the full JSON — action, size, target, and reasoning — and must explicitly click “Approve Trade” before it is treated as accepted, or “Reject Trade” to discard it. Nothing is ever auto-executed; the model proposes, a person disposes."),
      TECHNOTE("This staging area is built as a Streamlit fragment rather than a normal page section. In standard Streamlit, interacting with any widget — a button, a slider, a dropdown — triggers a full-script rerun, top to bottom; on this page that would mean every single Approve/Reject click re-fetching market data and, worse, firing a brand-new (billable) call to the Claude API. The new @st.fragment decorator gives the app finer control over its execution flow: scoping the staging area to a fragment means a reviewer's click reruns only that small block, so the staging area updates instantly while the rest of the application — the data pipeline, the chart, the agent call — remains completely unchanged. That's what makes a genuine human-approval gate cheap enough to use on every single signal, rather than a control that looks good on paper but is too slow or expensive to actually enforce in practice."),

      H2("3.6", "The Benchmark: Historical Backtest"),
      P("Independent of any single day's live signal, the engine also runs a vectorized backtest of the underlying Bollinger strategy across the full two-year history: go long the day after an oversold signal fires, hold until price closes back above the 20-day SMA (the mean-reversion exit), then repeat. From the resulting day-by-day return series, the dashboard reports three standard performance metrics — cumulative return, maximum drawdown, and annualized Sharpe ratio (assuming a 0% risk-free rate and 252 trading days per year) — so the signal's historical track record on that specific ticker is visible before anyone acts on today's proposal."),
      TECHNOTE("The backtest is built without any explicit loop over trading days. Entry and exit conditions are combined into a single state series, forward-filled between signal changes, and then shifted forward by one trading day before being multiplied against daily returns — so a decision is only ever applied using information that would genuinely have been available at the time, avoiding lookahead bias."),

      H2("3.7", "Visualization: Removing Weekend Gaps"),
      P("The price history is rendered as a candlestick chart in Plotly, overlaid with the 20-day SMA and the Upper and Lower Bollinger Bands, so a reviewer can see at a glance exactly how far the latest close sits outside the bands. Financial markets are closed every Saturday and Sunday, and a naive time-axis plot renders that as a visible blank gap stretched across every single weekend in the two-year window — a purely cosmetic artifact of the calendar that clutters the chart and makes the trading history harder to read at a glance."),
      TECHNOTE("The fix is a single line: fig.update_xaxes(rangebreaks=[dict(bounds=[\"sat\", \"mon\"])]) tells Plotly's x-axis to treat Saturday-to-Monday as a bound to skip over entirely, rather than a span of time to render. The candlesticks sit flush against one another with no dead space, exactly as they would on a professional trading terminal."),

      // 4. Engineering Challenges
      H1("4", "Engineering Challenges Solved in Production"),
      P("Getting the math and the model right is only part of the job. A few real-world issues came up in building this as a working, interactive tool rather than a one-off notebook analysis:"),
      BULLET([BOLD("Pandas 3.0 Copy-on-Write compliance: "), REG("Pandas 3.0 changed how in-place mutation behaves under the hood, and code written the old way can silently misbehave. The entire data pipeline in this project — the 20-day SMA, the 20-day rolling standard deviation, the Bollinger Band columns, and every "), new TextRun({ text: "dropna", font: "Consolas" }), REG("/"), new TextRun({ text: "sort_index", font: "Consolas" }), REG(" call — is written with explicit reassignment (for example, "), new TextRun({ text: "df = df.dropna()", font: "Consolas" }), REG(" or "), new TextRun({ text: "df[\"col\"] = ...", font: "Consolas" }), REG("). "), new TextRun({ text: "inplace=True", font: "Consolas" }), REG(" is never used anywhere in the codebase — explicit reassignment is the only pattern guaranteed to behave predictably under the new Copy-on-Write engine.")]),
      BULLET([BOLD("Cost- and latency-aware AI invocation: "), REG("The Claude API is only ever called when a signal has genuinely fired on the latest bar — not on every page load or every ticker typed — and the human-approval fragment described in 3.5 prevents review clicks from triggering additional, unnecessary calls.")]),
      BULLET([BOLD("Defensive parsing of model output: "), REG("Even with an explicit instruction to return only JSON, models occasionally wrap output in markdown code fences or add stray text. The parsing layer strips those defensively and surfaces a clear error — including the raw response — rather than silently crashing or fabricating a fallback trade proposal.")]),
      BULLET([BOLD("MultiIndex column handling: "), REG("Depending on the installed version of yfinance, downloaded data can come back with a flat or a multi-level column structure. The data-loading function detects and flattens this defensively so the rest of the pipeline can assume a consistent shape.")]),
      BULLET([BOLD("Avoiding lookahead bias in the backtest: "), REG("as described in 3.6, positions are shifted forward one trading day before being applied, so the reported performance reflects decisions that could actually have been made in real time, not one contaminated by hindsight.")]),

      // 5. Key Findings
      H1("5", "Key Findings"),
      P("Because the signal, the backtest, and the agent are all driven by whichever ticker and date range a user selects live in the dashboard, this project intentionally does not hard-code a single historical result the way a fixed research study would — the whole point of the tool is that the three headline metrics (cumulative return, max drawdown, Sharpe ratio) and the chart update the moment a different ticker is entered. That said, a few behavioral patterns are worth flagging as things to look for when demonstrating the tool:"),
      BULLET([BOLD("Signal frequency vs. quality trade-off: "), REG("a 2-standard-deviation band is a fairly wide threshold, so oversold signals on a liquid large-cap name are relatively rare — which is by design. A strategy that fires constantly on a mean-reversion premise is usually mis-calibrated.")]),
      BULLET([BOLD("Regime sensitivity: "), REG("Bollinger mean-reversion strategies tend to perform best in range-bound or choppy markets and can produce a string of losing trades in a sustained, strongly trending decline, where “oversold” keeps getting more oversold rather than reverting. This is a well-documented property of the strategy family, not a bug in this implementation — and it's exactly the kind of context Claude's severity assessment is meant to help a human reviewer weigh before approving a trade.")]),
      BULLET([BOLD("The approval gate changes behavior, not just optics: "), REG("because every signal routes through the staging area, a reviewer can, and should, reject proposals that arrive during an environment the backtest metrics themselves signal as unfavorable (e.g. a live max drawdown that is already deep) — the human is meant to bring exactly that judgment to bear.")]),

      // 6. Limitations
      H1("6", "Limitations & Future Enhancements"),
      P("A few known limitations point to natural next iterations of this project:"),
      BULLET([BOLD("Single-name, single-position view: "), REG("the engine evaluates one ticker in isolation and doesn't account for portfolio-level exposure, correlation with other holdings, or overall risk budget.")]),
      BULLET([BOLD("No transaction costs or slippage: "), REG("the backtest currently assumes frictionless execution at the closing price; modeling commissions and slippage would lower reported returns to a more realistic level.")]),
      BULLET([BOLD("Simplistic exit rule: "), REG("the SMA-crossover exit doesn't account for a time-based stop or a volatility-adjusted target, both of which are common refinements in production mean-reversion systems.")]),
      BULLET([BOLD("The agent's own track record isn't back-tested: "), REG("Claude's proposed sizing and take-profit targets are not yet checked against how those specific historical proposals would have performed — a natural extension would be logging every proposal and its human decision to build that track record over time.")]),
      BULLET([BOLD("No persistent trade log: "), REG("approved and rejected proposals currently live only in the browser session's memory; a production version would write every decision to a durable audit log.")]),
      BULLET([BOLD("Delayed, free-tier market data: "), REG("Yahoo Finance data is not suitable for real-time execution and is used here strictly for signal research and demonstration.")]),

      // 7. Conclusion
      H1("7", "Conclusion"),
      P("This project was built to demonstrate two things that are usually shown separately: a rigorously constructed, statistically grounded trading signal, and a disciplined architecture for putting a capable AI model to work inside a financial decision loop without ever letting it act unsupervised. The signal fires deterministically. The agent reasons only when invited to, inside a fixed schema. And a human approves or rejects every single proposal before it means anything. That combination — quantitative rigor paired with genuine AI safety engineering — is the skill set this project was designed to showcase."),
    ],
  }],
});

Packer.toBuffer(doc).then((buf) => {
  require("fs").writeFileSync("Project_Guide_HITL_Engine.docx", buf);
  console.log("done");
});
