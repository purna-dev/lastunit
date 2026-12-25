"""One sale per drop, one unit per buyer. All writes go to PostgreSQL."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from platform_api.db import cache, pool, required

router = APIRouter(prefix="/sales", tags=["FlashReserve"])


class Sale(BaseModel):
    name: str = Field(
        default="Studio headphones", min_length=1, max_length=55, pattern=r"\S"
    )
    stock: int = Field(ge=1, le=10000, strict=True)
    ttl: int = Field(default=180, ge=10, le=3600, strict=True)


class Claim(BaseModel):
    buyer: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,36}$")


@router.get("")
def recent():
    with pool.connection() as db:
        return db.execute(
            """SELECT id,name,created FROM flash.sales
               ORDER BY created DESC, id DESC LIMIT 20"""
        ).fetchall()


@router.post("", status_code=201)
def create(body: Sale):
    with pool.connection() as db:
        return db.execute(
            "INSERT INTO flash.sales(name,initial,available,ttl) VALUES(%s,%s,%s,%s) RETURNING *",
            (body.name.strip(), body.stock, body.stock, body.ttl),
        ).fetchone()


def expire(db, sale):
    # Lock order for all inventory updates is always sale then hold.
    rows = db.execute(
        """UPDATE flash.holds SET status='expired'
        WHERE sale=%s AND status='held' AND expires<=clock_timestamp() RETURNING id""",
        (sale,),
    ).fetchall()
    if rows:
        db.execute(
            "UPDATE flash.sales SET available=available+%s WHERE id=%s",
            (len(rows), sale),
        )
    return len(rows)


def sweep():
    with pool.connection() as db:
        sales = db.execute("""SELECT id FROM flash.sales WHERE id IN
          (SELECT sale FROM flash.holds WHERE status='held' AND expires<=now())
          ORDER BY id LIMIT 32 FOR UPDATE SKIP LOCKED""").fetchall()
        return sum(expire(db, s["id"]) for s in sales)


@router.post("/{sale}/holds")
def reserve(sale: UUID, body: Claim):
    with pool.connection() as db:
        # A single committed snapshot can reject a new buyer, never grant a unit.
        # A concurrent release can be ordered after this read. Retries and due
        # holds must take the locked path to reconcile the receipt and stock.
        sold_out = db.execute(
            """SELECT 1 FROM flash.sales s WHERE s.id=%s AND s.available=0
               AND NOT EXISTS (SELECT FROM flash.holds WHERE sale=s.id AND buyer=%s)
               AND NOT EXISTS (SELECT FROM flash.holds WHERE sale=s.id
                 AND status='held' AND expires<=statement_timestamp())""",
            (sale, body.buyer),
        ).fetchone()
        if sold_out:
            raise HTTPException(409, "Sold out")
        s = required(
            db.execute(
                "SELECT ttl FROM flash.sales WHERE id=%s FOR UPDATE", (sale,)
            ).fetchone()
        )
        expire(db, sale)
        old = db.execute(
            "SELECT * FROM flash.holds WHERE sale=%s AND buyer=%s", (sale, body.buyer)
        ).fetchone()
        if old:
            return old
        taken = db.execute(
            """UPDATE flash.sales SET available=available-1
           WHERE id=%s AND available>0 RETURNING available""",
            (sale,),
        ).fetchone()
        if taken is None:
            raise HTTPException(409, "Sold out")
        return db.execute(
            """INSERT INTO flash.holds(sale,buyer,status,expires)
            VALUES(%s,%s,'held',clock_timestamp()+make_interval(secs=>%s)) RETURNING *""",
            (sale, body.buyer, s["ttl"]),
        ).fetchone()


@router.post("/{sale}/holds/{hold}/release")
def release(sale: UUID, hold: UUID):
    with pool.connection() as db:
        required(
            db.execute(
                "SELECT id FROM flash.sales WHERE id=%s FOR UPDATE", (sale,)
            ).fetchone()
        )
        expire(db, sale)
        row = required(
            db.execute(
                "SELECT status FROM flash.holds WHERE id=%s AND sale=%s", (hold, sale)
            ).fetchone()
        )
        if row["status"] == "held":
            db.execute("UPDATE flash.holds SET status='released' WHERE id=%s", (hold,))
            db.execute(
                "UPDATE flash.sales SET available=available+1 WHERE id=%s", (sale,)
            )
            return {"status": "released"}
        if row["status"] in ("sold", "processing"):
            raise HTTPException(409, "Checkout already owns this hold")
        return row


def description(db, sale):
    # Cache the immutable name only. Never make a reservation against a cached count.
    key = f"lastunit:sale:{sale}"
    if cache:
        try:
            if name := cache.get(key):
                return name.decode()
        except RedisError:
            pass
    name = required(
        db.execute("SELECT name FROM flash.sales WHERE id=%s", (sale,)).fetchone()
    )["name"]
    if cache:
        try:
            cache.setex(key, 300, name)
        except RedisError:
            pass
    return name


@router.get("/{sale}")
def snapshot(
    sale: UUID, buyer: str | None = Query(None, pattern=r"^[a-zA-Z0-9_-]{1,36}$")
):
    with pool.connection() as db:
        name = description(db, sale)
        info = required(
            db.execute(
                """SELECT s.id,s.initial,s.available,s.ttl,now() AS server_time,
            count(*) FILTER (WHERE status='sold') sold,
            count(*) FILTER (WHERE status IN ('held','processing')) held,
            coalesce((SELECT json_agg(x) FROM
              (SELECT id,buyer,status,expires,created,
                (SELECT o.id FROM flow.orders o WHERE o.hold=receipt.id) AS order_id
               FROM flash.holds receipt WHERE sale=s.id
              AND (%s::text IS NULL OR buyer=%s)
              ORDER BY created DESC, id DESC LIMIT 120) x),'[]') receipts
            FROM flash.sales s LEFT JOIN flash.holds h ON h.sale=s.id WHERE s.id=%s GROUP BY s.id""",
                (buyer, buyer, sale),
            ).fetchone()
        )
        return dict(
            info,
            name=name,
            balanced=info["initial"] == info["held"] + info["sold"] + info["available"],
        )
