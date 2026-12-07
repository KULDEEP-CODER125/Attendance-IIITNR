"""
AttendEase - Academic Wi-Fi / Campus Network Verification Service
Verifies that attendance requests originate from an authorized college/campus IP subnet
or configured gateway on the backend.

Note: Standard web browsers cannot read Wi-Fi SSIDs for privacy reasons.
Therefore, network verification relies on server-side client IP / CIDR subnet
and gateway validation against administrator-configured rules.
"""

import ipaddress
import socket
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_ALLOWED_CIDRS = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1/32,::1/128"
DEFAULT_ALLOWED_GATEWAYS = "10.0.0.1,172.16.0.1,192.168.1.1,localhost"


def get_server_observed_client_ip() -> Tuple[str, str]:
    """
    Extracts the client's IP address server-side from Streamlit request context.
    Returns (ip_str, source_label).
    """
    try:
        import streamlit as st
        if hasattr(st, "context"):
            headers = getattr(st.context, "headers", None) or {}
            # Prefer reverse-proxy headers if present
            for h_name in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP"):
                # Case-insensitive lookup
                for k, v in dict(headers).items():
                    if k.lower() == h_name.lower() and v:
                        candidate = str(v).split(",")[0].strip()
                        if _is_valid_ip(candidate):
                            return candidate, f"header:{h_name}"

            ctx_ip = getattr(st.context, "ip_address", None)
            if ctx_ip and _is_valid_ip(str(ctx_ip)):
                return str(ctx_ip).strip(), "st.context.ip_address"

            # Localhost browser fallback when running on same campus host via Host header
            host_hdr = ""
            for k, v in dict(headers).items():
                if k.lower() == "host":
                    host_hdr = str(v)
                    break
            if host_hdr.startswith("localhost") or host_hdr.startswith("127.0.0.1"):
                return "127.0.0.1", "local_host_loopback"
    except Exception:
        pass

    # Fallback when called outside Streamlit HTTP session (e.g. CLI tests)
    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
        if _is_valid_ip(hostname_ip):
            return hostname_ip, "local_socket"
    except Exception:
        pass
    return "127.0.0.1", "loopback_fallback"


def _is_valid_ip(ip_str: str) -> bool:
    try:
        ipaddress.ip_address(ip_str.strip())
        return True
    except Exception:
        return False


def parse_cidr_list(cidrs_raw: str) -> List[ipaddress._BaseNetwork]:
    """Parses comma/newline-separated IP/CIDR entries into validated ip_network objects."""
    networks = []
    if not cidrs_raw:
        return networks
    for token in cidrs_raw.replace("\n", ",").split(","):
        item = token.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    return networks


def verify_campus_network(
    network_config: Dict[str, Any],
    client_ip: Optional[str] = None,
    gateway_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validates whether the request originates from an authorized Academic Wi-Fi subnet.

    Parameters:
        network_config: dict from DB (`campus_name`, `allowed_cidrs`, `allowed_gateways`, `enforce_campus_network`)
        client_ip: server-observed IP (auto-resolved via `get_server_observed_client_ip()` if omitted)
        gateway_hint: optional network gateway / host header check

    Returns dict:
        authorized (bool), client_ip (str), matched_cidr (str|None),
        campus_name (str), enforced (bool), message (str)
    """
    campus_name = network_config.get("campus_name", "University Academic Wi-Fi")
    enforced = bool(network_config.get("enforce_campus_network", True))
    allowed_cidrs_raw = network_config.get("allowed_cidrs", DEFAULT_ALLOWED_CIDRS)
    allowed_gateways_raw = network_config.get("allowed_gateways", DEFAULT_ALLOWED_GATEWAYS)

    resolved_ip = client_ip.strip() if client_ip else get_server_observed_client_ip()[0]

    if not enforced:
        return {
            "authorized": True,
            "client_ip": resolved_ip,
            "matched_cidr": "enforcement_disabled",
            "campus_name": campus_name,
            "enforced": False,
            "message": f"Campus network check bypassed by administrator policy (Detected IP: {resolved_ip}).",
        }

    if not _is_valid_ip(resolved_ip):
        return {
            "authorized": False,
            "client_ip": resolved_ip,
            "matched_cidr": None,
            "campus_name": campus_name,
            "enforced": True,
            "message": f"Unable to verify client network address ({resolved_ip}). Connect to {campus_name} and retry.",
        }

    ip_obj = ipaddress.ip_address(resolved_ip)
    # Normalize IPv4-mapped IPv6 addresses like ::ffff:192.168.1.5
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
        resolved_ip = str(ip_obj)

    allowed_networks = parse_cidr_list(allowed_cidrs_raw)
    if not allowed_networks:
        return {
            "authorized": False,
            "client_ip": resolved_ip,
            "matched_cidr": None,
            "campus_name": campus_name,
            "enforced": True,
            "message": "No authorized campus IP ranges are configured. Contact your administrator.",
        }

    matched_cidr = None
    for net in allowed_networks:
        if ip_obj.version == net.version and ip_obj in net:
            matched_cidr = str(net)
            break

    if not matched_cidr:
        return {
            "authorized": False,
            "client_ip": resolved_ip,
            "matched_cidr": None,
            "campus_name": campus_name,
            "enforced": True,
            "message": (
                f"Unauthorized Network ({resolved_ip}). "
                f"Please disconnect mobile data/external Wi-Fi and connect to '{campus_name}'."
            ),
        }

    # Optional gateway whitelist check if gateway_hint is explicitly supplied
    if gateway_hint:
        allowed_gws = {g.strip().lower() for g in allowed_gateways_raw.split(",") if g.strip()}
        if allowed_gws and gateway_hint.strip().lower() not in allowed_gws:
            return {
                "authorized": False,
                "client_ip": resolved_ip,
                "matched_cidr": matched_cidr,
                "campus_name": campus_name,
                "enforced": True,
                "message": f"Gateway '{gateway_hint}' is not an approved {campus_name} gateway.",
            }

    return {
        "authorized": True,
        "client_ip": resolved_ip,
        "matched_cidr": matched_cidr,
        "campus_name": campus_name,
        "enforced": True,
        "message": f"Connected to {campus_name} (Verified IP {resolved_ip} in subnet {matched_cidr}).",
    }
