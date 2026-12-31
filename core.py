"""Shared persistence and business logic for AI Tool's desktop and web clients."""
from __future__ import annotations

import csv
import io
import ipaddress
import json
import math
import os
import sqlite3
import ssl
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
from urllib.error import HTTPError


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def money(value):
    try:
        result = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not result.is_finite() or abs(result) > Decimal("1000000000"):
            raise ValueError("Amount is outside the supported range.")
        return result
    except (InvalidOperation, TypeError):
        raise ValueError("Enter a valid monetary amount.") from None


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError("Enter a valid number.") from None
    if not math.isfinite(result) or abs(result) > 1e12:
        raise ValueError("Number is outside the supported range.")
    return result


def required(value, label):
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"{label} is required.")
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def local_health(url):
    """Exactly one bounded HTTP request, only to an explicit loopback address."""
    url = required(url, "Local test URL")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
        raise ValueError("Use an HTTP(S) URL without credentials.")
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
        port = parsed.port
    except ValueError:
        raise ValueError("Use a literal loopback address, e.g. http://127.0.0.1:8080/.") from None
    if not address.is_loopback or port is None:
        raise ValueError("Testing is limited to an explicit loopback IP and port.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))
    started = time.monotonic()
    try:
        with opener.open(Request(url, headers={"User-Agent": "AI-Tool-Health/1.0"}, method="HEAD"), timeout=3) as response:
            status = response.status
    except HTTPError as exc:
        status = exc.code
        exc.close()
    except OSError as exc:
        return {"url": url, "available": False, "error": str(exc), "latency_ms": round((time.monotonic()-started)*1000)}
    return {"url": url, "status": status, "available": 200 <= status < 400, "latency_ms": round((time.monotonic()-started)*1000)}


class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("AI_TOOL_DB", Path(__file__).parent / "data" / "workspace.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                    title TEXT NOT NULL, payload TEXT NOT NULL, linked_id INTEGER,
                    created_at TEXT NOT NULL, FOREIGN KEY(linked_id) REFERENCES entries(id)
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            conn.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def save(self, kind, title, payload, linked_id=None):
        title = required(title, "Title")
        if linked_id not in (None, ""):
            try:
                linked_id = int(linked_id)
            except ValueError:
                raise ValueError("Linked record ID must be an integer.") from None
            if not self.get(linked_id):
                raise ValueError("Linked record does not exist.")
        else:
            linked_id = None
        with self.connect() as conn:
            cursor = conn.execute("INSERT INTO entries(kind,title,payload,linked_id,created_at) VALUES(?,?,?,?,?)", (kind, title, json.dumps(payload, allow_nan=False), linked_id, now()))
            return cursor.lastrowid

    @staticmethod
    def decode(row):
        if row is None:
            return None
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        return result

    def get(self, record_id):
        with self.connect() as conn:
            return self.decode(conn.execute("SELECT * FROM entries WHERE id=?", (record_id,)).fetchone())

    def list(self, kind=None):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM entries WHERE kind=? ORDER BY id DESC", (kind,)) if kind else conn.execute("SELECT * FROM entries ORDER BY id DESC")
            return [self.decode(row) for row in rows]

    def setting(self, key, value=None):
        with self.connect() as conn:
            if value is not None:
                conn.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else ""

    def reserve_health_check(self):
        """Enforce a shared five-second cooldown even across separate clients."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM settings WHERE key='health_last'").fetchone()
            current = time.time()
            if row and current - float(row[0]) < 5:
                raise ValueError("Wait five seconds between local website checks.")
            conn.execute("INSERT INTO settings VALUES('health_last',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(current),))


# Labels and fields are used by both independent UIs.
MODULES = {
    "assistant": ("Ask AI", [("question", "Ask a question or paste your information", ""), ("provider", "Answer engine (Auto, Ollama, OpenAI, Offline)", "Auto"), ("model", "Model name (optional; Auto discovers local models)", ""), ("target", "Destination for Fill Form", "Auto"), ("linked_id", "Include saved record ID (optional)", "")]),
    "data": ("Data records", [("title", "Record title", ""), ("source", "Source / reference URL", ""), ("notes", "Data / notes", ""), ("linked_id", "Linked record ID (optional)", "")]),
    "calculate": ("Calculator", [("title", "Calculation name", ""), ("a", "First number", "0"), ("operation", "Operation (+, -, *, /, %)", "+"), ("b", "Second number", "0"), ("linked_id", "Linked record ID (optional)", "")]),
    "compare": ("Data comparison", [("title", "Comparison name", ""), ("a", "Baseline value", "0"), ("b", "Comparison value", "0"), ("unit", "Unit", ""), ("linked_id", "Linked record ID (optional)", "")]),
    "scenario": ("Scenario planner", [("title", "Scenario name", ""), ("units", "Expected units", "100"), ("price", "Price per unit ($)", "25"), ("cost", "Cost per unit ($)", "10"), ("fixed", "Fixed costs ($)", "100"), ("variation", "Volume change (%)", "20"), ("linked_id", "Linked record ID (optional)", "")]),
    "build": ("Product build plan", [("title", "Product name", ""), ("goal", "Purpose / requirements", ""), ("materials", "Materials / tools / stack", ""), ("constraints", "Constraints / acceptance criteria", ""), ("linked_id", "Linked record ID (optional)", "")]),
    "billing": ("Quotes & statements", [("title", "Document title", ""), ("type", "Type (quote, invoice, statement)", "quote"), ("business", "Business name", "Dowe Technologies LLC"), ("customer", "Customer", ""), ("items", "Line items: description | quantity | unit price (one per line)", "Service | 1 | 100"), ("tax", "Tax rate (%)", "0"), ("paid", "Payment received ($)", "0"), ("linked_id", "Linked record ID (optional)", "")]),
    "health": ("Website readiness", [("title", "Check name", ""), ("url", "Local test URL (single request)", "http://127.0.0.1:8765/"), ("linked_id", "Linked record ID (optional)", "")]),
}


def execute(store, kind, fields):
    if kind not in MODULES:
        raise ValueError("Unknown module.")
    if kind == "assistant":
        from assistant_engine import answer_question
        question = required(fields.get("question"), "Question")
        linked_id = fields.get("linked_id") or None
        linked = None
        if linked_id is not None:
            try:
                linked_id = int(linked_id)
            except (ValueError, TypeError):
                raise ValueError("Linked record ID must be an integer.") from None
            linked = store.get(linked_id)
            if linked is None:
                raise ValueError("Linked record does not exist.")
        result = answer_question(question, fields.get("provider", "Auto"), fields.get("model", ""), linked)
        result["question"] = question
        title = " ".join(question.split())[:90]
        return store.get(store.save(kind, title, result, linked_id))
    title = required(fields.get("title"), "Title")
    f = lambda key, default="": fields.get(key, default)
    if kind == "data":
        result = {"source": f("source"), "notes": required(f("notes"), "Data / notes")}
    elif kind in ("calculate", "compare"):
        a, b = number(f("a")), number(f("b"))
        if kind == "compare":
            result = {"baseline": a, "comparison": b, "difference": b-a, "change_percent": None if a == 0 else round((b-a)/abs(a)*100, 4), "unit": f("unit")}
        else:
            operation = f("operation")
            if operation not in ("+", "-", "*", "/", "%"):
                raise ValueError("Choose +, -, *, / or % (percentage of second number).")
            if operation == "/" and b == 0:
                raise ValueError("Cannot divide by zero.")
            result = {"first": a, "operation": operation, "second": b, "result": {"+": lambda: a+b, "-": lambda: a-b, "*": lambda: a*b, "/": lambda: a/b, "%": lambda: a*b/100}[operation]()}
    elif kind == "scenario":
        units, price, cost, fixed, change = (number(f(k)) for k in ("units", "price", "cost", "fixed", "variation"))
        if min(units, price, cost, fixed, change) < 0 or change > 100:
            raise ValueError("Use non-negative values and a variation between 0 and 100%.")
        cases = []
        for name, volume in (("Low", units*(1-change/100)), ("Base", units), ("High", units*(1+change/100))):
            cases.append({"case": name, "units": round(volume, 2), "revenue": round(volume*price, 2), "total_cost": round(volume*cost+fixed, 2), "profit": round(volume*(price-cost)-fixed, 2)})
        result = {"assumptions": {"price": price, "unit_cost": cost, "fixed_cost": fixed, "volume_change_percent": change}, "cases": cases, "break_even_units": math.ceil(fixed/(price-cost)) if price > cost else None}
    elif kind == "build":
        goal = required(f("goal"), "Purpose")
        materials = required(f("materials"), "Materials / tools")
        criteria = f("constraints") or "Define measurable acceptance criteria before starting."
        result = {"purpose": goal, "materials": materials, "constraints": criteria, "steps": [
            f"1. Define scope for {title}: {goal}. Identify users, deliverables and exclusions; write a checklist of required outcomes.",
            f"2. Inventory the specified resources: {materials}. Confirm compatibility, quantities, cost, availability and required safety precautions.",
            "3. Create a design or schematic. Break the product into components, identify dependencies and specify interfaces, dimensions or inputs/outputs as applicable.",
            "4. Prepare the work environment. Gather tools, create a backup or version-controlled workspace, and document the baseline configuration.",
            "5. Build a minimal prototype of the critical function first. Record each step and test individual components before integrating them.",
            "6. Integrate components in dependency order. Use incremental testing; stop and correct failures before continuing.",
            f"7. Validate against acceptance criteria: {criteria}. Record expected versus actual results, defects and corrective actions.",
            "8. Finalize documentation, usage instructions, maintenance requirements, cost and release/installation checklist. Obtain any required expert approval before production.",
        ], "note": "Structured planning template; product-specific engineering specifications and safety validation must be supplied by qualified people."}
    elif kind == "billing":
        doc_type = f("type").strip().lower()
        if doc_type not in ("quote", "invoice", "statement"):
            raise ValueError("Type must be quote, invoice or statement.")
        tax, paid = money(f("tax")), money(f("paid"))
        if not Decimal(0) <= tax <= Decimal(100) or paid < 0:
            raise ValueError("Tax must be 0–100% and payment cannot be negative.")
        items, subtotal = [], Decimal(0)
        for line in required(f("items"), "Line items").splitlines():
            if not line.strip():
                continue
            parts = line.split("|")
            if len(parts) != 3:
                raise ValueError("Each line must be description | quantity | unit price.")
            desc, qty, unit = parts
            qty, unit = money(qty), money(unit)
            if qty <= 0 or unit < 0:
                raise ValueError("Quantity must be positive and unit price non-negative.")
            total = money(qty*unit)
            subtotal += total
            items.append({"description": required(desc, "Description"), "quantity": str(qty), "unit_price": str(unit), "total": str(total)})
        tax_amount = money(subtotal*tax/100)
        total = money(subtotal+tax_amount)
        result = {"type": doc_type, "business": required(f("business"), "Business"), "customer": required(f("customer"), "Customer"), "currency": "USD", "items": items, "subtotal": str(subtotal), "tax_rate": str(tax), "tax_amount": str(tax_amount), "total": str(total), "paid": str(paid), "balance_due": str(total-paid)}
    else:
        store.reserve_health_check()
        result = local_health(f("url"))
        result["readiness"] = ["Review CDN/WAF and provider rate limits", "Verify monitoring and alerting", "Confirm caching, timeouts and incident response", "Use only an approved isolated staging environment for capacity validation"]
    record_id = store.save(kind, title, result, f("linked_id"))
    return store.get(record_id)


def import_csv(store, content):
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or "title" not in reader.fieldnames or "notes" not in reader.fieldnames:
        raise ValueError("CSV requires title and notes columns; source is optional.")
    rows = list(reader)
    if not rows or len(rows) > 1000:
        raise ValueError("Import between 1 and 1,000 records at a time.")
    for row in rows:
        required(row.get("title"), "CSV title")
        required(row.get("notes"), "CSV notes")
    return [execute(store, "data", row) for row in rows]


def render_record(record):
    p = record["payload"]
    if record["kind"] == "assistant":
        return f'{p["answer"]}\n\n———\nEngine: {p["engine"]} · {p["model"]}\n\nYour input:\n{p["question"]}'
    if record["kind"] == "billing":
        lines = [p["business"], f'{p["type"].upper()} #{record["id"]:05}', record["title"], f'Customer: {p["customer"]}', f'Date: {record["created_at"][:10]}', "", "ITEMS"]
        lines += [f'{i["description"]} — {i["quantity"]} × ${i["unit_price"]} = ${i["total"]}' for i in p["items"]]
        lines += ["", f'Subtotal: ${p["subtotal"]}', f'Tax ({p["tax_rate"]}%): ${p["tax_amount"]}', f'Total: ${p["total"]}', f'Paid: ${p["paid"]}', f'Balance: ${p["balance_due"]} USD']
        return "\n".join(lines)
    if record["kind"] == "build":
        return f'{record["title"]}\n\nPurpose: {p["purpose"]}\nResources: {p["materials"]}\nConstraints: {p["constraints"]}\n\n' + "\n\n".join(p["steps"]) + "\n\n" + p["note"]
    if record["kind"] == "data":
        return f'{record["title"]}\n\nSource: {p["source"] or "Not specified"}\n\n{p["notes"]}'
    if record["kind"] == "calculate":
        op = p["operation"]
        expression = f'{p["first"]:g}% of {p["second"]:g}' if op == '%' else f'{p["first"]:g} {op} {p["second"]:g}'
        return f'{record["title"]}\n\n{expression}\n\nResult: {p["result"]:g}'
    if record["kind"] == "compare":
        unit = p["unit"]
        change = 'Undefined (zero baseline)' if p['change_percent'] is None else f'{p["change_percent"]:+g}%'
        return f'{record["title"]}\n\nBaseline: {p["baseline"]:g} {unit}\nComparison: {p["comparison"]:g} {unit}\nDifference: {p["difference"]:+g} {unit}\nChange: {change}'
    if record["kind"] == "scenario":
        lines = [record['title'], '', 'ASSUMPTIONS', f'Price per unit: ${p["assumptions"]["price"]:,.2f}', f'Cost per unit: ${p["assumptions"]["unit_cost"]:,.2f}', f'Fixed costs: ${p["assumptions"]["fixed_cost"]:,.2f}']
        for case in p['cases']:
            lines += ['', case['case'].upper()+' CASE', f'Units: {case["units"]:g}', f'Revenue: ${case["revenue"]:,.2f}', f'Total cost: ${case["total_cost"]:,.2f}', f'Profit: ${case["profit"]:,.2f}']
        return '\n'.join(lines + ['', f'Break-even units: {p["break_even_units"] if p["break_even_units"] is not None else "Not attainable at this margin"}'])
    if record["kind"] == "health":
        return '\n'.join([record['title'], '', f'URL: {p["url"]}', f'Available: {"Yes" if p["available"] else "No"}', f'HTTP status: {p.get("status", "No response")}', f'Latency: {p["latency_ms"]} ms', p.get('error',''), '', 'DEFENSIVE READINESS CHECKLIST', *[f'• {item}' for item in p['readiness']]])
    return json.dumps(p, indent=2, ensure_ascii=False)
