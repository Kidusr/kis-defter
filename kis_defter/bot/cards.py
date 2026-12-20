"""
Text and inline keyboards for every message the bot sends.

A keyboard is a list of button rows; each button is {"text": ..., "callback_data": ...}. The Telegram
runner turns these into InlineKeyboardMarkup, which keeps this module free of Telegram imports.
"""
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from kis_defter.bot.ethiopian_date import format_amharic_date_only, format_amharic_datetime
from kis_defter.db.database import local_now, to_local
from kis_defter.db.models import DailySummaryRecord, TransactionRecord

Keyboard = List[List[Dict[str, str]]]

RULE = "──────────────────────────"
PAYMENT_LABELS = {"CASH": "ጥሬ ገንዘብ (Cash)", "TELEBIRR": "ቴሌብር (telebirr)", "CBE_BIRR": "ባንክ / ሲቢኢ (CBE)"}
SHORT_PAYMENT_LABELS = {"CASH": "ጥሬ ገንዘብ", "TELEBIRR": "ቴሌብር", "CBE_BIRR": "ባንክ / CBE"}
TELEGRAM_CALLBACK_LIMIT = 64  # bytes allowed in a button's callback_data

HELP_TEXT = (
    "🎙️ ኪስ ደብተር እንዴት ይሰራል\n\n"
    "አጭር የድምፅ መልእክት ወይም ጽሁፍ ይላኩ፡\n"
    "• ሽያጭ፡ \"ሁለት ኬክ በ800 ብር በቴሌብር ሸጥኩ\"\n"
    "• ወጪ፡ \"ማሸጊያ በ350 ብር በካሽ ገዛሁ\"\n"
    "• ዱቤ፡ \"አበበ 500 ብር ዱቤ ወሰደ\" · \"አበበ 300 ብር መለሰ\"\n"
    "• የቴሌብር ወይም የባንክ SMS ወደዚህ forward ያድርጉ፣ በራሱ ይመዘገባል።\n\n"
    "ትዕዛዞች፡ /today /week /month /debts /undo /export\n"
    "በየቀኑ ምሽት 2:00 (8:00 PM) የዕለቱ ሂሳብ ይላክልዎታል።"
)

NOT_UNDERSTOOD = (
    "⚠️ መልእክትዎ ደርሶናል ነገር ግን የዋጋውን መጠን በግልጽ አልተረዳሁትም።\n\n"
    "🎙️ የተሰማው፡ \"{heard}\"\n\n"
    "💡 እባክዎ እንደዚህ ብለው ይናገሩ፡\n"
    "• \"ሁለት ኬክ በ800 ብር በቴሌብር ተሸጠ\"\n"
    "• \"ማሸጊያ በ350 ብር በካሽ ገዛሁ\"\n"
    "• \"አበበ 500 ብር ዱቤ ወሰደ\""
)
PROCESSING_FAILED = "⚠️ ይቅርታ፣ የድምፅ መልእክቱን ማስኬድ አልተቻለም። እባክዎ እንደገና ይሞክሩ ወይም በጽሁፍ ይላኩ።"
EDIT_PROMPT = ("✏️ ግብይት #{tx_id}፡ ትክክለኛውን በድምፅ ወይም በጽሁፍ ይላኩ።\n"
               "የሚቀየረውን ብቻ ይበሉ፤ ለምሳሌ \"900 ብር\"፣ \"በቴሌብር\" ወይም \"ሶስት ዳቦ\"።")
EDIT_NOT_UNDERSTOOD = "⚠️ ምን እንደሚስተካከል አልገባኝም። ለምሳሌ፡ \"900 ብር\" ወይም \"በቴሌብር\" ይበሉ።"
TRANSACTION_NOT_FOUND = "⚠️ ግብይቱ አልተገኘም ወይም ተሰርዟል።"
NOTHING_TO_UNDO = "ምንም የሚሰረዝ ግብይት የለም።"
NO_RECENT_TRANSACTIONS = "ባለፉት 30 ቀናት ምንም የተመዘገበ ግብይት የለም።"


def birr(value: float, unit: str = "ብር") -> str:
    value = float(value)
    return f"{value:,.0f} {unit}" if value.is_integer() else f"{value:,.2f} {unit}"


def fits_callback(data: str) -> bool:
    return len(data.encode("utf-8")) <= TELEGRAM_CALLBACK_LIMIT


def _days_since(local_timestamp: str) -> int:
    return (local_now() - datetime.strptime(local_timestamp[:19], "%Y-%m-%d %H:%M:%S")).days


# Transactions

