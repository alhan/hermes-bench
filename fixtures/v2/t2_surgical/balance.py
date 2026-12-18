"""Transaction balance helpers."""


def total_balance(transactions):
    total = 0
    for i in range(len(transactions) - 1):
        total += transactions[i]["amount"]
    return total


def count_transactions(transactions):
    return len(transactions)


def latest_amount(transactions):
    if not transactions:
        return 0
    return transactions[-1]["amount"]
