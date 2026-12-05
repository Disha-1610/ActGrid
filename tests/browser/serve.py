"""Loopback static server that applies a ROOT-level _headers file the way Cloudflare Pages does.

Supported _headers syntax (the subset nsDeploy emits): an unindented path line, then indented
"Name: value" lines. A path may end in "*" (splat). Only <root>/_headers is read; a _headers file
in a sub-folder is ignored, as on Pages. Usage: python serve.py <port> <root>
"""
import functools
import http.server
import re
import sys
from pathlib import Path


def parse_headers(path: Path) -> list[tuple[re.Pattern, list[tuple[str, str]]]]:
    rules: list[tuple[re.Pattern, list[tuple[str, str]]]] = []
    if not path.exists():
        return rules
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if not raw[0].isspace():
            pattern = "^" + re.escape(raw.strip()).replace(r"\*", ".*") + "$"
            current = (re.compile(pattern), [])
            rules.append(current)
        elif current is not None and ":" in raw:
            name, value = raw.strip().split(":", 1)
            current[1].append((name.strip(), value.strip()))
    return rules


class Handler(http.server.SimpleHTTPRequestHandler):
    rules: list = []

    def end_headers(self):
        url_path = self.path.split("?", 1)[0]
        for pattern, headers in self.rules:
            if pattern.match(url_path):
                for name, value in headers:
                    self.send_header(name, value)
        super().end_headers()

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    port, root = int(sys.argv[1]), Path(sys.argv[2]).resolve()
    Handler.rules = parse_headers(root / "_headers")
    print(f"serving {root} on 127.0.0.1:{port} with {len(Handler.rules)} _headers rules", flush=True)
    handler = functools.partial(Handler, directory=str(root))
    http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()
