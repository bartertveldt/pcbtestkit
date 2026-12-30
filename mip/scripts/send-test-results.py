#!/usr/bin/env python3
"""Sends the results of PCB TestKit's test runner to the platform, so that every unit brings its production test along.

    MIP_PASSWORD=... python3 send-test-results.py --url https://server:8443 --user engineer --ca ca.crt runner/results

Runs on the tester (Python standard library only), once or with --watch. The platform keeps each result once, so sending
a folder again does no harm.
"""
import argparse
import getpass
import http.cookiejar
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("results", type=Path, help="the runner's results folder")
    p.add_argument("--url", required=True)
    p.add_argument("--user", required=True, help="an engineer; the password comes from MIP_PASSWORD or a prompt")
    p.add_argument("--ca", help="the platform's CA certificate (secrets/tls/ca.crt)")
    p.add_argument("--watch", action="store_true", help="keep sending new results")
    a = p.parse_args()
    if not a.url.startswith("https://"):
        p.error("--url has to start with https://")
    if not a.results.is_dir():
        p.error(f"{a.results} is not a folder")
    password = os.environ.get("MIP_PASSWORD") or getpass.getpass()
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=a.ca)),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def post(path, body):
        request = urllib.request.Request(f"{a.url.rstrip('/')}/api/v1{path}", json.dumps(body).encode(), {"Content-Type": "application/json", "X-MIP-Request": "1"})
        return json.load(opener.open(request, timeout=30))

    def send(path):
        result = json.loads(path.read_text("utf-8"))
        offset = datetime.strptime(result["time"], "%Y%m%d-%H%M%S").astimezone().utcoffset()   # the runner writes local time
        record = post(f"/test-records?utcOffsetMinutes={int(offset.total_seconds() // 60)}", result)
        print(f"{path.name}: {record['serialNumber']} {'passed' if record['passed'] else 'failed'}")

    sent, failed, signed_in = set(), False, False
    while True:
        for path in sorted(a.results.glob("*.json")):
            if path.name.startswith(".") or path in sent:
                continue
            try:
                if not signed_in:
                    post("/auth/login", {"userName": a.user, "password": password})
                    signed_in = True
                send(path)
                sent.add(path)
            except urllib.error.HTTPError as e:
                if e.code == 401 and signed_in:
                    signed_in = False   # the session ended; sign in again on the next round
                    if a.watch:
                        break
                if e.code in (401, 403):
                    sys.exit("The platform refused the user name or password." if e.code == 401 else f"{a.user} may not add test results.")
                print(f"{path.name}: refused ({e.code}) {e.read().decode(errors='replace')[:300]}", file=sys.stderr)
                failed = True
                if e.code == 422:
                    sent.add(path)   # it will not get better
            except (KeyError, ValueError):
                print(f"{path.name}: not a result file yet", file=sys.stderr)   # perhaps still being written
                failed = True
            except OSError as e:
                print(f"The platform cannot be reached: {e}", file=sys.stderr)
                failed = True
                break
        if not a.watch:
            return 1 if failed else 0
        time.sleep(5)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
