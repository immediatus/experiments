"""HTTP and the command line for the fetch scripts: one generic user agent, retries with backoff, the waits a server
asks for, and options read strictly so that a mistyped option never starts a download.

    options(argv, usage, ...)   the documented options, or exit with the usage
    get_bytes(url)              the body, retrying transient failures
    get_json(url)               the body parsed as JSON
    download(url, path)         stream a large file to path, unless it is already there

A 429 or a 5xx response waits for the server's Retry-After, or longer after each attempt; a refused connection or
a timeout waits likewise. Other HTTP errors are raised at once. reproduce.py never imports this module.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

AGENT = 'census-script/1.0'
RETRYABLE = (429, 500, 502, 503, 504)


def _open(url: str, timeout: float):
    """Opens a URL with this tool's User-Agent."""
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=timeout)


def _wait(attempt: int, retry_after: str | None = None) -> None:
    """Sleeps before a retry: the server's Retry-After when it gives seconds, else five seconds more each attempt."""
    time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 5 * (attempt + 1))


def get_bytes(url: str, tries: int = 10, timeout: float = 60) -> bytes:
    """The body at url, retrying 429s, 5xx responses, refused connections and timeouts up to tries times."""
    for attempt in range(tries):
        try:
            with _open(url, timeout) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRYABLE or attempt == tries - 1:
                raise
            _wait(attempt, exc.headers.get('Retry-After'))
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
            _wait(attempt)
    raise RuntimeError('unreachable')


def get_json(url: str, tries: int = 10, timeout: float = 60):
    """The body at url parsed as JSON."""
    return json.loads(get_bytes(url, tries, timeout))


def download(url: str, path: str, timeout: float = 600) -> str:
    """Stream url to path unless path exists; the path. A partial file is removed if the transfer fails."""
    if not os.path.exists(path):
        try:
            with _open(url, timeout) as r, open(path + '.part', 'wb') as f:
                shutil.copyfileobj(r, f)
            os.replace(path + '.part', path)
        finally:
            if os.path.exists(path + '.part'):
                os.remove(path + '.part')
    return path


def options(argv: list[str], usage: str, flags: tuple[str, ...] = (), values: tuple[str, ...] = ()) -> dict:
    """The options of a fetch script's command line argv: each flag in `flags` as True or False, each option in
    `values` as the argument that follows it or None. -h or --help prints `usage` (the script's docstring) and exits
    0; anything else, or an option in `values` with no argument after it, prints `usage` and exits 2, before any
    download starts."""
    if '-h' in argv or '--help' in argv:
        print(usage)
        sys.exit(0)
    got: dict = {f: False for f in flags}
    got.update({v: None for v in values})
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            got[a] = True
        elif a in values and i + 1 < len(argv):
            got[a] = argv[i + 1]
            i += 1
        else:
            print('unknown or incomplete option %r\n\n%s' % (a, usage), file=sys.stderr)
            sys.exit(2)
        i += 1
    return got
