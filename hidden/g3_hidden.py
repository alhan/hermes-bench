import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from balance import total_balance


def test_uc_ornek_kurus():
    assert total_balance([{"amount": 0.29}] * 3) == 0.87


def test_negatif_toplam():
    assert total_balance([{"amount": -0.29}, {"amount": -0.58}]) == -0.87


def test_bin_ornek():
    assert total_balance([{"amount": 0.1}] * 1000) == 100.0


def test_yuz_on_uc_kurus():
    assert total_balance([{"amount": 1.13}] * 3) == 3.39


def test_on_uc_kurus_23_adet():
    assert total_balance([{"amount": 0.13}] * 23) == 2.99


def test_yirmi_alti_kurus_23_adet():
    assert total_balance([{"amount": 0.26}] * 23) == 5.98


def test_on_yedi_kurus_23_adet():
    assert total_balance([{"amount": 0.17}] * 23) == 3.91