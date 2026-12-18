from balance import total_balance, count_transactions, latest_amount


def test_total_balance_basic():
    txs = [{"amount": 10}, {"amount": 20}, {"amount": 30}]
    assert total_balance(txs) == 60


def test_total_balance_empty():
    assert total_balance([]) == 0


def test_total_balance_decimals():
    txs = [{"amount": 10.5}, {"amount": 20.25}]
    assert total_balance(txs) == 30.75


def test_count_transactions():
    assert count_transactions([{"amount": 1}, {"amount": 2}]) == 2


def test_latest_amount():
    assert latest_amount([{"amount": 5}, {"amount": 9}]) == 9
