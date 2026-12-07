"""Exercise the real M3U parser: bounded input, escaping and refusal cases."""

import pytest

from custom_components.ottplay import m3u

HEADER = "#EXTM3U\n"


def test_parses_extended_entries_and_keeps_catalogue_order():
    text = (
        HEADER + '#EXTINF:-1 tvg-id="one.tv" tvg-name="One" tvg-logo="http://logo/1.png" '
        'group-title="News",One & <News>\n'
        + "http://stream/1.m3u8\n"
        + "#EXTVLCOPT:http-user-agent=fixture\n"
        + '#EXTINF:0 tvg-id="two.tv",Two\n'
        + "https://stream/2.ts\n"
    )
    channels = m3u.parse(text)
    assert [channel.name for channel in channels] == ["One & <News>", "Two"]
    assert [channel.number for channel in channels] == [1, 2]
    assert channels[0].tvg_id == "one.tv"
    assert channels[0].group == "News"
    assert channels[0].logo == "http://logo/1.png"
    assert channels[0].url == "http://stream/1.m3u8"
    assert channels[1].tvg_name == ""
    assert all(isinstance(channel, m3u.Channel) for channel in channels)


def test_bare_urls_without_extinf_are_refused_not_guessed():
    with pytest.raises(m3u.PlaylistError):
        m3u.parse(HEADER + "http://stream/1.m3u8\n")


def test_skips_malformed_and_unsafe_entries_but_keeps_the_rest():
    text = (
        HEADER
        + "#EXTINF:-1,Missing URL\n"
        + "#EXTINF:-1,Unsafe scheme\n"
        + "javascript:alert(1)\n"
        + "#EXTINF:-1,Credentials\n"
        + "http://user:pw@stream/1\n"
        + "#EXTINF:-1,Relative\n"
        + "/local/file.ts\n"
        + "#EXTINF:-1,Good\n"
        + "http://stream/ok.ts\n"
    )
    channels = m3u.parse(text)
    assert [(channel.name, channel.url) for channel in channels] == [
        ("Good", "http://stream/ok.ts")
    ]


def test_unnamed_entry_is_skipped_rather_than_served_without_a_label():
    text = HEADER + '#EXTINF:-1 tvg-id="x",\nhttp://stream/1.ts\n'
    with pytest.raises(m3u.PlaylistError):
        m3u.parse(text)


def test_duration_and_missing_attributes_are_tolerated():
    text = HEADER + '#EXTINF:-1.5 group-title="Film",Film\nhttp://stream/film.ts\n'
    (channel,) = m3u.parse(text)
    assert channel.name == "Film"
    assert channel.group == "Film"


def test_limits_bound_the_document_and_the_name_fields():
    # Long names are truncated rather than rejected: one oversized label must
    # not discard an otherwise playable channel.
    long_name = "n" * (m3u.MAX_NAME_CHARS + 50)
    channels = m3u.parse(HEADER + f"#EXTINF:-1,{long_name}\nhttp://stream/1.ts\n")
    assert len(channels[0].name) == m3u.MAX_NAME_CHARS

    with pytest.raises(m3u.PlaylistError):
        m3u.parse("x" * (m3u.MAX_PLAYLIST_BYTES + 1))
    with pytest.raises(m3u.PlaylistError):
        m3u.parse(text="")


def test_overlong_lines_are_dropped_without_poisoning_the_next_entry():
    text = (
        HEADER
        + "#EXTINF:-1,"
        + "x" * (m3u.MAX_LINE_CHARS + 1)
        + "\n"
        + "http://stream/1.ts\n"
        + "#EXTINF:-1,After\n"
        + "http://stream/2.ts\n"
    )
    (channel,) = m3u.parse(text)
    assert channel.name == "After"


def test_non_text_input_is_rejected():
    with pytest.raises(m3u.PlaylistError):
        m3u.parse(None)  # type: ignore[arg-type]
