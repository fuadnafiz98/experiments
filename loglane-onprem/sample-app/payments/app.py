import logging
import os
import sqlite3
import time

from flask import Flask, jsonify, request
from opentelemetry import metrics

DATABASE = os.environ.get("DATABASE", "/tmp/payments.db")
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("payments")
revenue = metrics.get_meter("payments").create_counter("payments.revenue", unit="EUR")
app = Flask(__name__)


def database():
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.execute("CREATE TABLE IF NOT EXISTS charges (id INTEGER PRIMARY KEY, customer TEXT, amount REAL)")
    return connection


@app.get("/healthz")
def health():
    return jsonify(status="ok")


@app.post("/charge")
def charge():
    """Charges a card. An order of zero items divides by zero: a real bug for Loglane to find."""
    order = request.get_json()
    unit_price = order["amount"] / order["quantity"]
    if order["card"] == "declined":
        log.warning("Card declined for %s", order["customer"])
        return jsonify(error="declined"), 402
    if order["card"] == "slow":
        time.sleep(0.8)
    with database() as connection:
        cursor = connection.cursor()
        cursor.execute("INSERT INTO charges (customer, amount) VALUES (?, ?)", (order["customer"], order["amount"]))
    revenue.add(order["amount"])
    log.info("Charged %s EUR to %s", order["amount"], order["customer"])
    return jsonify(id=cursor.lastrowid, unit_price=unit_price)


@app.get("/total")
def total():
    with database() as connection:
        count, amount = connection.execute("SELECT count(*), coalesce(sum(amount), 0) FROM charges").fetchone()
    return jsonify(count=count, amount=amount)
