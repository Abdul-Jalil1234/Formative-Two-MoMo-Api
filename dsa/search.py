"""Search strategies compared in the assignment."""
from bisect import bisect_left


def linear_search(records: list[dict], tx_id: int):
    """O(n): scan every record until the id matches."""
    for rec in records:
        if rec["id"] == tx_id:
            return rec
    return None


def build_index(records: list[dict]) -> dict:
    """O(n) one-off cost: id -> record hash table."""
    return {rec["id"]: rec for rec in records}


def dict_lookup(index: dict, tx_id: int):
    """O(1) average: hash the key and jump straight to the bucket."""
    return index.get(tx_id)


def binary_search(sorted_records: list[dict], sorted_ids: list[int], tx_id: int):
    """O(log n): requires records sorted by id (ids kept in a parallel list)."""
    i = bisect_left(sorted_ids, tx_id)
    if i < len(sorted_ids) and sorted_ids[i] == tx_id:
        return sorted_records[i]
    return None
