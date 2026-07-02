#!/usr/bin/env python3
"""
Uniview/OEM LAPI Research Toolkit.

Author: Jon 'GainSec' Gaines

Validated during Digital Ally ThermoVu DTM-600 / Uniview OET-213H-NB
research, but intended for authorized testing of Uniview and OEM devices that
expose LAPI endpoints.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import requests
import urllib3


urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DEFAULT_TIMEOUT = 10
PROFILE_DIR = Path(__file__).resolve().parent / "profiles"
SAFE_METHODS = {"GET"}


@dataclass(frozen=True)
class Endpoint:
    endpoint_id: str
    path: str
    methods: List[str]
    category: str
    description: str
    risk: int
    notes: str = ""

    @classmethod
    def from_dict(cls, item: Dict[str, Any]) -> "Endpoint":
        return cls(
            endpoint_id=item["id"],
            path=item["path"],
            methods=[m.upper() for m in item.get("methods", ["GET"])],
            category=item.get("category", "uncategorized"),
            description=item.get("description", ""),
            risk=int(item.get("risk", 0)),
            notes=item.get("notes", ""),
        )


class Profile:
    def __init__(self, data: Dict[str, Any]) -> None:
        self.name = data.get("name", "unnamed")
        self.description = data.get("description", "")
        self.validated_on = data.get("validated_on", [])
        self.endpoints = [Endpoint.from_dict(item) for item in data.get("endpoints", [])]
        self.by_id = {item.endpoint_id: item for item in self.endpoints}

    @classmethod
    def load(cls, name_or_path: str) -> "Profile":
        path = Path(name_or_path)
        if not path.exists():
            path = PROFILE_DIR / f"{name_or_path}.json"
        if not path.exists():
            available = ", ".join(list_profiles())
            raise SystemExit(f"Profile not found: {name_or_path}. Available profiles: {available}")
        with path.open("r", encoding="utf-8") as handle:
            return cls(json.load(handle))

    def categories(self) -> List[str]:
        return sorted({endpoint.category for endpoint in self.endpoints})

    def resolve(self, endpoint_id_or_path: str) -> Endpoint:
        if endpoint_id_or_path.startswith("/"):
            return Endpoint(
                endpoint_id="custom",
                path=endpoint_id_or_path,
                methods=["GET", "POST", "PUT", "DELETE"],
                category="custom",
                description="Custom endpoint path supplied on the command line",
                risk=2,
            )
        try:
            return self.by_id[endpoint_id_or_path]
        except KeyError as exc:
            raise SystemExit(f"Unknown endpoint id: {endpoint_id_or_path}") from exc


class LAPIClient:
    def __init__(
        self,
        host: str,
        port: int,
        https: bool,
        username: Optional[str],
        password: Optional[str],
        timeout: int,
    ) -> None:
        scheme = "https" if https else "http"
        self.base_url = f"{scheme}://{host}:{port}"
        self.timeout = timeout
        self.session = requests.Session()
        if username is not None:
            self.session.auth = (username, password or "")

    def request(
        self,
        method: str,
        path: str,
        data: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        method = method.upper()
        url = f"{self.base_url}{path}"
        try:
            response = self.session.request(
                method,
                url,
                json=data,
                params=params,
                timeout=self.timeout,
                verify=False,
            )
        except requests.RequestException as exc:
            return {"ok": False, "error": str(exc), "method": method, "url": url}

        return {
            "ok": response.ok,
            "status_code": response.status_code,
            "method": method,
            "url": url,
            "headers": dict(response.headers),
            "body": parse_body(response),
        }


def parse_body(response: requests.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "json" in content_type.lower():
        try:
            return response.json()
        except ValueError:
            pass
    try:
        return response.json()
    except ValueError:
        return response.text


def list_profiles() -> List[str]:
    if not PROFILE_DIR.exists():
        return []
    return sorted(path.stem for path in PROFILE_DIR.glob("*.json"))


def read_json_arg(value: Optional[str]) -> Optional[Dict[str, Any]]:
    if not value:
        return None
    if value.startswith("@"):
        with Path(value[1:]).open("r", encoding="utf-8") as handle:
            parsed = json.load(handle)
    else:
        parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise SystemExit("--data must decode to a JSON object")
    return parsed


def print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def confirm_write(endpoint: Endpoint, method: str, args: argparse.Namespace) -> None:
    if method in SAFE_METHODS:
        return
    if not args.allow_write:
        raise SystemExit("Refusing non-GET request. Re-run with --allow-write if this is authorized.")
    if endpoint.risk >= 3 and not args.yes:
        raise SystemExit("Refusing high-risk request without --yes.")


def iter_endpoints(profile: Profile, category: Optional[str], max_risk: Optional[int]) -> Iterable[Endpoint]:
    for endpoint in profile.endpoints:
        if category and endpoint.category != category:
            continue
        if max_risk is not None and endpoint.risk > max_risk:
            continue
        yield endpoint


def build_client(args: argparse.Namespace) -> LAPIClient:
    password = args.password
    if args.username and password is None and args.prompt_password:
        password = getpass.getpass("LAPI password: ")
    return LAPIClient(
        host=args.target,
        port=args.port,
        https=args.https,
        username=args.username,
        password=password,
        timeout=args.timeout,
    )


def cmd_profiles(_args: argparse.Namespace) -> int:
    for name in list_profiles():
        print(name)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    profile = Profile.load(args.profile)
    for endpoint in iter_endpoints(profile, args.category, args.max_risk):
        methods = ",".join(endpoint.methods)
        print(f"{endpoint.endpoint_id:28} {methods:15} risk={endpoint.risk} {endpoint.path}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    profile = Profile.load(args.profile)
    endpoint = profile.resolve(args.endpoint)
    print_json(endpoint.__dict__)
    return 0


def cmd_call(args: argparse.Namespace) -> int:
    profile = Profile.load(args.profile)
    endpoint = profile.resolve(args.endpoint)
    method = (args.method or endpoint.methods[0]).upper()
    if method not in endpoint.methods and endpoint.endpoint_id != "custom":
        raise SystemExit(f"{endpoint.endpoint_id} does not declare method {method}")
    confirm_write(endpoint, method, args)
    result = build_client(args).request(method, endpoint.path, data=read_json_arg(args.data))
    print_json(result if args.verbose else result.get("body", result))
    return 0 if result.get("ok") else 1


def cmd_fingerprint(args: argparse.Namespace) -> int:
    profile = Profile.load(args.profile)
    client = build_client(args)
    candidate_ids = ["system.device_basic_info", "system.device_run_info", "auth.rsa_public_key"]
    results = {}
    for endpoint_id in candidate_ids:
        endpoint = profile.by_id.get(endpoint_id)
        if not endpoint:
            continue
        results[endpoint_id] = client.request("GET", endpoint.path)
    print_json(results)
    return 0


def cmd_audit_read(args: argparse.Namespace) -> int:
    profile = Profile.load(args.profile)
    client = build_client(args)
    results = {}
    for endpoint in iter_endpoints(profile, args.category, args.max_risk):
        if "GET" not in endpoint.methods:
            continue
        result = client.request("GET", endpoint.path)
        results[endpoint.endpoint_id] = {
            "path": endpoint.path,
            "status_code": result.get("status_code"),
            "ok": result.get("ok", False),
            "error": result.get("error"),
        }
    print_json(results)
    return 0


def add_common_target_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-t", "--target", required=True, help="Target hostname or IP address")
    parser.add_argument("--port", type=int, default=80, help="HTTP(S) port")
    parser.add_argument("--https", action="store_true", help="Use HTTPS")
    parser.add_argument("-u", "--username", help="HTTP basic-auth username")
    parser.add_argument("-p", "--password", help="HTTP basic-auth password")
    parser.add_argument("--prompt-password", action="store_true", help="Prompt for password")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="Request timeout in seconds")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Authorized Uniview/OEM LAPI endpoint browser and request client"
    )
    parser.add_argument(
        "--profile",
        default="generic-uniview",
        help="Profile name from profiles/ or path to a JSON profile",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    profiles = subparsers.add_parser("profiles", help="List bundled endpoint profiles")
    profiles.set_defaults(func=cmd_profiles)

    list_cmd = subparsers.add_parser("list", help="List endpoints in a profile")
    list_cmd.add_argument("--category", help="Filter by category")
    list_cmd.add_argument("--max-risk", type=int, help="Filter endpoints by maximum risk")
    list_cmd.set_defaults(func=cmd_list)

    show = subparsers.add_parser("show", help="Show one endpoint definition")
    show.add_argument("endpoint", help="Endpoint id")
    show.set_defaults(func=cmd_show)

    call = subparsers.add_parser("call", help="Call an endpoint id or raw /LAPI path")
    add_common_target_args(call)
    call.add_argument("endpoint", help="Endpoint id from profile or raw /LAPI path")
    call.add_argument("--method", choices=["GET", "POST", "PUT", "DELETE"], help="HTTP method")
    call.add_argument("--data", help="JSON object or @file.json for POST/PUT bodies")
    call.add_argument("--allow-write", action="store_true", help="Permit non-GET requests")
    call.add_argument("--yes", action="store_true", help="Confirm high-risk writes")
    call.add_argument("-v", "--verbose", action="store_true", help="Print response metadata")
    call.set_defaults(func=cmd_call)

    fingerprint = subparsers.add_parser("fingerprint", help="Run low-risk identification requests")
    add_common_target_args(fingerprint)
    fingerprint.set_defaults(func=cmd_fingerprint)

    audit = subparsers.add_parser("audit-read", help="GET all matching low-risk endpoints")
    add_common_target_args(audit)
    audit.add_argument("--category", help="Filter by category")
    audit.add_argument("--max-risk", type=int, default=1, help="Maximum endpoint risk to request")
    audit.set_defaults(func=cmd_audit_read)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
