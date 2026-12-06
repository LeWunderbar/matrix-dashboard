import configparser
from io import BytesIO
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from apps_v2.spotify_player import SpotifyScreen
from InputStatus import InputStatusEnum


class SpotifyPlayerTests(unittest.TestCase):
    def setUp(self):
        config = configparser.ConfigParser()
        config["System"] = {"canvas_width": "64", "canvas_height": "32"}
        self.config = config

    def test_album_art_download_does_not_block_render(self):
        started = threading.Event()
        release = threading.Event()
        fetch_finished = threading.Event()
        render_finished = threading.Event()
        result = []

        class SpotifyStub:
            def getCurrentPlayback(self):
                return ("Artist", "Track", "https://example.test/art", True, 100, 1000)

        art_bytes = BytesIO()
        Image.new("RGB", (2, 2), (10, 20, 30)).save(art_bytes, format="PNG")

        def fetch_art(*args, **kwargs):
            started.set()
            release.wait()
            fetch_finished.set()
            response = Mock()
            response.content = art_bytes.getvalue()
            return response

        screen = SpotifyScreen(self.config, {"spotify": SpotifyStub()}, {})

        def render():
            result.append(screen.generate(True, InputStatusEnum.NOTHING))
            render_finished.set()

        try:
            with patch("apps_v2.spotify_player.requests.get", side_effect=fetch_art):
                render_thread = threading.Thread(target=render, daemon=True)
                render_thread.start()
                self.assertTrue(started.wait(1))
                rendered_before_download = render_finished.wait(0.5)
        finally:
            release.set()

        self.assertTrue(rendered_before_download)
        self.assertTrue(fetch_finished.wait(1))
        self.assertEqual(result[0].size, (64, 32))

    def test_old_album_art_stays_visible_until_new_art_loads(self):
        started = threading.Event()
        release = threading.Event()
        art_bytes = BytesIO()
        Image.new("RGB", (2, 2), (10, 20, 30)).save(art_bytes, format="PNG")

        class SpotifyStub:
            def getCurrentPlayback(self):
                return ("Artist", "New Track", "https://example.test/new-art", True, 100, 1000)

        def fetch_art(*args, **kwargs):
            started.set()
            release.wait()
            response = Mock()
            response.content = art_bytes.getvalue()
            return response

        screen = SpotifyScreen(self.config, {"spotify": SpotifyStub()}, {})
        screen.current_art_url = "https://example.test/old-art"
        screen.current_art_img = Image.new("RGB", (32, 32), (200, 0, 0))

        try:
            with patch("apps_v2.spotify_player.requests.get", side_effect=fetch_art):
                frame = screen.generate(True, InputStatusEnum.NOTHING)
                self.assertTrue(started.wait(1))
                self.assertEqual(frame.getpixel((1, 1)), (200, 0, 0))
                release.set()

                for _ in range(100):
                    if screen.current_art_img.getpixel((1, 1)) == (10, 20, 30):
                        break
                    time.sleep(0.01)
                self.assertEqual(screen.current_art_img.getpixel((1, 1)), (10, 20, 30))
        finally:
            release.set()

    def test_playback_control_does_not_block_render(self):
        started = threading.Event()
        release = threading.Event()
        render_finished = threading.Event()
        result = []

        class SpotifyStub:
            def getCurrentPlayback(self):
                return ("Artist", "Track", None, True, 100, 1000)

            def pause_playback(self):
                started.set()
                release.wait()

        screen = SpotifyScreen(self.config, {"spotify": SpotifyStub()}, {})
        screen.control_mode = True
        screen.is_playing = True

        def render():
            result.append(screen.generate(True, InputStatusEnum.SINGLE_PRESS))
            render_finished.set()

        try:
            render_thread = threading.Thread(target=render, daemon=True)
            render_thread.start()
            self.assertTrue(started.wait(1))
            rendered_before_action = render_finished.wait(0.5)
        finally:
            release.set()

        self.assertTrue(rendered_before_action)
        self.assertEqual(result[0].size, (64, 32))


if __name__ == "__main__":
    unittest.main()
