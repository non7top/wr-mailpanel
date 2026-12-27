def parse_request(lines: list[str]) -> dict[str, str]:
    request = {}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep:
            request[key.strip()] = value.strip()
    return request


def format_reply(action: str) -> bytes:
    return f"action={action}\n\n".encode()
