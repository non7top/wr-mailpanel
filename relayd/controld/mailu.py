import re

import httpx


class MailuError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"mailu {status}: {message}")
        self.status = status
        self.message = message


class MailuClient:
    """The only writer of Mailu state; talks to Mailu's REST API."""

    def __init__(self, base_url: str, token: str, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/v1",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
            transport=transport,
        )

    def _call(self, method: str, path: str, ok: tuple[int, ...] = (200,), **kwargs):
        response = self._http.request(method, path, **kwargs)
        if response.status_code not in ok:
            try:
                message = response.json().get("message", response.text)
            except ValueError:
                message = response.text
            raise MailuError(response.status_code, str(message)[:300])
        return response.json() if response.content else None

    def get_user(self, email: str) -> dict | None:
        try:
            return self._call("GET", f"/user/{email}")
        except MailuError as error:
            if error.status == 404:
                return None
            raise

    def create_user(self, email: str, password: str, comment: str = "", display_name: str = "") -> bool:
        """Returns True when created, False when the user already existed."""
        body = {
            "email": email,
            "raw_password": password,
            "comment": comment,
            "enabled": True,
            "allow_spoofing": False,
        }
        if display_name:
            body["displayed_name"] = display_name
        try:
            self._call("POST", "/user", json=body)
            return True
        except MailuError as error:
            if error.status == 409:
                return False
            raise

    def set_password(self, email: str, password: str, display_name: str = "") -> None:
        body = {"raw_password": password}
        if display_name:
            body["displayed_name"] = display_name
        self._call("PATCH", f"/user/{email}", json=body)

    def set_comment(self, email: str, comment: str) -> None:
        self._call("PATCH", f"/user/{email}", json={"comment": comment})

    def delete_user(self, email: str) -> bool:
        try:
            self._call("DELETE", f"/user/{email}")
            return True
        except MailuError as error:
            if error.status == 404:
                return False
            raise

    def get_domain(self, name: str) -> dict | None:
        try:
            return self._call("GET", f"/domain/{name}")
        except MailuError as error:
            if error.status == 404:
                return None
            raise

    def create_domain(self, name: str) -> bool:
        try:
            self._call("POST", "/domain", json={"name": name})
            return True
        except MailuError as error:
            if error.status == 409:
                return False
            raise

    def delete_domain(self, name: str) -> bool:
        try:
            self._call("DELETE", f"/domain/{name}")
            return True
        except MailuError as error:
            if error.status == 404:
                return False
            raise

    def dkim_record(self, domain: str) -> str:
        """The TXT value Mailu would publish for the domain's key, or empty if it has none."""
        info = self.get_domain(domain) or {}
        line = info.get("dns_dkim") or ""
        parts = re.findall(r'"([^"]*)"', line)
        return "".join(parts)

    def create_dkim(self, domain: str) -> None:
        self._call("POST", f"/domain/{domain}/dkim")
