import inspect


class FakeResponse:
    def __init__(self, status_code, data=None, headers=None, json_error=False):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("Invalid JSON body")
        return self._data


class FakeClient:
    """Minimal httpx.AsyncClient double: route callbacks or sequential responses."""

    def __init__(
        self,
        responses=None,
        post_responses=None,
        get_route=None,
        post_route=None,
        error=None,
    ):
        self.responses = responses or []
        self.post_responses = post_responses or []
        self.get_route = get_route
        self.post_route = post_route
        self.error = error
        self.requests = []
        self.posts = []

    async def get(self, url, params=None, headers=None):
        self.requests.append(
            {
                "url": url,
                "params": dict(params or {}),
                "headers": dict(headers or {}),
            }
        )
        if self.error is not None:
            raise self.error
        if self.get_route is not None:
            result = self.get_route(url, dict(params or {}))
            if inspect.isawaitable(result):
                result = await result
            return result
        response = self.responses[len(self.requests) - 1]
        if isinstance(response, Exception):
            raise response
        return response

    async def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append(
            {
                "url": url,
                "json": json,
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        if self.error is not None:
            raise self.error
        if self.post_route is not None:
            result = self.post_route(url, json)
            if inspect.isawaitable(result):
                result = await result
            return result
        response = self.post_responses[len(self.posts) - 1]
        if isinstance(response, Exception):
            raise response
        return response
