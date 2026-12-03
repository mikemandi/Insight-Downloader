import socket
import unittest
from unittest.mock import patch

from urllib3.connection import HTTPSConnection
from urllib3.exceptions import ConnectTimeoutError, NameResolutionError

from app.core.network import MediaYoutubeDL, YouTubeHTTPSConnection, YouTubeHTTPSPool


class YouTubeDnsTests(unittest.TestCase):
    def test_native_dns_is_preferred(self):
        conn = YouTubeHTTPSConnection("www.youtube.com")
        with patch.object(HTTPSConnection, "_new_conn") as native, patch("app.core.network._resolve") as doh:
            self.assertIs(conn._new_conn(), native.return_value)
            doh.assert_not_called()

    def test_dns_failure_connects_to_returned_ip_and_retains_tls_hostname(self):
        host = "rr1---sn-example.googlevideo.com"
        conn = YouTubeHTTPSConnection(host, timeout=5)
        failure = NameResolutionError(host, conn, socket.gaierror(11001, "getaddrinfo failed"))
        with (
            patch.object(HTTPSConnection, "_new_conn", side_effect=failure),
            patch("app.core.network._resolve", return_value=["8.8.8.8"]) as doh,
            patch("app.core.network.create_connection") as connect,
        ):
            self.assertIs(conn._new_conn(), connect.return_value)
            self.assertEqual(doh.call_args.args[:2], (host, 1))
            self.assertEqual(connect.call_args.args[0], ("8.8.8.8", 443))
            self.assertEqual(conn.host, host)

    def test_fallback_is_limited_to_dns_failures_and_supported_hosts(self):
        for host, exception in [
            ("www.youtube.com", ConnectTimeoutError("timeout")),
            ("fakeyoutube.com", NameResolutionError("fakeyoutube.com", None, socket.gaierror())),
        ]:
            with self.subTest(host=host), patch.object(HTTPSConnection, "_new_conn", side_effect=exception):
                with patch("app.core.network._resolve") as doh, self.assertRaises(type(exception)):
                    YouTubeHTTPSConnection(host)._new_conn()
                doh.assert_not_called()

    def test_missing_doh_answer_preserves_original_dns_error(self):
        conn = YouTubeHTTPSConnection("www.youtube.com")
        failure = NameResolutionError(conn.host, conn, socket.gaierror(11001, "getaddrinfo failed"))
        with patch.object(HTTPSConnection, "_new_conn", side_effect=failure), patch(
            "app.core.network._resolve", return_value=[],
        ), self.assertRaises(NameResolutionError) as error:
            conn._new_conn()
        self.assertIs(error.exception, failure)

    def test_proxy_manager_keeps_its_normal_resolution(self):
        with MediaYoutubeDL({"quiet": True}) as ydl:
            handler = ydl._request_director.handlers["Requests"]
            session = handler._create_instance(cookiejar=ydl.cookiejar)
            with session:
                adapter = session.adapters["https://"]
                self.assertIs(adapter.poolmanager.pool_classes_by_scheme["https"], YouTubeHTTPSPool)
                proxy = adapter.proxy_manager_for("http://127.0.0.1:8080")
                self.assertIsNot(proxy.pool_classes_by_scheme["https"], YouTubeHTTPSPool)
