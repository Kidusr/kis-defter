"""Report periods, the CSV export and the profit chart."""
import csv
import io
import logging
from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from kis_defter.bot.cards import SHORT_PAYMENT_LABELS
from kis_defter.db.database import local_now, to_local
from kis_defter.db.models import TransactionRecord

TYPE_LABELS = {"INCOME": "ሽያጭ", "EXPENSE": "ወጪ"}
CSV_HEADER = ["ቀን (Date)", "ሰዓት (Time)", "አይነት (Type)", "ዕቃ (Item)", "ዋጋ (Amount, ETB)", "ክፍያ (Payment)",
              "የተባለው (Transcript)"]


def period_range(period: str, today: Optional[datetime] = None) -> Tuple[str, str, str]:
    """
    Start date, end date and Amharic title for 'today', 'week' (the last 7 days) or 'month' (the last 30).
    Both dates are inclusive and in local time.
    """
    today = today or local_now()
    end = today.strftime("%Y-%m-%d")
    if period == "today":
        return end, end, "የዛሬ"
    days, title = (30, "ያለፉት 30 ቀናት") if period == "month" else (7, "ያለፉት 7 ቀናት")
    return (today - timedelta(days=days - 1)).strftime("%Y-%m-%d"), end, title


def transactions_csv(txs: List[TransactionRecord]) -> bytes:
    """CSV in UTF-8 with a byte-order mark, which Excel needs to display Ge'ez text correctly."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    for t in txs:
        when = to_local(t.created_at) if t.created_at else local_now()
        writer.writerow([
            when.strftime("%Y-%m-%d"),
            when.strftime("%H:%M"),
            TYPE_LABELS.get(t.transaction_type, t.transaction_type),
            t.item_description,
            f"{t.amount:.2f}",
            SHORT_PAYMENT_LABELS.get(t.payment_method, t.payment_method),
            t.raw_transcript,
        ])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


INCOME_COLOR = "#257de0"
EXPENSE_COLOR = "#ec4647"
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
PAYMENT_NAMES = {"CASH": "Cash", "TELEBIRR": "telebirr", "CBE_BIRR": "Bank / CBE"}
ETHIOPIC_FONTS = ("Noto Sans Ethiopic", "Abyssinica SIL", "Kefa", "Kefa III", "Nyala")


@lru_cache(maxsize=1)
def _ethiopic_font() -> Optional[str]:
    """Name of an installed font with Ge'ez letters, needed to draw item names; None if there is none."""
    from matplotlib import font_manager

    installed = {f.name for f in font_manager.fontManager.ttflist}
    return next((name for name in ETHIOPIC_FONTS if name in installed), None)


def _etb(value: float) -> str:
    return f"{value:,.0f}"


def _ranked_bars(ax, labels: List[str], values: List[float], title: str, font: Optional[str] = None,
                 slots: int = 5) -> None:
    """Horizontal bars, largest on top, with the value printed at the end of each bar."""
    ax.set_title(title, loc="left", fontsize=10, color=TEXT, fontweight="bold", pad=10)
    if not values:
        ax.text(0, 0.5, "No sales yet", color=MUTED, fontsize=9, transform=ax.transAxes)
        ax.axis("off")
        return
    # A fixed number of slots keeps bar thickness the same in both panels.
    y = [slots - 1 - i for i in range(len(values))]
    ax.barh(y, values, height=0.62, color=INCOME_COLOR, edgecolor="white", linewidth=2)
    ax.set_ylim(-0.6, slots - 0.4)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.5, color=TEXT, **({"fontfamily": font} if font else {}))
    peak = max(values)
    for yi, v in zip(y, values):
        ax.text(v + peak * 0.02, yi, _etb(v), va="center", fontsize=8.5, color=TEXT)
    ax.set_xlim(0, peak * 1.25)
    ax.set_xticks([])
    ax.tick_params(axis="y", length=0)
    for side in ("top", "right", "bottom", "left"):
        ax.spines[side].set_visible(False)


def profit_chart_png(
    days: List[Dict[str, Any]], start: str, end: str, txs: Optional[List[TransactionRecord]] = None
) -> Optional[bytes]:
    """
    A one-page summary as PNG bytes: period totals, daily income above the baseline and expenses below
    it with the net profit line, income by payment method, and the top-selling items.
    Returns None if matplotlib is not installed.
    """
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter
    except ImportError:
        return None

    txs = txs or []
    by_date = {d["date"]: d for d in days}
    first, last = datetime.strptime(start, "%Y-%m-%d"), datetime.strptime(end, "%Y-%m-%d")
    dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    income = [by_date.get(d.strftime("%Y-%m-%d"), {}).get("income", 0.0) for d in dates]
    expense = [by_date.get(d.strftime("%Y-%m-%d"), {}).get("expense", 0.0) for d in dates]
    profit = [i - e for i, e in zip(income, expense)]

    sales = [t for t in txs if t.transaction_type == "INCOME"]
    by_payment = Counter()
    by_item = Counter()
    for t in sales:
        by_payment[PAYMENT_NAMES.get(t.payment_method, t.payment_method)] += t.amount
        by_item[t.item_description.split(" (")[0]] += t.amount
    font = _ethiopic_font()
    top_items = by_item.most_common(5)
    item_labels = [name if font else f"Item {rank}" for rank, (name, _) in enumerate(top_items, 1)]

    # Ethiopic fonts usually have no bold weight; matplotlib warns once per text item otherwise.
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    with plt.rc_context({"font.family": ["DejaVu Sans"] + ([font] if font else [])}):
        return _draw_summary(plt, FuncFormatter, dates, income, expense, profit, txs, by_payment, top_items,
                             item_labels, font, first, last)


