def should_retry(fail_times, max_retries):
    return fail_times < max_retries


def backoff_ms(fail_times, base_ms, factor):
    return base_ms * fail_times
