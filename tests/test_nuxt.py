from conftest import fixture_html

from nhaccuatui_downloader.nuxt import parse_nuxt_data, unflatten


def test_parse_fixture_song_payload():
    root = parse_nuxt_data(fixture_html("song.html"))
    assert root is not None
    current = root["data"]["songData"]["current"]
    assert current["key"] == "FAKEKEY1234"
    assert current["name"] == "Bài Hát Mẫu"
    assert current["duration"] == 200
    assert current["album"] == {"name": "Album Mẫu"}
    streams = current["streamURL"]
    assert streams[0]["type"] == "128"
    assert streams[1]["type"] == "320"
    assert current["LyricDetail"]["content"].startswith("Lời bài hát mẫu")


def test_unflatten_tagged_values():
    assert unflatten([["Set", 1, 2], "a", 3]) == ["a", 3]
    assert unflatten([["Date", "2026-01-01T00:00:00Z"]]) == "2026-01-01T00:00:00Z"
    assert unflatten([["Reactive", 1], {"x": 2}, 42]) == {"x": 42}
    assert unflatten([["Map", 1, 2, 3, 4], "k1", "v1", "k2", "v2"]) == {
        "k1": "v1",
        "k2": "v2",
    }
    assert unflatten([["BigInt", "123"]]) == 123
    assert unflatten([["Error", "boom"]]) == "boom"
    assert unflatten([["-0"]]) == 0


def test_unflatten_tolerates_cycles():
    result = unflatten([{"self": 0}])
    assert result["self"] is result


def test_parse_missing_payload_returns_none():
    assert parse_nuxt_data("<html><body>sem nuxt</body></html>") is None
    assert parse_nuxt_data('<script id="__NUXT_DATA__">invalid-json{{{</script>') is None
