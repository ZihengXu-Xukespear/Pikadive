from html.parser import HTMLParser

from round3_dashboard import number, render


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_offline_page_handles_missing_zero_and_escapes():
    arena = {
        "rows": [
            {"code": "C1", "title": "<stop>", "mini": 0, "skydive": 10,
             "runs": {"after": {"status": "valid", "score": 0},
                      "upstream9": {"status": "invalid", "score": 500}}},
            {"code": "B2", "title": "Music", "excluded": True, "mini": 999, "skydive": 999},
        ],
        "coverage": {"after": ["C1"]}, "common": {}, "guard_common": {},
    }
    static = {"ground": {"ground-tp2": {"35b": {"all": {"strict": {"hits": 0, "n": 2, "pct": 0}}}}},
              "speed": {"9b": {"tp1": {"n": 0, "warmups": 0, "decode_tps": 0}}}}
    page = render(arena, static)
    assert "&lt;stop&gt;" in page and "<stop>" not in page
    assert "<td>0</td>" in page and "0 / 2 · 0%" in page
    assert "<td>500</td>" not in page and "<td>999</td>" not in page
    assert number(None) == "" and number(0) == "0"
    parser = Page()
    parser.feed(page)
    assert sum(tag == "table" for tag, _ in parser.tags) == 5
    assert not any(tag in ("script", "link", "img", "audio", "video") for tag, _ in parser.tags)
    assert any(tag == "meta" and attrs.get("name") == "viewport" for tag, attrs in parser.tags)
