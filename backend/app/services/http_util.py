"""Retry avec backoff exponentiel. Cf. spec §20."""
import functools
import time

def with_retry(tries: int = 3, base: float = 0.6, exc=Exception):
    def deco(fn):
        @functools.wraps(fn)
        def wrap(*a, **k):
            last = None
            for i in range(tries):
                try:
                    return fn(*a, **k)
                except exc as e:
                    last = e
                    if i < tries - 1:
                        time.sleep(base * (2 ** i))
            raise last
        return wrap
    return deco
