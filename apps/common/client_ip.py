"""
The visitor's real IP address, for rate limiting behind Railway's proxy.

On Railway every request reaches the app through one edge proxy, so
REMOTE_ADDR is the proxy's address and every visitor would share a single
rate-limit bucket. The proxy records the address it saw in X-Forwarded-For.

We take the rightmost entry: that is the one Railway's proxy wrote. Entries
to its left come from the client's own header and can be forged to dodge
the limit.
"""
import ipaddress


def client_ip(request) -> str:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        candidate = forwarded.split(",")[-1].strip()
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            pass
        else:
            return candidate
    return request.META["REMOTE_ADDR"]
