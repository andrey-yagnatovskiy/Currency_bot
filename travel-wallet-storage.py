import sqlite3
from contextlib import contextmanager
from decimal import Decimal


class WalletStorage:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS trips (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    departure TEXT NOT NULL,
                    destination TEXT NOT NULL,
                    home_currency TEXT NOT NULL,
                    local_currency TEXT NOT NULL,
                    rate TEXT NOT NULL,
                    balance TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS trips_by_user ON trips(user_id, id);
                CREATE TABLE IF NOT EXISTS active_trips (
                    user_id INTEGER PRIMARY KEY,
                    trip_id INTEGER NOT NULL REFERENCES trips(id)
                );
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY,
                    trip_id INTEGER NOT NULL REFERENCES trips(id),
                    local_amount TEXT NOT NULL,
                    home_amount TEXT NOT NULL,
                    rate TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'confirmed', 'rejected')),
                    confirmed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS expenses_by_trip
                    ON expenses(trip_id, status, id);
            """)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def set_active(db, user_id, trip_id):
        db.execute(
            """INSERT INTO active_trips(user_id, trip_id) VALUES (?, ?)
               ON CONFLICT(user_id) DO UPDATE SET trip_id = excluded.trip_id""",
            (user_id, trip_id),
        )

    def create_trip(self, user_id, departure, destination, home, local, rate, balance):
        with self.connection(write=True) as db:
            trip_id = db.execute(
                """INSERT INTO trips
                   (user_id, departure, destination, home_currency, local_currency, rate, balance)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, departure, destination, home, local, str(rate), str(balance)),
            ).lastrowid
            self.set_active(db, user_id, trip_id)
            return trip_id

    def list_trips(self, user_id, offset, limit):
        with self.connection() as db:
            return db.execute(
                """SELECT * FROM trips WHERE user_id = ?
                   ORDER BY id DESC LIMIT ? OFFSET ?""",
                (user_id, limit, offset),
            ).fetchall()

    def switch_trip(self, user_id, trip_id):
        with self.connection(write=True) as db:
            trip = db.execute(
                "SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)
            ).fetchone()
            if trip:
                self.set_active(db, user_id, trip_id)
            return trip

    def active_trip(self, user_id):
        with self.connection() as db:
            return db.execute(
                """SELECT trips.* FROM trips JOIN active_trips ON trips.id = active_trips.trip_id
                   WHERE active_trips.user_id = ? AND trips.user_id = ?""",
                (user_id, user_id),
            ).fetchone()

    def update_rate(self, user_id, trip_id, rate):
        with self.connection(write=True) as db:
            updated = db.execute(
                """UPDATE trips SET rate = ? WHERE id = ? AND user_id = ?
                   AND id = (SELECT trip_id FROM active_trips WHERE user_id = ?)""",
                (str(rate), trip_id, user_id, user_id),
            )
            return updated.rowcount == 1

    def propose_expense(self, trip, local_amount, home_amount):
        with self.connection(write=True) as db:
            return db.execute(
                """INSERT INTO expenses(trip_id, local_amount, home_amount, rate)
                   VALUES (?, ?, ?, ?)""",
                (trip["id"], str(local_amount), str(home_amount), trip["rate"]),
            ).lastrowid

    def decide_expense(self, user_id, expense_id, accepted):
        with self.connection(write=True) as db:
            expense = db.execute(
                """SELECT expenses.*, trips.balance, trips.rate AS current_rate, active_trips.trip_id AS active_id
                   FROM expenses JOIN trips ON expenses.trip_id = trips.id
                   LEFT JOIN active_trips ON active_trips.user_id = trips.user_id
                   WHERE expenses.id = ? AND trips.user_id = ?""",
                (expense_id, user_id),
            ).fetchone()
            if expense is None:
                return "missing"
            if expense["status"] != "pending":
                return "processed"
            if not accepted:
                status = "rejected"
            elif expense["trip_id"] != expense["active_id"] or expense["rate"] != expense["current_rate"]:
                status = "stale"
            elif Decimal(expense["local_amount"]) > Decimal(expense["balance"]):
                status = "insufficient"
            else:
                balance = Decimal(expense["balance"]) - Decimal(expense["local_amount"])
                db.execute("UPDATE trips SET balance = ? WHERE id = ?", (str(balance), expense["trip_id"]))
                db.execute(
                    """UPDATE expenses SET status = 'confirmed', confirmed_at = CURRENT_TIMESTAMP
                       WHERE id = ?""",
                    (expense_id,),
                )
                return "confirmed"
            db.execute("UPDATE expenses SET status = 'rejected' WHERE id = ?", (expense_id,))
            return status

    def history(self, user_id, trip_id, offset, limit):
        with self.connection() as db:
            return db.execute(
                """SELECT expenses.* FROM expenses JOIN trips ON trips.id = expenses.trip_id
                   WHERE trips.user_id = ? AND trips.id = ? AND expenses.status = 'confirmed'
                   ORDER BY expenses.id DESC LIMIT ? OFFSET ?""",
                (user_id, trip_id, limit, offset),
            ).fetchall()