def format_receipt_card(
    tx: TransactionRecord,
    date_label: Optional[str] = None,
    uncertain: bool = False,
    header: Optional[str] = None,
) -> Tuple[str, Keyboard]:
    """Receipt for a logged entry. With `uncertain`, it asks whether the entry was a sale or an expense."""
    when = date_label or format_amharic_datetime(to_local(tx.created_at) if tx.created_at else local_now())
    title = header or ("✅ ሽያጭ ተመዝግቧል!" if tx.transaction_type == "INCOME" else "✅ ወጪ ተመዝግቧል!")
    if uncertain:
        title += "\n❓ ሽያጭ ነው ወይስ ወጪ? ከታች ይምረጡ።"
    unit = next((code for code in ("USD", "EUR") if tx.item_description.endswith(f"[{code}]")), "ብር")

    text = "\n".join([
        title,
        RULE,
        f"📦 ዕቃ: {tx.item_description}",
        f"💰 ዋጋ: {birr(tx.amount, unit)}",
        f"📱 ክፍያ: {PAYMENT_LABELS.get(tx.payment_method, PAYMENT_LABELS['CASH'])}",
        f"📅 ቀን: {when}",
        RULE,
    ])
    keyboard = [[{"text": "✏️ አርም / Edit", "callback_data": f"edit_{tx.id}"},
                 {"text": "❌ ሰርዝ / Undo", "callback_data": f"undo_{tx.id}"}]]
    if uncertain:
        keyboard.append([{"text": "🟢 ሽያጭ ነው", "callback_data": f"type_{tx.id}_INCOME"},
                         {"text": "🔴 ወጪ ነው", "callback_data": f"type_{tx.id}_EXPENSE"}])
    return text, keyboard


def format_undone(tx: TransactionRecord) -> str:
    return f"❌ ተሰርዟል፡ {tx.item_description} · {birr(tx.amount)}"


# Daily and period reports

def format_nightly_closing_report(
    summary: DailySummaryRecord,
    expense_breakdown: Optional[List[Dict[str, Any]]] = None,
    growth_pct: Optional[float] = None,
    date_label: Optional[str] = None,
) -> Tuple[str, Keyboard]:
    """The end-of-day summary: income by payment method, expenses, profit and the change from last time."""
    day = date_label or format_amharic_date_only(datetime.strptime(summary.summary_date, "%Y-%m-%d"))

    lines = [
        f"📊 የዛሬው የሂሳብ መዝገብ ({day})",
        RULE,
        f"🟢 ጠቅላላ ገቢ:       {birr(summary.total_income)}",
        f"    • ቴሌብር (telebirr):  {birr(summary.telebirr_total)}",
        f"    • ጥሬ ገንዘብ (Cash):   {birr(summary.cash_total)}",
    ]
    if summary.cbe_birr_total > 0:
        lines.append(f"    • ባንክ / ሲቢኢ:       {birr(summary.cbe_birr_total)}")
    lines += ["", f"🔴 ጠቅላላ ወጪ:       {birr(summary.total_expense)}"]
    for expense in expense_breakdown or []:
        lines.append(f"    • {expense['item']:16}: {birr(expense['amount'])}")

    sign = "+" if summary.net_profit >= 0 else "-"
    lines += [RULE, f"💎 የተጣራ ትርፍ:     {sign}{birr(abs(summary.net_profit))}", ""]
    if growth_pct is not None and growth_pct > 0:
        lines.append(f"💡 ማስታወሻ: የዛሬ ትርፍዎ ከትላንትናው በ {growth_pct:.0f}% ጨምሯል!")
    elif growth_pct is not None and growth_pct < 0:
        lines.append(f"💡 ማስታወሻ: የዛሬ ትርፍዎ ከትላንትናው በ {abs(growth_pct):.0f}% ቀንሷል።")
    else:
        lines.append("💡 ማስታወሻ: የዛሬ ሂሳብዎ በተሳካ ሁኔታ ተጠቃሏል!")

    keyboard = [[{"text": "📄 የሳምንቱ ዝርዝር (Excel + ግራፍ)", "callback_data": "report_week"}]]
    return "\n".join(lines), keyboard


