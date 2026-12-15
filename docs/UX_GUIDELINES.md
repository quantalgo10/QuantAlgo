# QuantAlgo UI/UX Guidelines

This document outlines the design system, component standards, and page specifications for the QuantAlgo trading terminal. These guidelines ensure consistency, readability, and a professional "Neo-FinTech" aesthetic across the application.

## 1. Design System ("Neo-FinTech")

### 1.1 Color Palette
The application uses a dark mode-first palette with high-contrast semantic colors for trading actions.

| Semantic | Color | Tailwind Class | Hex | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **Background** | Deep Navy/Black | `bg-dark-bg` | `#0B0E14` | Main app background |
| **Surface** | Dark Blue-Grey | `bg-dark-card` | `#151924` | Cards, panels, headers |
| **Border** | Muted Blue-Grey | `border-dark-border` | `#2A2F3E` | Dividers, panel borders |
| **Primary** | Electric Violet | `text-primary` | `#8B5CF6` | Brand accents, active tabs |
| **Profit/Buy** | Neon Green | `text-profit` | `#10B981` | Positive P&L, Buy orders, Up trends |
| **Loss/Sell** | Bright Red | `text-loss` | `#EF4444` | Negative P&L, Sell orders, Down trends |
| **Warning** | Amber/Orange | `text-warning` | `#F59E0B` | Pending, Throttled, Alerts |
| **Info** | Sky Blue | `text-info` | `#3B82F6` | Neutral stats, Balance, OI |
| **Muted** | Slate Grey | `text-dark-muted` | `#94A3B8` | Labels, secondary text |

### 1.2 Typography
*   **Headings & Labels**: Sans-serif (Inter/System UI) for readability.
*   **Data & Numbers**: Monospace (`font-mono`) for all financial data (Price, P&L, Qty, Time).
    *   *Why?* Ensures character alignment in tables and rapid scanning of changing digits.

### 1.3 Layout Principles
*   **Glassmorphism**: Use `bg-dark-surface/30 backdrop-blur-md` for sticky headers and overlays.
*   **Density**: High information density is preferred over whitespace, but grouped logically.
*   **Feedback**: Interactive elements (buttons, rows) should have subtle hover states (`hover:bg-white/5`).

---

## 2. Component Standards

### 2.1 Session Summary Strip
A persistent horizontal strip found on `Dashboard`, `LiveTrade`, and `PaperTrade`.
*   **Purpose**: "At-a-glance" heartbeat of the trading session.
*   **Content**:
    1.  **Session P&L**: Large, color-coded (Green/Red).
    2.  **Win/Loss**: Count and Win% (e.g., "3W / 1L (75%)").
    3.  **Funds**: Current available balance.
    4.  **Activity**: Active Orders / Open Positions count.
*   **Style**: `grid-cols-4`, separated by vertical dividers (`border-l`).

### 2.2 Unified Control Bar
A standardized toolbar for controlling the trading engine.
*   **Location**: Top-right of the page header.
*   **Elements**:
    1.  **Start/Stop**: Primary action button.
        *   *Active*: Red/Warning style ("Stop Trading", "Pause").
        *   *Inactive*: Green/Primary style ("Start Trading", "Resume").
    2.  **Refresh**: Secondary ghost button (`RefreshCw` icon).
    3.  **Reset**: Destructive ghost button (Paper Trade only).
*   **Status Indicator**: A pulsing dot ("Live Pulse") next to the page title when the engine is running.

### 2.3 Data Tables
Standardized table styling for Orders, Positions, and Option Chain.
*   **Headers**: Sticky top (`sticky top-0`), darker background (`bg-dark-card`), uppercase labels (`text-xs tracking-wider`).
*   **Rows**: Compact height, subtle hover effect.
*   **Columns**:
    *   *Text (Symbol, Side)*: Left-aligned.
    *   *Numeric (Price, Qty, P&L)*: **Right-aligned** and **Monospace**.
    *   *Status*: Color-coded badges or text.
*   **Explainability**: "Recent Orders" tables MUST include a **Reason** column (e.g., "Signal", "SL Hit", "Square-off").

---

## 3. Page Specifications

### 3.1 Dashboard (`/dashboard`)
*   **Primary Question**: "What is the market doing right now?"
*   **Layout**:
    *   **Left Sidebar**: Contract Info (FUT/CE/PE) + Strategy Indicators (RSI, MACD, EMA).
    *   **Main Area**: Large Candlestick Chart.
    *   **Header**: Mini Session Summary + Market Data (LTP, Vol, OI) + Chart Controls.
*   **Key Features**: Audio Alerts toggle, Data Source indicator (Live/Poll), Interval selector.

### 3.2 Live Trade (`/live-trade`)
*   **Primary Question**: "What is my real money status?"
*   **Layout**:
    *   **Header**: Title + Live Pulse + Unified Control Bar.
    *   **Top Strip**: Full Session Summary (P&L, Funds, Risk Limits).
    *   **Body**:
        *   *Live Positions*: Active holdings table.
        *   *Live Order Book*: Execution history with "Reason".
        *   *System Health*: Mini-cards for CPU, Latency, TPS.

### 3.3 Paper Trade (`/paper-trade`)
*   **Primary Question**: "How is the strategy performing in simulation?"
*   **Layout**: Identical to Live Trade for consistency.
*   **Differences**:
    *   "Reset Account" button available in Control Bar.
    *   No "System Health" section (focus is on strategy logic, not infra).

---

## 4. Future Improvements (Roadmap)
*   **Mobile Optimization**: Collapsible sidebars and stacked summary strips for < 768px screens.
*   **Notifications**: Toast notifications for every order execution with "Reason".
*   **Advanced Filtering**: Date range and Symbol filters for Order Book.
