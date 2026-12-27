import dns.exception
import dns.resolver
import dns.reversename


class Resolver:
    def __init__(self):
        self._r = dns.resolver.Resolver()
        self._r.lifetime = 5

    def _query(self, name: str, rtype: str) -> list[str]:
        try:
            return [str(a) for a in self._r.resolve(name, rtype)]
        except (dns.exception.DNSException, OSError):
            return []

    def txt(self, name: str) -> list[str]:
        return [
            "".join(part.decode() for part in rdata.strings)
            for rdata in self._raw(name, "TXT")
        ]

    def _raw(self, name: str, rtype: str):
        try:
            return list(self._r.resolve(name, rtype))
        except (dns.exception.DNSException, OSError):
            return []

    def a(self, name: str) -> list[str]:
        return self._query(name, "A")

    def ptr(self, ip: str) -> list[str]:
        return [n.rstrip(".") for n in self._query(dns.reversename.from_address(ip).to_text(), "PTR")]


def _norm(value: str) -> str:
    return "".join(value.split()).strip('"')


def spf_allows(resolver, domain: str, ip: str) -> bool:
    for record in resolver.txt(domain):
        if not record.startswith("v=spf1"):
            continue
        for term in record.split()[1:]:
            if term.lstrip("+") == f"ip4:{ip}":
                return True
            if term.startswith("a:") and ip in resolver.a(term[2:]):
                return True
    return False


def check_domain(resolver, domain: str, selector: str, expected_dkim: str,
                 relay_ip: str, relay_hostname: str) -> list[dict]:
    results = []

    def add(name: str, expected: str, found: str, ok: bool) -> None:
        results.append({"record": name, "expected": expected, "found": found, "ok": ok})

    spf_found = next((r for r in resolver.txt(domain) if r.startswith("v=spf1")), "")
    add("spf", f"authorizes ip4:{relay_ip}", spf_found, spf_allows(resolver, domain, relay_ip))

    dkim_name = f"{selector}._domainkey.{domain}"
    dkim_found = next((r for r in resolver.txt(dkim_name) if r.startswith("v=DKIM1")), "")
    add(dkim_name, expected_dkim, dkim_found,
        bool(expected_dkim) and _norm(dkim_found) == _norm(expected_dkim))

    dmarc_found = next((r for r in resolver.txt(f"_dmarc.{domain}") if r.startswith("v=DMARC1")), "")
    add(f"_dmarc.{domain}", "a DMARC policy", dmarc_found, bool(dmarc_found))

    ptr = resolver.ptr(relay_ip)
    add(f"ptr {relay_ip}", relay_hostname, ",".join(ptr), relay_hostname in ptr)
    forward = resolver.a(relay_hostname)
    add(f"a {relay_hostname}", relay_ip, ",".join(forward), relay_ip in forward)
    return results
