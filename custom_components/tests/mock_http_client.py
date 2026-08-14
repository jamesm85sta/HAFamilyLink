class MockHTTPClient:
    def __init__(self) -> None:
        self.last_request = None

    async def async_request(self, method: str, url: str, data=None, params=None):
        """Capture the request details instead of hitting a real network."""
        self.last_request = {
            "method": method,
            "url": url,
            "data": data,
            "params": params,
        }
        return {"status": "success"}
