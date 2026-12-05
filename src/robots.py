# -*- coding: utf-8 -*-
"""robots.txt, parsed the way RFC 9309 says, and failing closed.

`urllib.robotparser` fails open in three ways that matter to a scraper: a blank line inside a group
silently drops the rest of that group's rules, a byte-order mark hides the first `User-agent` line (so
the whole group disappears), and an unreadable file is treated as permission. This module implements the
rules the spec states instead, on the cautious side of every ambiguity:

  * longest match wins; on equal specificity Disallow wins;
  * `*` and a trailing `$` are supported in paths;
  * a blank line does not end a record;
  * one leading BOM is skipped;
  * 404/410 means no published policy, which is permission;
  * 401/403 means the site declined, which is a block;
  * any other failure - 5xx, a timeout, a body that is not a robots.txt, a body over 500 KiB - leaves
    permission unconfirmed, and unconfirmed is treated as "do not fetch";
  * a host that answers with no `robots.txt` at all is allowed only when the answer was a clean 404.

Ported from ai-job-search `tools/robots_check.py` (MIT, (c) Mads Lorentzen): the RFC 9309 parsing and
the fail-closed policy. The SSRF/redirect hardening in that tool exists because it drives a browser-header
curl retry; this repo only ever asks its own HTTP client, so that part is not carried over.

Usage:
    from robots import Cache
    ok, reason = Cache().allowed(url)      # True -> fetching url is permitted
"""

import re
import threading
import urllib.parse

try:
    import requests
except Exception:  # pragma: no cover - requests is a hard dependency of the scraper
    requests = None

UA_TOKEN = "resumeworkstation"
MAX_BYTES = 500 * 1024
TIMEOUT = 10


class Rules:
    """Parsed robots.txt: a list of (agents, [(allow, path_pattern)])."""

    def __init__(self, groups=None):
        self.groups = groups or []

    def __bool__(self):
        return bool(self.groups)

    def matching_rules(self, agent):
        """Every rule from a group that names this agent or '*'."""
        tokens = _agent_tokens(agent)
        out = []
        for agents, rules in self.groups:
            if "*" in agents or (agents & tokens):
                out.extend(rules)
        return out

    def allowed(self, path, agent=UA_TOKEN):
        """(allowed, reason) for one path. Longest match wins; on a tie Disallow wins."""
        rules = self.matching_rules(agent)
        if not rules:
            return True, "no rule for this agent"
        path = path or "/"
        best = None  # (specificity, allow, pattern)
        for allow, pattern in rules:
            if not pattern:  # an empty Disallow means "allow everything"
                continue
            if _matches(pattern, path):
                spec = len(pattern)
                if best is None or spec > best[0] or (spec == best[0] and not allow):
                    best = (spec, allow, pattern)
        if best is None:
            return True, "no matching rule"
        allow, pattern = best[1], best[2]
        return (True, f"allow {pattern}") if allow else (False, f"disallow {pattern}")


def _agent_tokens(agent):
    """The names a robots.txt group may use for this client: the whole string, its first word, and
    every product token in a browser-style User-Agent."""
    agent = (agent or "").lower()
    tokens = {agent}
    for word in agent.replace("(", " ").replace(")", " ").split():
        tokens.add(word.split("/")[0])
    tokens.discard("")
    return tokens


def _matches(pattern, path):
    """RFC 9309 path match: '*' is any run of characters, a trailing '$' anchors the end."""
    anchor = pattern.endswith("$")
    body = pattern[:-1] if anchor else pattern
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    regex = "^" + regex + ("$" if anchor else "")
    return re.match(regex, path) is not None


def parse(text):
    """Parse robots.txt text into Rules. Blank lines never end a group; a BOM is skipped."""
    if text.startswith("\ufeff"):
        text = text[1:]
    groups = []
    agents, rules = set(), []
    in_rules = False

    def close():
        nonlocal agents, rules, in_rules
        if agents:
            groups.append((agents, rules))
        agents, rules, in_rules = set(), [], False

    for raw in re.split(r"\r\n|\r|\n", text):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue  # blank line: does NOT end a record (unlike urllib.robotparser)
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if in_rules:  # a user-agent line after rules starts a new group
                close()
            agents.add(value.lower())
        elif key in ("allow", "disallow"):
            in_rules = True
            if agents:
                rules.append((key == "allow", value))
        # sitemap, crawl-delay and everything else is irrelevant to permission
    close()
    return Rules(groups)


def load(base, agent=UA_TOKEN, timeout=TIMEOUT):
    """Fetch and parse base/robots.txt. Returns (Rules|None, reason).

    None with a reason means "not permission": the caller must not fetch.
    """
    if requests is None:  # pragma: no cover
        return None, "no HTTP client"
    url = base.rstrip("/") + "/robots.txt"
    try:
        r = requests.get(url, timeout=timeout, headers={"User-Agent": agent},
                         stream=True, allow_redirects=True)
    except Exception as exc:
        return None, f"unconfirmed: {type(exc).__name__}"
    code = r.status_code
    if code in (401, 403):
        return None, f"declined: HTTP {code}"
    if code in (404, 410):
        return Rules(), f"no robots.txt (HTTP {code}): allow all"
    if code != 200:
        return None, f"unconfirmed: HTTP {code}"
    try:
        body = r.raw.read(MAX_BYTES + 1, decode_content=True) or b""
    except Exception as exc:
        return None, f"unconfirmed: {type(exc).__name__}"
    if len(body) > MAX_BYTES:
        return None, "unconfirmed: robots.txt over 500 KiB"
    text = body.decode("utf-8", "replace")
    if "\ufffd" in text:
        return None, "unconfirmed: robots.txt is not valid UTF-8"
    head = text.lstrip()[:200].lower()
    if head.startswith("<!doctype") or head.startswith("<html") or head.startswith("{"):
        return None, "unconfirmed: body is not a robots.txt"
    return parse(text), "parsed"


class Cache:
    """Per-host robots.txt cache. Thread-safe: find_jobs.py calls this from a worker thread."""

    def __init__(self, agent=UA_TOKEN, timeout=TIMEOUT):
        self.agent = agent
        self.timeout = timeout
        self._cache = {}
        self._lock = threading.Lock()

    def _rules(self, base):
        with self._lock:
            got = self._cache.get(base)
        if got is None:
            got = load(base, self.agent, self.timeout)
            with self._lock:
                got = self._cache.setdefault(base, got)
        return got

    def allowed(self, url, agent=None):
        """(allowed, reason) for one absolute URL. Unreadable robots.txt blocks the fetch."""
        parts = urllib.parse.urlsplit(url or "")
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return False, "not an http(s) URL"
        base = f"{parts.scheme}://{parts.netloc}"
        rules, why = self._rules(base)
        if rules is None:
            return False, why
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        ok, reason = rules.allowed(path, agent or self.agent)
        return ok, reason


if __name__ == "__main__":  # manual check: python src/robots.py https://example.com/page
    import sys
    for u in sys.argv[1:]:
        allowed, reason = Cache().allowed(u)
        print(("ALLOW " if allowed else "BLOCK ") + u + "  (" + reason + ")")
