"""Passive local-interface enumeration and explicit first-hop mapping selection.
Neither routine calls DNS, STUN, an Internet API, or a tracker.
"""
import ipaddress, json, socket, subprocess, sys
import psutil
from .invite import Endpoint

def local_candidates(port,families):
    candidates=[]
    try:interfaces=psutil.net_if_addrs()
    except (OSError,psutil.Error):return []
    for iface,addresses in interfaces.items():
        for a in addresses:
            if a.family not in (socket.AF_INET,socket.AF_INET6):continue
            try:
                ip=ipaddress.ip_address(a.address.split("%")[0])
                if ip.version not in families or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:continue
                candidates.append((0 if ip.is_global else 1,0 if ip.version==6 else 1,Endpoint(str(ip),port)))
            except ValueError:continue
    return list(dict.fromkeys(x[2] for x in sorted(candidates,key=lambda x:x[:2])))[:6]

def default_gateways():
    """Returns numeric default gateways visible to OS, not necessarily PCP-capable."""
    res=[]
    def add(g):
        try:
            ip=ipaddress.ip_address(g)
            if ip.version==4 and not ip.is_unspecified and not ip.is_loopback and not ip.is_multicast and str(ip) not in res:res.append(str(ip))
        except ValueError:pass
    try:
        if sys.platform.startswith("linux"):
            table=json.loads(subprocess.check_output(["ip","-j","-4","route","show","default"],text=True,timeout=3))
            for r in sorted(table,key=lambda r:r.get("metric",0)):add(r.get("gateway",""))
        elif sys.platform=="darwin":
            output=subprocess.check_output(["route","-n","get","default"],text=True,timeout=3)
            for line in output.splitlines():
                if line.strip().startswith("gateway:"):add(line.split(":",1)[1].strip())
        elif sys.platform=="win32":
            command="Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -ExpandProperty NextHop"
            output=subprocess.check_output(["powershell","-NoProfile","-NonInteractive","-Command",command],text=True,timeout=5)
            for line in output.splitlines():add(line.strip())
    except (OSError,subprocess.SubprocessError,ValueError):pass
    return res
