"""Task journal embedded in the owner-specific DPAPI snapshot.

The caller holds Tasks.lock across mutations and snapshot replacement. Only
waiting entries can be replayed. Keep compact receipts for recent deliveries.
"""
import secrets
import time


def trigger(job):
    return f"job:{job['id']}:{job['when']}"


class Journal:
    def __init__(self, rows):
        self.rows = {row["key"]: row for row in rows}
        for row in self.rows.values():
            if row["state"] == "running":
                row["state"] = "interrupted"

    def add(self, key, text, ctx, items, job, root, thread, selection):
        row = dict(key=key, id=secrets.token_hex(6), created=time.time(),
                   state="waiting", text=text, ctx=ctx, items=items, job=job,
                   root=str(root), thread=thread, selection=selection)
        self.rows[key] = row
        return row

    def by_state(self, state):
        return [r for r in self.rows.values() if r["state"] == state]

    def receipt(self, key):
        self.finish(dict(key=key, id=secrets.token_hex(6), created=time.time()))

    def finish(self, row, state="sent"):
        self.rows[row["key"]] = dict(key=row["key"], id=row["id"],
                                     created=row["created"], state=state)
        if row.get("uncertain"):
            self.rows[row["key"]]["uncertain"] = True
        receipts = [r for r in self.rows.values() if r["state"] in ("sent","cancelled")]
        for old in receipts[:-256]:
            del self.rows[old["key"]]
