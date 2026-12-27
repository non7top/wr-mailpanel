"""End to end run against the local scratch stack (docker/scratch/up.sh). Standard library only:
python3 -I tests/integration/e2e_scratch.py"""
import json
import smtplib
import ssl
import sys
import time
import urllib.request
from email.message import EmailMessage

API = "http://127.0.0.1:18000/api/v1"
MAILPIT = "http://127.0.0.1:8025/api/v1"
PASSWORD = "scratch-password-123"
FAILED = []


def call(method, path, body=None, base=API):
    request = urllib.request.Request(
        base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"x-relay-caller": "inventory", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""))
    if not condition:
        FAILED.append(name)


def send(login, envelope, header_from, rcpt="user@sink.test", subject="t"):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = header_from, rcpt, subject
    message.set_content("scratch test body " + subject)
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with smtplib.SMTP_SSL("127.0.0.1", 2465, timeout=30, context=context) as smtp:
        smtp.login(login, PASSWORD)
        try:
            smtp.send_message(message, from_addr=envelope, to_addrs=[rcpt])
            return 250, ""
        except smtplib.SMTPResponseException as error:
            return error.smtp_code, error.smtp_error.decode(errors="replace")
        except smtplib.SMTPRecipientsRefused as error:
            code, text = next(iter(error.recipients.values()))
            return code, text.decode(errors="replace")


def mailpit_count():
    with urllib.request.urlopen(MAILPIT + "/messages", timeout=10) as response:
        return json.loads(response.read())["messages_count"]


def wait_for(predicate, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(2)
    return False


def main():
    call("DELETE", "/identities/a@sender.test?queued=delete")
    call("DELETE", "/identities/b@sender.test?queued=delete")
    call("DELETE", "/identities/c@sender.test?queued=delete")
    status, body = call("POST", "/domains", {"domain": "sender.test"})
    check("domain created", status == 200, f"{status} {body}")
    for login, cap in (("a@sender.test", 3), ("b@sender.test", 60), ("c@sender.test", 60)):
        status, body = call("POST", "/identities", {"login": login, "password": PASSWORD, "cap_per_hour": cap})
        check(f"identity {login}", status == 200 and body["changed"], f"{status} {body}")
    status, body = call("POST", "/identities", {"login": "a@sender.test", "password": PASSWORD, "cap_per_hour": 3})
    check("create is idempotent", status == 200 and body["changed"] is False, str(body))

    before = mailpit_count()
    code, text = send("a@sender.test", "a@sender.test", "a@sender.test", subject="first")
    check("authenticated send accepted", code == 250, f"{code} {text}")
    check("delivered to the sink", wait_for(lambda: mailpit_count() == before + 1))

    code, text = send("c@sender.test", "b@sender.test", "b@sender.test", subject="env mismatch")
    check("foreign envelope sender refused", code >= 500, f"{code} {text}")
    code, text = send("c@sender.test", "c@sender.test", "b@sender.test", subject="header mismatch")
    check("foreign From header refused", code >= 500, f"{code} {text}")

    baseline = max([a["id"] for a in call("GET", "/alerts")[1]] or [0])
    before = mailpit_count()
    results = [send("a@sender.test", "a@sender.test", "a@sender.test", subject=f"burst {i}")[0] for i in range(5)]
    check("burst is accepted, nothing refused", all(r == 250 for r in results), str(results))
    time.sleep(15)
    got = mailpit_count() - before
    check("only 2 more delivered (cap 3 including the first)", got == 2, f"delivered {got}")
    status, st = call("GET", "/identities/a@sender.test/status")
    check("identity is paused with a cap hold", st.get("state") == "paused" and st["hold"]["source"] == "cap", str(st))
    status, held = call("GET", "/identities/a@sender.test/held-messages")
    check("3 messages held in the queue", len(held) == 3, str(held))
    status, alerts = call("GET", "/alerts?state=open")
    check("cap alert raised once", sum(a["kind"] == "cap_hold" and a["id"] > baseline for a in alerts) == 1, str(alerts))

    code, _ = send("b@sender.test", "b@sender.test", "b@sender.test", subject="other site")
    check("other identity unaffected", code == 250 and wait_for(lambda: mailpit_count() == before + 3))

    status, body = call("DELETE", "/identities/a@sender.test/hold?disposition=release")
    check("hold lifted with release", status == 200 and body["changed"], str(body))
    check("released mail delivered", wait_for(lambda: mailpit_count() == before + 6, 90), f"{mailpit_count() - before}")

    print("FAILED: " + ", ".join(FAILED) if FAILED else "ALL PASSED")
    sys.exit(1 if FAILED else 0)


main()
