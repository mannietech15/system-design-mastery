"""Demo: one orders table, four shards, three choices of shard key, measured.

SIMULATION: each "database" is a Python dict, and we count which shards each insert and query
touches instead of measuring real latency. Customer activity is generated with a fixed seed,
so the output is the same on every run.
"""

from __future__ import annotations

import random

from sharding import HashPartitioner, RangePartitioner, ShardedTable

SHARDS = 4
EXISTING, NEW = 10_000, 10_000
BIG_SHARE = 0.25  # share of orders placed by the one very large customer


def order_id(n: int) -> str:
    return f"order:{n:08d}"  # zero-padded so string order matches numeric order


def orders(start: int, count: int, rng: random.Random) -> list[dict[str, str]]:
    # One very large customer places BIG_SHARE of all orders; 999 others share the rest.
    return [{"order_id": order_id(n),
             "customer": "big-corp" if rng.random() < BIG_SHARE else f"cust-{rng.randrange(999)}"}
            for n in range(start, start + count)]


def spread(counts: list[int]) -> str:
    total = sum(counts)
    return "".join(f"{c / total:>9.0%}" for c in counts)


def main() -> None:
    rng = random.Random(42)
    old, new = orders(0, EXISTING, rng), orders(EXISTING, NEW, rng)
    # Range boundaries chosen when the table held orders 0-9,999: four equal ranges.
    boundaries = [order_id(EXISTING * i // SHARDS) for i in range(1, SHARDS)]
    tables = {"range on order_id": ShardedTable(RangePartitioner(boundaries), "order_id"),
              "hash on order_id": ShardedTable(HashPartitioner(SHARDS), "order_id"),
              "hash on customer": ShardedTable(HashPartitioner(SHARDS), "customer")}
    print(f"SIMULATION: an orders table split over {SHARDS} in-memory shards; "
          "we count shards touched")
    print()

    print(f"[1/3] {NEW:,} new orders arrive (order ids keep increasing). Share of writes:")
    print(f"      {'shard key':<20}" + "".join(f"{f'shard {i}':>9}" for i in range(SHARDS)))
    for name, table in tables.items():
        for row in old:
            table.insert(row["order_id"], row)
        table.writes_per_shard = [0] * SHARDS  # count only the new traffic
        for row in new:
            table.insert(row["order_id"], row)
        print(f"      {name:<20}{spread(table.writes_per_shard)}")
    print()

    print(f"[2/3] Three queries. How many of the {SHARDS} shards must each one ask?")
    low, high = order_id(4000), order_id(4099)
    print(f"      {'shard key':<20}{'one order':>11}{'100 orders in a row':>21}"
          f"{'one customer':>14}")
    for name, table in tables.items():
        if table.shard_key == "order_id":
            one = table.find_by_shard_key(order_id(1234))[1]
            span = table.find_shard_key_range(low, high)[1]
            customer = table.find_by_other_column("customer", "cust-7")[1]
        else:
            one = table.find_by_other_column("order_id", order_id(1234))[1]
            span = table.find_by_other_column("order_id", low)[1]  # no range help at all
            customer = table.find_by_shard_key("cust-7")[1]
        print(f"      {name:<20}{one:>11}{span:>21}{customer:>14}")
    print()

    by_customer = tables["hash on customer"]
    sizes = [len(shard) for shard in by_customer.shards]
    big_share = sum(r["customer"] == "big-corp" for r in old + new) / (EXISTING + NEW)
    print(f"[3/3] Sharding by customer: one customer (big-corp) places {big_share:.0%} of orders")
    skew = max(sizes) / (sum(sizes) / SHARDS)  # 1.00x would be perfectly even
    print(f"      rows per shard: {', '.join(f'{s:,}' for s in sizes)} "
          f"(biggest is {skew:.2f}x the average)")
    print()
    range_hot = max(tables['range on order_id'].writes_per_shard) / NEW
    print(f"RESULT: range sharding on an increasing id sent {range_hot:.0%} of new writes to one "
          "shard; hashing")
    print(f"        spread them evenly but made every range query ask all {SHARDS} shards. "
          "Sharding by")
    if skew >= 1.25:  # well past the few percent that hashing alone leaves
        print("        customer made customer queries cheap, "
              "until one customer made its shard hot.")
    else:
        print("        customer made customer queries cheap, and no customer was big enough to")
        print(f"        make a shard hot: the biggest held {skew:.2f}x the average.")


if __name__ == "__main__":
    main()
