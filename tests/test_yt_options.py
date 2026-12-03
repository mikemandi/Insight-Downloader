import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.yt_options import common_options, friendly_error


class YouTubeOptionsTests(unittest.TestCase):
    def test_only_installed_engines_and_bundled_fallback_are_enabled(self):
        install = Path.cwd() / "tools"
        bundled = Path.cwd() / "bin" / "qjs.exe"
        suffix = ".exe" if os.name == "nt" else ""

        def find_executable(executable, directories):
            self.assertEqual(directories, [str(install)])
            return str(install / executable) if executable == "node" + suffix else ""

        with (
            patch("os.get_exec_path", return_value=[".", "", str(install)]),
            patch("app.core.yt_options.QStandardPaths.findExecutable", side_effect=find_executable),
            patch("app.core.yt_options.find_qjs", return_value=bundled),
        ):
            options = common_options("https://youtu.be/example")
            self.assertEqual(options["js_runtimes"], {
                "node": {"path": str(install / ("node" + suffix))},
                "quickjs": {"path": str(bundled)},
            })

    def test_relative_path_does_not_trigger_a_search_in_the_working_directory(self):
        with (
            patch("os.get_exec_path", return_value=[".", "bin"]),
            patch("app.core.yt_options.QStandardPaths.findExecutable") as find,
            patch("app.core.yt_options.find_qjs", return_value=Path("bundle") / "qjs.exe"),
        ):
            self.assertEqual(list(common_options("https://youtube.com/watch?v=id")["js_runtimes"]), ["quickjs"])
            find.assert_not_called()

    def test_network_errors_explain_what_to_retry(self):
        for error, expected in (
            ("ReadTimeoutError: HTTPSConnectionPool: Read timed out.", "Сервер долго не отвечал"),
            ("ConnectionResetError: [WinError 10054]", "Соединение с сервером прервалось"),
            ("Remote end closed connection without response", "Соединение с сервером прервалось"),
        ):
            with self.subTest(error=error):
                self.assertIn(expected, friendly_error(error))
