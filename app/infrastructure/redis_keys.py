STREAM = "requests:stream"
GROUP = "notifiers"


def request_key(request_id: str) -> str:
    return f"request:{request_id}"
