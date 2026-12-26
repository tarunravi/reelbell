"""Direct source fixtures. No DNS, HTTP services or torrent clients required."""
from copy import deepcopy
import json
import socket
import ssl
import unittest
import urllib.parse as url
from unittest.mock import patch

from services import Hold
from sources import Sources, _connect, _read

BASE = "https://feed.invalid"
HASH = "abcde12345" * 4
MAGNET = "magnet:?xt=urn:btih:" + HASH


class Store:
    def __init__(self):
        self.records = {}

    def all(self, bucket):
        return deepcopy(self.records.get(bucket, {}))

    def put(self, bucket, ident, row):
        rows = self.records.setdefault(bucket, {})
        if row is None:
            del rows[ident]
        else:
            rows[ident] = deepcopy(row)


def rss(entries):
    return ('<rss xmlns:t="urn:example"><channel>' + ''.join('<item>' + item + '</item>'
            for item in entries) + '</channel></rss>').encode()


class DirectSources(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.sources = Sources(self.store)
        self.ident = self.sources.add(dict(name="Orbit", url=BASE + "/feed?key=opaque", kind="rss"))["id"]
        reader = patch("sources._read", return_value=rss([
            '<title>Polar.Day.S01E03</title><enclosure url="/item.torrent" length="45000"/>',
            '<title>Lights</title><link>https://external.invalid/f.torrent</link>',
        ]))
        self.read = reader.start()
        self.addCleanup(reader.stop)

    def test_source_lifecycle(self):
        changed = self.sources.edit(self.ident, dict(apiKey="sample", name="Studio"))
        self.assertEqual(self.sources.list(), [dict(id=self.ident, name="Studio", enabled=True, kind="rss")])
        for data in [changed, self.sources.list(), self.sources.test(self.ident)]:
            self.assertNotRegex(json.dumps(data), "sample|opaque|url|revision|apiKey")
        self.assertEqual(Sources(self.store).get(self.ident)["apiKey"], "sample")
        self.sources.edit(self.ident, dict(url="https://other.invalid/feed"))
        self.assertEqual(self.sources.get(self.ident)["apiKey"], "")
        self.sources.edit(self.ident, dict(enabled=False))
        with self.assertRaises(Hold):
            self.sources.search(self.ident, "Polar")
        self.assertEqual(self.sources.test(self.ident), {"count": 2})
        self.sources.remove(self.ident)
        self.assertEqual(self.sources.list(), [])
        with self.assertRaises(Hold):
            self.sources.get(self.ident)

    def test_rss_local_search_and_stale_result(self):
        row, = self.sources.search(self.ident, "polar DAY")
        self.assertEqual(row["route"], BASE + "/item.torrent")
        self.assertEqual(row["size"], 45000)
        self.assertEqual(self.sources.feed(self.ident)[1]["route"], "")
        self.read.return_value = b"fixture metadata"
        self.assertEqual(self.sources.fetch(row), self.read.return_value)
        self.assertEqual(self.read.call_args.args[0], row["route"])
        self.read.reset_mock()
        with self.assertRaises(Hold):
            self.sources.validate(dict(row, route=BASE + "/different.torrent"))
        self.sources.edit(self.ident, dict(enabled=False))
        with self.assertRaises(Hold):
            self.sources.validate(row)
        self.sources.edit(self.ident, dict(enabled=True))
        with self.assertRaises(Hold):
            self.sources.fetch(row)
        self.read.assert_not_called()

    def test_feed_template_and_atom(self):
        self.sources.edit(self.ident, dict(kind="atom", url=BASE + "/search?q={query}&k=opaque"))
        self.read.return_value = b'''<feed xmlns="http://www.w3.org/2005/Atom">
            <entry><title>Lights</title><link rel="alternate" href="/details"/>
                <link rel="enclosure" type="application/x-bittorrent" href="/metadata?id=7"
                      length="72000"/></entry></feed>'''
        row, = self.sources.search(self.ident, "sky & sea")
        self.assertEqual(row["route"], BASE + "/metadata?id=7")
        self.assertEqual(row["size"], 72000)
        self.assertEqual(self.read.call_args.args[0], BASE + "/search?q=sky%20%26%20sea&k=opaque")
        self.sources.feed(self.ident)
        self.assertEqual(self.read.call_args.args[0], BASE + "/search?q=&k=opaque")

    def test_torznab(self):
        ident = self.sources.add(dict(name="North", url=BASE + "/api?cat=5000&t=caps",
                                      kind="torznab", apiKey="opaque"))["id"]
        self.read.return_value = rss([
            '<title>Day</title><link>/download?id=7</link><t:attr name="seeders" value="87"/>'
            '<t:attr name="size" value="45000"/>'])
        row, = self.sources.search(ident, "Stars + moons")
        self.assertEqual(row["seeds"], 87)
        self.assertEqual(row["route"], BASE + "/download?id=7")
        self.assertEqual(row["size"], 45000)
        params = url.parse_qs(url.urlsplit(self.read.call_args.args[0]).query)
        self.assertEqual(params, dict(cat=["5000"], t=["search"], limit=["100"],
                                      q=["Stars + moons"], apikey=["opaque"]))

    def test_feed_metadata_fallbacks(self):
        self.read.return_value = rss([
            '<title>One</title><t:contentLength>76633</t:contentLength><size>1.2 GiB</size>'
            f'<t:infoHash>{HASH.upper()}</t:infoHash><t:seeds>8</t:seeds>'
            '<enclosure url="https://other.invalid/item.torrent"/>',
            f'<t:fileName>Two</t:fileName><size>1.2 GiB</size><t:magnetURI>{MAGNET}&amp;dn=extra'
            '&amp;tr=fake</t:magnetURI><link>/html/details</link>',
            f'<title>Three</title><link>/three.torrent</link><infoHash>{HASH}</infoHash>',
            '<title>Four</title><infoHash>unsupported</infoHash>',
        ])
        one, two, three, four = self.sources.feed(self.ident)
        self.assertEqual((one["route"], one["size"], one["seeds"]), (MAGNET, 76633, 8))
        self.assertEqual((two["route"], two["title"], two["size"]), (MAGNET, "Two", 0))
        self.assertEqual(three["route"], BASE + "/three.torrent")
        self.assertEqual(four["route"], "")

    def test_magnet_sanitization(self):
        self.read.return_value = rss([
            f'<title>One</title><link>{MAGNET}&amp;dn=test&amp;tr=fake&amp;xs=opaque</link>',
            f'<title>Two</title><link>{MAGNET}&amp;xt=urn:btih:{HASH}</link>',
            '<title>Three</title><link>magnet:?xt=urn:btih:short</link>',
            f'<title>Four</title><link>magnet:?xt=urn:btmh:{HASH}</link>',
        ])
        one, *others = self.sources.feed(self.ident)
        self.assertEqual(one["route"], MAGNET)
        self.assertEqual(one["size"], 0)
        self.assertTrue(all(not e["route"] for e in others))
        self.read.reset_mock()
        self.sources.validate(one)
        with self.assertRaises(Hold):
            self.sources.fetch(one)
        self.read.assert_not_called()

    def test_errors_never_echo_private_values(self):
        for invalid in [b'<!DOCTYPE x><rss/>', b'malformed', b'<html>private</html>',
                        b'<error description="private"/>', b'<rss/>']:
            self.read.return_value = invalid
            with self.assertRaises(Hold) as error:
                self.sources.test(self.ident)
            self.assertNotRegex(str(error.exception), "private|opaque")

    def test_bad_source_configuration(self):
        for address in ["file:///tmp/test", "http://feed.invalid", "https://localhost",
                        "https://127.0.0.1", "https://[::1]", "https://home.invalid:8082",
                        "https://user:password@feed.invalid", "https://{query}.invalid"]:
            with self.assertRaises(Hold):
                self.sources.edit(self.ident, {"url": address})
        with self.assertRaises(Hold):
            self.sources.add(dict(name="Orbit", kind="rss", url=BASE + "/new"))
        self.read.assert_not_called()

    def test_custom_adapter(self):
        def adapter(source, query, read):
            self.assertEqual(read("/list"), b"fixture response")
            yield dict(title="Orbit", size=66000, link="/metadata")
        self.read.return_value = b"fixture response"
        sources = Sources(self.store, adapters={"custom": adapter})
        sources.edit(self.ident, {"kind": "custom"})
        self.assertEqual(sources.feed(self.ident)[0]["route"], BASE + "/metadata")
        self.assertEqual(self.read.call_args.args[0], BASE + "/list")


class Transport(unittest.TestCase):
    @patch("sources.socket.socket")
    @patch("sources.socket.getaddrinfo")
    def test_resolved_socket(self, resolve, dial):
        result = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443))
        resolve.return_value = [result]
        with self.assertRaises(Hold):
            _connect(("feed.invalid", 443), 5)
        dial.assert_not_called()
        resolve.reset_mock()
        with patch("sources._public", return_value=True):
            self.assertIs(_connect(("feed.invalid", 443), 5), dial.return_value)
        resolve.assert_called_once()
        dial.return_value.connect.assert_called_once_with(result[-1])

    @patch("sources.http.client.HTTPSConnection")
    def test_wrong_protocol_is_actionable(self, connection):
        error = ssl.SSLError()
        error.reason = "WRONG_VERSION_NUMBER"
        connection.return_value.request.side_effect = error
        with self.assertRaisesRegex(Hold, "HTTPS endpoint"):
            _read(BASE + "/?key=opaque", 10)

    @patch("sources.http.client.HTTPSConnection")
    def test_response_bounds_and_status(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.length = 3
        response.getheader.return_value = "identity"
        response.read.return_value = b"abc"
        response.status = 200
        self.assertEqual(_read(BASE, 3), b"abc")
        with self.assertRaises(Hold):
            _read(BASE, 2)
        for code in [302, 403, 429, 503]:
            response.status = code
            with self.assertRaises(Hold) as error:
                _read(BASE + "/?key=opaque", 10)
            self.assertNotIn("opaque", str(error.exception))