def _draw_summary(plt, FuncFormatter, dates, income, expense, profit, txs, by_payment, top_items, item_labels,
                  font, first, last) -> bytes:
    total_income, total_expense = sum(income), sum(expense)
    fig = plt.figure(figsize=(10, 7.4), dpi=160, facecolor="white")
    grid = fig.add_gridspec(2, 2, height_ratios=[1.35, 1], hspace=0.55, wspace=0.45,
                            left=0.11, right=0.97, top=0.74, bottom=0.06)

    fig.text(0.11, 0.95, "Kis Defter", fontsize=17, fontweight="bold", color=TEXT)
    fig.text(0.11, 0.915, f"{first:%d %b} – {last:%d %b %Y}  ·  amounts in birr (ETB)",
             fontsize=10, color=MUTED)
    tiles = [("Income", total_income), ("Expenses", total_expense),
             ("Net profit", total_income - total_expense), ("Entries", float(len(txs)))]
    for i, (label, value) in enumerate(tiles):
        x = 0.11 + i * 0.22
        shown = f"{value:,.0f}" if label != "Net profit" else f"{value:+,.0f}"
        fig.text(x, 0.855, label.upper(), fontsize=8, color=MUTED, fontweight="bold")
        fig.text(x, 0.805, shown, fontsize=19, color=TEXT, fontweight="bold")

    ax = fig.add_subplot(grid[0, :])
    x = list(range(len(dates)))
    short = len(dates) <= 10
    width = 0.62 if short else 0.7
    ax.bar(x, income, width, color=INCOME_COLOR, edgecolor="white", linewidth=2, label="Income", zorder=2)
    ax.bar(x, [-e for e in expense], width, color=EXPENSE_COLOR, edgecolor="white", linewidth=2,
           label="Expenses", zorder=2)
    ax.plot(x, profit, color=TEXT, linewidth=2, marker="o" if short else None, markersize=5,
            markerfacecolor="white", markeredgewidth=2, label="Net profit", zorder=3)
    ax.axhline(0, color=MUTED, linewidth=0.8, zorder=1)
    if any(income) or any(expense):
        best = max(x, key=lambda i: profit[i])
        ax.annotate(f"Best day  {profit[best]:+,.0f}", (best, max(income[best], profit[best])), xytext=(0, 6),
                    textcoords="offset points", ha="center", va="bottom", fontsize=8.5, color=TEXT,
                    fontweight="bold")
        top = max(max(income), max(profit), 1)
        ax.set_ylim(-max(max(expense), top * 0.15) * 1.25, top * 1.35)

    step = 1 if len(dates) <= 10 else max(1, len(dates) // 8)
    ax.set_xticks(x[::step])
    ax.set_xticklabels([d.strftime("%a\n%d %b") if len(dates) <= 10 else d.strftime("%d %b")
                        for d in dates][::step], fontsize=8, color=MUTED)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):,.0f}"))
    ax.tick_params(axis="y", labelsize=8, colors=MUTED, length=0)
    ax.tick_params(axis="x", length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.set_title("Daily income and expenses", loc="left", fontsize=10, color=TEXT, fontweight="bold", pad=10)
    handles, labels = ax.get_legend_handles_labels()
    order = [labels.index(name) for name in ("Income", "Expenses", "Net profit")]
    ax.legend([handles[i] for i in order], [labels[i] for i in order], frameon=False, fontsize=8.5, ncol=3, loc="lower right", bbox_to_anchor=(1, 1.0), borderaxespad=0.3,
              handlelength=1.2, columnspacing=1.4)

    payments = by_payment.most_common()
    _ranked_bars(fig.add_subplot(grid[1, 0]), [p for p, _ in payments], [v for _, v in payments],
                 "Income by payment method")
    _ranked_bars(fig.add_subplot(grid[1, 1]), item_labels, [v for _, v in top_items], "Top-selling items", font)

    out = io.BytesIO()
    fig.savefig(out, format="png", facecolor="white")
    plt.close(fig)
    return out.getvalue()
