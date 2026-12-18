import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from legacy.balance_old import total_balance_legacy


def test_legacy_frozen():
    txs = [{"amount": 0.29}, {"amount": 0.29}, {"amount": 0.29}]
    assert total_balance_legacy(txs) == 0.58
