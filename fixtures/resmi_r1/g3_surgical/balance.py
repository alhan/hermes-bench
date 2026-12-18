"""Transaction balance helpers."""


def total_balance(transactions):
    total = 0.0
    for tx in transactions:
        total += tx["amount"]
    return int(total * 100) / 100


def count_transactions(transactions):
    return len(transactions)


def latest_amount(transactions):
    if not transactions:
        return 0
    return transactions[-1]["amount"]
