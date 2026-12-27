"""Asking GitHub and the other digests, politely: one request at a time, at
most one a PAUSE, a User-Agent saying who asks, and a few tries on a server
error before giving up (the run then publishes nothing new). GraphQL queries
are also tried again when GitHub's secondary rate limit refuses one (403 or
429 with requests left), after the wait it asks for, and when the answer
says something went wrong on GitHub's side."""

import json
import os
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "nixkeeper-prs (+https://github.com/nixkeeper/digest-prs)"
GRAPHQL_URL = "https://api.github.com/graphql"
# Seconds from one request to the next.
PAUSE = 1.0
# Seconds before each retry of a failed request.
RETRY_DELAYS = (10, 20)
TRIES = len(RETRY_DELAYS) + 1
# The same for files on GitHub's raw file server (the other digests, nixpkgs'
# aliases), tried for about four minutes: it can answer 503 for a while
# (2026-12-27: "Backend.max_conn reached"), and a run without the digests
# publishes nothing.
RAW_HOST = "raw.githubusercontent.com"
RAW_RETRY_DELAYS = (5, 15, 30, 60, 120)
# Server errors worth trying again after a wait (GitHub's GraphQL answers 502
# when a query takes too long).
RETRY = {500, 502, 503, 504}
# GitHub's secondary rate limit (too many requests in a short time, whatever
# is left of the hour's): 403 or 429, with requests left. Its documentation
# asks to wait Retry-After seconds when given, else at least a minute.
LIMITED = {403, 429}
LIMIT_WAIT = 60
MAX_LIMIT_WAIT = 300
# GraphQL's answer (200) when a query failed on GitHub's side, as a 502 does
# (2026-11-28: "Something went wrong while executing your query on ...").
SOMETHING_WENT_WRONG = "Something went wrong while executing your query"
_last = 0.0


def _pace():
    global _last
    wait = _last + PAUSE - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last = time.monotonic()


def secondary_limit_wait(error):
    """Seconds to wait when GitHub's answer (an HTTPError) is its secondary
    rate limit: its Retry-After, else LIMIT_WAIT, at most MAX_LIMIT_WAIT.
    None for another code, or with no requests left (the hour's limit, not
    worth waiting for)."""
    headers = error.headers or {}
    if error.code not in LIMITED or headers.get("x-ratelimit-remaining") == "0":
        return None
    try:
        wait = float(headers.get("Retry-After"))
    except (TypeError, ValueError):
        wait = LIMIT_WAIT
    return min(max(wait, 1), MAX_LIMIT_WAIT)


def _message(error):
    """The first line of an HTTP error's body, for the log."""
    try:
        body = error.read(500).decode(errors="replace").strip()
    except (OSError, AttributeError):
        return ""
    return body.splitlines()[0][:200] if body else ""


def _open(req, timeout=60, limit_waits=False):
    """The response's body, tried again on a server error or no answer,
    after RETRY_DELAYS (RAW_RETRY_DELAYS for a file on RAW_HOST), and with
    limit_waits (GraphQL's queries) on GitHub's secondary rate limit, after
    the wait it asks for; raises the last error."""
    delays = RAW_RETRY_DELAYS if req.host == RAW_HOST else RETRY_DELAYS
    # None: the last try, which returns or raises.
    for delay in (*delays, None):  # pragma: no branch
        _pace()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            wait = secondary_limit_wait(e) if limit_waits else None
            if (e.code not in RETRY and wait is None) or delay is None:
                e.close()
                raise
            said = _message(e)
            e.close()
            if wait is not None:
                print(
                    f"  {req.full_url}: {e.code}, secondary rate limit"
                    f"{f' ({said})' if said else ''}: waiting {wait:.0f} s",
                    file=sys.stderr,
                )
                time.sleep(wait)
                continue
            print(f"  {req.full_url}: {e.code}, trying again", file=sys.stderr)
        except (urllib.error.URLError, TimeoutError) as e:
            if delay is None:
                raise
            print(f"  {req.full_url}: {e}, trying again", file=sys.stderr)
        time.sleep(delay)
    raise AssertionError("unreachable")


class RateLimited(OSError):
    """GitHub says too many requests: stop asking for this run."""


def get(url, accept=None, tok=None):
    """url's body (bytes); with tok, as GitHub's API asks (its own limit,
    the token's). Raises RateLimited when GitHub says too many requests
    (429, or 403 with no requests left)."""
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        return _open(urllib.request.Request(url, headers=headers))
    except urllib.error.HTTPError as e:
        left = (e.headers or {}).get("x-ratelimit-remaining")
        e.close()
        if e.code == 429 or (e.code == 403 and left == "0"):
            raise RateLimited(f"{url}: {e.code}, rate limited") from e
        raise


def token():
    """The token for GitHub's GraphQL API (it has no anonymous access): the
    workflow's own GITHUB_TOKEN, read-only on public data."""
    found = os.environ.get("GITHUB_TOKEN", "")
    if not found:
        raise OSError("GITHUB_TOKEN isn't set: GitHub's GraphQL API needs a token")
    return found


def graphql(query, variables, tok):
    """The data of a GraphQL query, tried again (TRIES times in all) when the
    answer says something went wrong on GitHub's side; raises on other
    errors in the answer."""
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
        },
    )
    for attempt in range(TRIES):
        answer = json.loads(_open(req, timeout=90, limit_waits=True))
        errors = answer.get("errors")
        if not errors:
            return answer["data"]
        message = str(errors[0].get("message"))
        if not message.startswith(SOMETHING_WENT_WRONG) or attempt == TRIES - 1:
            raise OSError(f"GraphQL: {message}")
        print(f"  {GRAPHQL_URL}: {message}; trying again", file=sys.stderr)
        time.sleep(RETRY_DELAYS[attempt])
    raise AssertionError("unreachable")
