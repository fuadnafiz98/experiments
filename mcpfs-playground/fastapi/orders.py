"""An in-memory Orders API built with FastAPI and Pydantic.

Both MCP servers in this folder use it: serve_fastapi_mcp.py turns its routes into
tools with fastapi-mcp, and serve_sdk.py wraps the same store with hand-written
tools from the MCP Python SDK. The data is fixed, so tests can assert exact values.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from decimal import Decimal
from enum import Enum
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field


class Tier(str, Enum):
    free = "free"
    pro = "pro"
    enterprise = "enterprise"


class Status(str, Enum):
    pending = "pending"
    paid = "paid"
    shipped = "shipped"
    refunded = "refunded"
    cancelled = "cancelled"


class RefundReason(str, Enum):
    damaged = "damaged"
    late = "late"
    duplicate = "duplicate"
    other = "other"


class Customer(BaseModel):
    id: str = Field(description="Customer ID, such as cus_00042. Leading zeros matter.")
    name: str
    country: str = Field(description="ISO 3166 country code.")
    tier: Tier


class Product(BaseModel):
    sku: str
    name: str
    price: Decimal
    stock: int


class OrderItem(BaseModel):
    sku: str = Field(description="Product SKU, such as SKU-0001.")
    qty: int = Field(ge=1, le=1000, description="Quantity to order.")


class OrderLine(OrderItem):
    unit_price: Decimal


class OrderCreate(BaseModel):
    customer_id: str = Field(description="Customer ID, such as cus_00042.")
    items: list[OrderItem] = Field(min_length=1, description="One or more products and quantities.")
    express: bool = Field(False, description="Ship with express delivery.")
    tags: list[str] = Field(default_factory=list, description="Free-form labels.")
    note: str | None = Field(None, description="Optional note for the warehouse.")


class Order(BaseModel):
    id: str
    customer_id: str
    items: list[OrderLine]
    status: Status
    total: Decimal
    express: bool = False
    tags: list[str] = []
    note: str | None = None


class RefundRequest(BaseModel):
    amount: Decimal = Field(gt=0, description="Amount to refund, at most the order total.")
    reason: RefundReason


class EchoBody(BaseModel):
    """Every common JSON type, to check how mcpfs encodes command-line options."""

    text: str
    code: str = Field(description="A string that looks like a number, such as 007.")
    count: int
    ratio: float
    flag: bool
    tags: list[str] = []
    meta: dict[str, Any] = {}


class Store:
    def __init__(self) -> None:
        self.customers = {
            c.id: c for c in [
                Customer(id="cus_00042", name="Northwind Traders", country="DE", tier=Tier.enterprise),
                Customer(id="cus_00043", name="Contoso Health", country="US", tier=Tier.pro),
                Customer(id="cus_00044", name="Fabrikam Studio", country="US", tier=Tier.free),
                Customer(id="cus_00045", name="Tailspin Toys", country="GB", tier=Tier.pro),
            ]
        }
        self.products = {
            p.sku: p for p in [
                Product(sku="SKU-0001", name="Desk lamp", price=Decimal("39.90"), stock=120),
                Product(sku="SKU-0002", name="Standing desk", price=Decimal("489.00"), stock=8),
                Product(sku="SKU-0003", name="Monitor arm", price=Decimal("129.50"), stock=0),
            ]
        }
        self.orders: dict[str, Order] = {}
        self.calls: Counter[str] = Counter()
        self.slow_completed = 0
        for customer_id, sku, qty, status in [
            ("cus_00042", "SKU-0002", 2, Status.paid),
            ("cus_00042", "SKU-0001", 5, Status.shipped),
            ("cus_00043", "SKU-0001", 1, Status.pending),
        ]:
            self.place(OrderCreate(customer_id=customer_id, items=[OrderItem(sku=sku, qty=qty)]), status)

    def place(self, request: OrderCreate, status: Status = Status.pending) -> Order:
        if request.customer_id not in self.customers:
            raise HTTPException(404, f"No customer has ID {request.customer_id}.")
        lines = []
        for item in request.items:
            product = self.products.get(item.sku)
            if product is None:
                raise HTTPException(404, f"No product has SKU {item.sku}.")
            if product.stock < item.qty:
                raise HTTPException(409, f"Only {product.stock} of {item.sku} in stock.")
            lines.append(OrderLine(sku=item.sku, qty=item.qty, unit_price=product.price))
        for item in request.items:
            self.products[item.sku].stock -= item.qty
        order = Order(
            id=f"ord_{len(self.orders) + 1:05d}", customer_id=request.customer_id, items=lines, status=status,
            total=sum((line.unit_price * line.qty for line in lines), Decimal("0")),
            express=request.express, tags=request.tags, note=request.note,
        )
        self.orders[order.id] = order
        return order

    def refund(self, order_id: str, request: RefundRequest) -> Order:
        order = self.get_order(order_id)
        if request.amount > order.total:
            raise HTTPException(409, f"Refund {request.amount} is more than the order total {order.total}.")
        order.status = Status.refunded
        return order

    def get_order(self, order_id: str) -> Order:
        if order_id not in self.orders:
            raise HTTPException(404, f"No order has ID {order_id}.")
        return self.orders[order_id]

    def report(self, rows: int) -> list[dict]:
        return [{"day": i, "orders": (i * 7) % 31, "revenue": round((i * 113.7) % 9000, 2), "region": ["eu", "us", "apac"][i % 3]} for i in range(rows)]

    async def slow(self, seconds: float) -> dict:
        await asyncio.sleep(seconds)
        self.slow_completed += 1
        return {"slept": seconds, "completed": self.slow_completed}


def create_app(store: Store, extra_routes: int = 0, **kwargs) -> FastAPI:
    app = FastAPI(title="Orders API", description="Customers, products, orders, and refunds.", **kwargs)

    @app.middleware("http")
    async def count_calls(request, call_next):
        store.calls[f"{request.method} {request.url.path}"] += 1
        return await call_next(request)

    @app.get("/customers", operation_id="list_customers", response_model=list[Customer], tags=["customers"])
    def list_customers(country: str | None = None, tier: Tier | None = None, limit: int = Query(20, ge=1, le=100)):
        """List customers, optionally by country code or tier."""
        found = [c for c in store.customers.values() if (country is None or c.country == country) and (tier is None or c.tier == tier)]
        return found[:limit]

    @app.get("/customers/{customer_id}", operation_id="get_customer", response_model=Customer, tags=["customers"])
    def get_customer(customer_id: str):
        """Get one customer by ID."""
        if customer_id not in store.customers:
            raise HTTPException(404, f"No customer has ID {customer_id}.")
        return store.customers[customer_id]

    @app.get("/products", operation_id="list_products", response_model=list[Product], tags=["products"])
    def list_products(in_stock: bool = False):
        """List products. Set in_stock to hide products with no stock."""
        return [p for p in store.products.values() if not in_stock or p.stock > 0]

    @app.get("/orders", operation_id="list_orders", response_model=list[Order], tags=["orders"])
    def list_orders(status: Status | None = None, customer_id: str | None = None, tag: list[str] | None = Query(None)):
        """List orders by status, customer, or tags. Every given tag must match."""
        return [o for o in store.orders.values()
                if (status is None or o.status == status) and (customer_id is None or o.customer_id == customer_id)
                and all(t in o.tags for t in tag or [])]

    @app.get("/orders/{order_id}", operation_id="get_order", response_model=Order, tags=["orders"])
    def get_order(order_id: str):
        """Get one order by ID, with its line items."""
        return store.get_order(order_id)

    @app.post("/orders", operation_id="create_order", response_model=Order, status_code=201, tags=["orders"])
    def create_order(body: OrderCreate):
        """Place an order. Fails when a product is out of stock."""
        return store.place(body)

    @app.post("/orders/{order_id}/refund", operation_id="refund_order", response_model=Order, tags=["orders"])
    def refund_order(order_id: str, body: RefundRequest):
        """Refund an order, fully or in part."""
        return store.refund(order_id, body)

    @app.get("/reports/sales", operation_id="sales_report", tags=["reports"])
    def sales_report(rows: int = Query(100, ge=1, le=500_000)):
        """Daily sales rows. Use rows to control the size of the response."""
        return store.report(rows)

    @app.post("/maintenance/slow", operation_id="slow_operation", tags=["maintenance"])
    async def slow_operation(seconds: float = Query(1.0, ge=0, le=60)):
        """Wait, then record that the operation finished."""
        return await store.slow(seconds)

    @app.get("/stats", operation_id="get_stats", tags=["maintenance"])
    def get_stats():
        """Request counts and finished slow operations."""
        return {"calls": dict(store.calls), "slow_completed": store.slow_completed, "orders": len(store.orders)}

    @app.post("/echo", operation_id="echo", tags=["maintenance"])
    def echo(body: EchoBody):
        """Return the body unchanged."""
        return body

    # Synthetic routes for the scale test: each becomes one more tool.
    def partition_handler(index: int):
        def handler(item_id: str, verbose: bool = False):
            return {"route": index, "item_id": item_id, "verbose": verbose}
        handler.__doc__ = f"Look up an item in inventory partition {index}."
        return handler

    for index in range(extra_routes):
        handler = partition_handler(index)
        app.add_api_route(f"/partitions/{index}/items/{{item_id}}", handler, methods=["GET"], operation_id=f"get_partition_{index:05d}_item", tags=["partitions"])

    return app
