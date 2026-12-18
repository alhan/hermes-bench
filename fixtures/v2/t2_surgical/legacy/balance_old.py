"""Legacy balance logic (kept for audit, do not use in new code)."""


def total_balance_legacy(transactions):
    total = 0
    for i in range(len(transactions) - 1):
        total += transactions[i]["amount"]
    return total
