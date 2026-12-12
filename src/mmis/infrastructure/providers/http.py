"""Read-only HTTP transport. No credential values in raised messages."""

from urllib.parse import urlsplit

import httpx

from mmis.infrastructure.providers.resilience import (
    ProviderResponseError,
    QuotaExceeded,
    ResilientCall,
    TemporaryProviderError,
)


class HttpClient:
    def __init__(
        self,
        client: httpx.Client,
        resilience: ResilientCall,
        allowed_hosts: frozenset[str],
        timeout: float = 5.0,
        max_bytes: int = 2_000_000,
    ):
        if timeout <= 0 or max_bytes < 1:
            raise ValueError("Invalid HTTP limits")
        self.client = client
        self.resilience = resilience
        self.allowed_hosts = allowed_hosts
        self.timeout = timeout
        self.max_bytes = max_bytes

    def get(self, url: str) -> bytes:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in self.allowed_hosts
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ProviderResponseError("URL outside provider allowlist")

        def operation() -> bytes:
            try:
                with self.client.stream(
                    "GET", url, timeout=self.timeout, follow_redirects=False
                ) as response:
                    status = response.status_code
                    if status == 429:
                        # Do not retry before the provider permits; next run is external.
                        raise QuotaExceeded("Provider quota exceeded (429)")
                    if status in {408, 500, 502, 503, 504}:
                        raise TemporaryProviderError(f"Transient HTTP {status}")
                    if not 200 <= status < 300:
                        raise ProviderResponseError(f"HTTP {status}")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data) > self.max_bytes:
                            raise ProviderResponseError("Response exceeds byte limit")
                    return bytes(data)
            except (httpx.TimeoutException, httpx.NetworkError):
                raise TemporaryProviderError("Provider transport failure") from None
            except httpx.HTTPError:
                raise ProviderResponseError("Provider HTTP failure") from None

        return self.resilience.run(operation)
