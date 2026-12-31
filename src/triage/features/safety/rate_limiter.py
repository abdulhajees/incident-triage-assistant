import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    def __init__(
        self,
        per_ip_per_minute: int = 10,
        per_ip_per_hour: int = 40,
        global_per_hour: int = 100,
    ) -> None:
        self._per_ip_per_minute = per_ip_per_minute
        self._per_ip_per_hour = per_ip_per_hour
        self._global_per_hour = global_per_hour
        self._ip_hits: dict[str, deque[float]] = defaultdict(deque)
        self._global_hits: deque[float] = deque()

    def _prune(self, bucket: deque[float], now: float, window_seconds: float) -> None:
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def check_and_record(self, client_ip: str) -> tuple[bool, int, str]:
        now = time.monotonic()
        self._prune(self._global_hits, now, 3600.0)
        if len(self._global_hits) >= self._global_per_hour:
            retry_after = max(1, int(3600.0 - (now - self._global_hits[0])))
            return False, retry_after, "Global hourly AI triage limit reached. Try again later."

        bucket = self._ip_hits[client_ip]
        self._prune(bucket, now, 3600.0)
        if len(bucket) >= self._per_ip_per_hour:
            retry_after = max(1, int(3600.0 - (now - bucket[0])))
            return False, retry_after, "Hourly AI triage limit reached for this IP. Try again later."

        minute_cutoff = now - 60.0
        minute_hits = [ts for ts in bucket if ts >= minute_cutoff]
        if len(minute_hits) >= self._per_ip_per_minute:
            retry_after = max(1, int(60.0 - (now - minute_hits[0])))
            return False, retry_after, "Too many triage requests per minute. Please wait briefly."

        bucket.append(now)
        self._global_hits.append(now)
        return True, 0, ""
