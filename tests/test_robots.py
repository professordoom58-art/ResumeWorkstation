import robots as R


def test_blank_line_does_not_end_a_group():
    # urllib.robotparser drops the Disallow after the blank line; RFC 9309 does not.
    text = "User-agent: *\nDisallow: /private/\n\nDisallow: /also-private/\n"
    rules = R.parse(text)
    assert rules.allowed("/private/x")[0] is False
    assert rules.allowed("/also-private/y")[0] is False


def test_bom_does_not_hide_the_first_group():
    text = "\ufeffUser-agent: *\nDisallow: /secret/\n"
    assert R.parse(text).allowed("/secret/page")[0] is False


def test_longest_match_wins_and_allow_can_beat_a_shorter_disallow():
    text = "User-agent: *\nDisallow: /jobs/\nAllow: /jobs/public/\n"
    rules = R.parse(text)
    assert rules.allowed("/jobs/private/1")[0] is False
    assert rules.allowed("/jobs/public/1")[0] is True


def test_tie_goes_to_disallow():
    text = "User-agent: *\nAllow: /a\nDisallow: /a\n"
    assert R.parse(text).allowed("/a")[0] is False


def test_wildcard_and_end_anchor():
    text = "User-agent: *\nDisallow: /*.pdf$\nDisallow: /search?*\n"
    rules = R.parse(text)
    assert rules.allowed("/docs/cv.pdf")[0] is False
    assert rules.allowed("/docs/cv.pdf?x=1")[0] is True
    assert rules.allowed("/search?q=1")[0] is False


def test_empty_disallow_allows_everything():
    rules = R.parse("User-agent: *\nDisallow:\n")
    assert rules.allowed("/anything")[0] is True


def test_named_agent_group_is_matched():
    text = "User-agent: googlebot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    rules = R.parse(text)
    assert rules.allowed("/x", agent="Googlebot/2.1")[0] is False
    assert rules.allowed("/x", agent="Mozilla/5.0 (Windows NT 10.0)")[0] is True


def test_no_rule_for_the_agent_allows():
    rules = R.parse("User-agent: googlebot\nDisallow: /\n")
    assert rules.allowed("/x", agent="mozilla")[0] is True


class _Resp:
    def __init__(self, code, body=b"", raw=None):
        self.status_code = code
        self._body = body
        self.raw = raw or _Raw(body)


class _Raw:
    def __init__(self, body):
        self._body = body

    def read(self, n, decode_content=True):
        return self._body[:n]


def _patch(monkeypatch, resp):
    import robots
    monkeypatch.setattr(robots.requests, "get", lambda *a, **k: resp)


def test_404_is_permission(monkeypatch):
    _patch(monkeypatch, _Resp(404))
    rules, why = R.load("https://example.com")
    assert rules is not None and rules.allowed("/x")[0] is True
    assert "404" in why


def test_403_is_a_block(monkeypatch):
    _patch(monkeypatch, _Resp(403))
    rules, why = R.load("https://example.com")
    assert rules is None and "declined" in why


def test_500_is_unconfirmed_and_blocks(monkeypatch):
    _patch(monkeypatch, _Resp(500))
    rules, why = R.load("https://example.com")
    assert rules is None and "unconfirmed" in why


def test_html_body_is_not_a_robots_txt(monkeypatch):
    _patch(monkeypatch, _Resp(200, b"<!DOCTYPE html><html><body>error</body></html>"))
    rules, why = R.load("https://example.com")
    assert rules is None and "not a robots.txt" in why


def test_non_utf8_body_is_unconfirmed(monkeypatch):
    _patch(monkeypatch, _Resp(200, b"User-agent: *\nDisallow: /\xff\xfe\n"))
    rules, why = R.load("https://example.com")
    assert rules is None and "UTF-8" in why


def test_cache_blocks_a_non_http_url():
    ok, why = R.Cache().allowed("file:///etc/passwd")
    assert ok is False and "http" in why