def format_period_report(title: str, txs: List[TransactionRecord], days: List[Dict[str, Any]]) -> str:
    """Totals for a period, income by payment method, the best day and the top-selling items."""
    if not txs:
        return f"📊 {title} ሪፖርት\n{RULE}\nምንም የተመዘገበ ግብይት የለም።"

    sales = [t for t in txs if t.transaction_type == "INCOME"]
    income = sum(t.amount for t in sales)
    expense = sum(t.amount for t in txs if t.transaction_type == "EXPENSE")
    profit = income - expense
    by_payment: Counter = Counter()
    by_item: Counter = Counter()
    for t in sales:
        by_payment[t.payment_method] += t.amount
        by_item[t.item_description.split(" (")[0]] += t.amount  # "ኬክ (2)" and "ኬክ (3)" count as one item

    lines = [
        f"📊 {title} ሪፖርት",
        RULE,
        f"🟢 ጠቅላላ ገቢ:   {birr(income)}",
        *[f"    • {SHORT_PAYMENT_LABELS.get(k, k)}: {birr(v)}" for k, v in by_payment.most_common()],
        f"🔴 ጠቅላላ ወጪ:   {birr(expense)}",
        RULE,
        f"💎 የተጣራ ትርፍ:  {'+' if profit >= 0 else '-'}{birr(abs(profit))}",
        f"🧾 ግብይቶች:     {len(txs)}",
    ]
    if len(days) > 1:
        best = max(days, key=lambda d: d["profit"])
        best_day = format_amharic_date_only(datetime.strptime(best["date"], "%Y-%m-%d"))
        lines.append(f"🏆 ምርጥ ቀን:    {best_day} ({birr(best['profit'])} ትርፍ)")
    if by_item:
        lines += ["", "🔝 ብዙ የተሸጡ:"]
        lines += [f"    {rank}. {name}: {birr(v)}" for rank, (name, v) in enumerate(by_item.most_common(3), 1)]
    return "\n".join(lines)


# Credit (ዱቤ)

def format_debt_entry(customer: str, amount: float, balance: float, entry_id: int) -> Tuple[str, Keyboard]:
    """Confirmation after credit was taken (amount > 0) or repaid (amount < 0)."""
    action = "ከፈለ (ተመለሰ)" if amount < 0 else "በዱቤ ወሰደ"
    lines = ["📒 ዱቤ ተመዝግቧል", RULE, f"👤 {customer} {birr(abs(amount))} {action}",
             f"💰 ቀሪ እዳ: {birr(max(balance, 0))}"]
    if balance <= 0.005:
        lines.append("✅ ሙሉ በሙሉ ተከፍሏል!")
    keyboard = [[{"text": "❌ ሰርዝ / Undo", "callback_data": f"undodebt_{entry_id}"},
                 {"text": "📒 ሁሉም ዱቤዎች", "callback_data": "debts"}]]
    return "\n".join(lines), keyboard


def format_debts(debts: List[Dict[str, Any]]) -> Tuple[str, Keyboard]:
    """Everyone who owes money, with one button per customer that opens their history."""
    if not debts:
        return f"📒 የዱቤ መዝገብ\n{RULE}\nማንም ዱቤ የለበትም። 🎉", []

    lines = ["📒 የዱቤ መዝገብ", RULE]
    keyboard: Keyboard = []
    for d in debts:
        age = _days_since(d["last_activity"]) if d.get("last_activity") else 0
        lines.append(f"👤 {d['customer']}: {birr(d['balance'])}" + (f"  ({age} ቀን)" if age >= 1 else ""))
        data = f"dview_{d['customer']}"
        if len(keyboard) < 20 and fits_callback(data):
            keyboard.append([{"text": f"👤 {d['customer']} · {birr(d['balance'])}", "callback_data": data}])
    lines += [RULE, f"💰 ጠቅላላ ያልተከፈለ: {birr(sum(d['balance'] for d in debts))}"]
    return "\n".join(lines), keyboard


def format_debt_detail(customer: str, balance: float, history: List[Dict[str, Any]]) -> Tuple[str, Keyboard]:
    """One customer's recent credit entries and a button to mark the balance as paid."""
    lines = [f"👤 {customer}", RULE]
    for entry in history:
        action = "➕ ወሰደ" if entry["amount"] > 0 else "➖ ከፈለ"
        lines.append(f"{entry['at'][5:16]}  {action} {birr(abs(entry['amount']))}")
    lines += [RULE, f"💰 ቀሪ እዳ: {birr(max(balance, 0))}"]

    keyboard: Keyboard = []
    data = f"dpay_{customer}"
    if balance > 0.005 and fits_callback(data):
        keyboard.append([{"text": f"✅ ሙሉ በሙሉ ከፍሏል ({birr(balance)})", "callback_data": data}])
    return "\n".join(lines), keyboard


def format_debt_summary(debts: List[Dict[str, Any]], overdue_days: int = 7) -> str:
    """Short credit section appended to the nightly report; empty when nobody owes anything."""
    if not debts:
        return ""
    total = sum(d["balance"] for d in debts)
    lines = [f"📒 ዱቤ: {len(debts)} ሰዎች · {birr(total)} ያልተከፈለ"]
    overdue = [d for d in debts if d.get("last_activity") and _days_since(d["last_activity"]) >= overdue_days]
    for d in overdue[:5]:
        lines.append(f"    ⏰ {d['customer']}: {birr(d['balance'])} (ከ{overdue_days} ቀን በላይ)")
    return "\n".join(lines)
