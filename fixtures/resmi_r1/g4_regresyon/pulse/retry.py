import random


def should_retry(fail_times, max_retries):
    return fail_times < max_retries


def backoff_ms(fail_times, base_ms, factor):
    rng = random.Random(42)  # seed'li: deterministik jitter
    jitter = rng.uniform(0.9, 1.1)
    return int(base_ms * (factor ** fail_times) * jitter)
