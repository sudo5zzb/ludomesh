"""RFC 6052 IPv4 embedding. Use explicitly supplied network PREF64, never guess."""
import ipaddress
from .invite import Endpoint
LENGTHS=(32,40,48,56,64,96)

def embed(prefix,endpoint):
    net=ipaddress.IPv6Network(prefix,strict=True)
    if net.prefixlen not in LENGTHS or endpoint.version!=4:raise ValueError("invalid PREF64 or endpoint")
    ipv4=ipaddress.IPv4Address(endpoint.ip)
    # RFC 6052 forbids the well-known prefix with non-global IPv4 addresses.
    if net==ipaddress.IPv6Network("64:ff9b::/96") and not ipv4.is_global:
        raise ValueError("well-known PREF64 requires global IPv4")
    raw=bytearray(net.network_address.packed)
    if net.prefixlen==96:raw[12:16]=ipv4.packed
    else:
        offset=net.prefixlen//8
        before=8-offset
        raw[offset:8]=ipv4.packed[:before]
        raw[8]=0
        raw[9:9+4-before]=ipv4.packed[before:]
    return Endpoint(str(ipaddress.IPv6Address(bytes(raw))),endpoint.port)
