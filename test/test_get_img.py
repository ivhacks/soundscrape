from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image
import pytest

from get_img_bandcamp import get_image_bandcamp
from get_img_beatport import get_image_beatport
from get_img_deezer import get_image_deezer
from get_img_facebook import get_image_facebook
from get_img_genius import get_image_genius
from get_img_instagram import get_image_instagram
from get_img_soundcloud import get_image_soundcloud
from get_img_spotify import get_image_spotify
from get_img_threads import get_image_threads
from get_img_x import get_image_x
from img_diff import image_difference
from stealth_driver import create_stealth_driver


@pytest.mark.xdist_group(name="get_img")
class GetImageTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = create_stealth_driver(headless=True)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "driver"):
            cls.driver.quit()

    def test_soundcloud_nolimit(self):
        result = get_image_soundcloud(
            "https://soundcloud.com/knock2music/knock2-lauren-larue-nolimit-1"
        )

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)

    def test_soundcloud_original_not_thumbnail(self):
        # the page only links the 500x500 thumb, this upload is 1080x1080
        result = get_image_soundcloud("https://soundcloud.com/sumantclub/alive")
        self.assertEqual(Image.open(BytesIO(result)).size, (1080, 1080))

    def test_bandcamp_beyond(self):
        result = get_image_bandcamp(
            "https://jousboxx.bandcamp.com/track/beyond-featuring-joelle-j"
        )

        with open("test/beyond.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)

    def test_bandcamp_original_not_popup(self):
        # the popup (_10) is capped at 1200x1200, this upload is 3000x3000
        result = get_image_bandcamp("https://bonobomusic.bandcamp.com/album/fragments")
        self.assertEqual(Image.open(BytesIO(result)).size, (3000, 3000))

    def test_spotify_full_size(self):
        # oembed only gives the 300x300 thumb, this cover's original is 1500x1500
        result = get_image_spotify(
            "https://open.spotify.com/track/6WkJ2OK163XXS2oARUC9JM"
        )
        self.assertEqual(Image.open(BytesIO(result)).size, (1500, 1500))

    def test_deezer_track_and_album(self):
        # the api caps at 1000x1000, the cdn serves this cover at 1800x1800
        for link in [
            "https://www.deezer.com/track/3135556",
            "https://www.deezer.com/album/302127",
        ]:
            result = get_image_deezer(link)
            self.assertEqual(Image.open(BytesIO(result)).size, (1800, 1800))

    def test_beatport_feel_u_luv_me(self):
        result = get_image_beatport(
            "https://www.beatport.com/track/feel-u-luv-me/19431109"
        )

        with open("test/test_art/knock2_feel_u_luv_me.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)
        # 0x0 is the original upload, not the 500x500 the page shows
        self.assertEqual(Image.open(BytesIO(result)).size, (1400, 1400))

    def test_x_nolimit(self):
        result = get_image_x("https://x.com/Knock2Music/status/1867292451918295158")

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()

        self.assertLessEqual(image_difference(result, expected), 2)

    def test_instagram_nolimit_post(self):
        # IG carousel/timing is flaky under parallel chrome load; retry real fetch
        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        last_diff = 999
        for _ in range(3):
            result = get_image_instagram("https://www.instagram.com/p/DDfmurKTFC5/")
            last_diff = image_difference(result, expected)
            if last_diff <= 2:
                break
        self.assertLessEqual(last_diff, 2)

    def test_facebook_nolimit_post(self):
        result = get_image_facebook(
            "https://www.facebook.com/photo.php?fbid=702833892070592&id=100070319619722&set=a.247825724238080",
            driver=self.driver,
        )

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)

    def test_genius_nolimit_album(self):
        result = get_image_genius("https://genius.com/albums/Knock2/Nolimit")

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)

    def test_genius_dance_or_dead_song(self):
        result = get_image_genius(
            "https://genius.com/Knock2-and-milli-dance-or-dead-lyrics"
        )

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)

    def test_threads_nolimit_post(self):
        result = get_image_threads(
            "https://www.threads.com/@coverartmatters/post/DFBRbWGRqjO",
            driver=self.driver,
        )

        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        self.assertLessEqual(image_difference(result, expected), 2)


class SpotifyOembedTests(TestCase):
    """offline checks for oembed responses without a usable thumbnail"""

    link = "https://open.spotify.com/track/2zlDtXQorGWTSTyxuZvOxM"
    thumb = "https://image-cdn-fa.spotifycdn.com/image/ab67616d00001e027b3e13a4e21a128c0d04c789"

    @staticmethod
    def _response(status=200, payload=None, text="", content=b""):
        resp = Mock()
        resp.ok = status == 200
        resp.status_code = status
        resp.text = text
        resp.content = content
        if payload is None:
            resp.json.side_effect = ValueError("no json")
        else:
            resp.json.return_value = payload
        return resp

    def test_oembed_thumbnail(self):
        responses = [
            self._response(
                payload={"title": "dance or dead", "thumbnail_url": self.thumb}
            ),
            self._response(content=b"cover"),
        ]
        with patch("get_img_spotify.requests.get", side_effect=responses) as get:
            self.assertEqual(get_image_spotify(self.link), b"cover")
        self.assertEqual(
            get.call_args_list[1].args[0],
            "https://i.scdn.co/image/ab67616d000082c17b3e13a4e21a128c0d04c789",
        )

    def test_missing_thumbnail_falls_back_to_embed_page(self):
        embed = '<script>{"sources":[{"url":"https://image-cdn-fa.spotifycdn.com/image/ab67616d00001e027b3e13a4e21a128c0d04c789"}]}</script>'
        responses = [
            self._response(payload={"title": "dance or dead"}),
            self._response(text=embed),
            self._response(content=b"cover"),
        ]
        with patch("get_img_spotify.requests.get", side_effect=responses) as get:
            self.assertEqual(get_image_spotify(self.link), b"cover")
        self.assertEqual(
            get.call_args_list[1].args[0],
            "https://open.spotify.com/embed/track/2zlDtXQorGWTSTyxuZvOxM",
        )

    def test_error_responses_raise_value_error(self):
        # 404 / non-json / no cover anywhere must raise ValueError, which
        # google_images_search.download_images catches, never KeyError
        for oembed in [
            self._response(status=404, text="upstream request timeout"),
            self._response(text="<html>error</html>"),
            self._response(payload={"thumbnail_url": None}),
            self._response(payload=[]),
        ]:
            responses = [oembed, self._response(status=404), self._response(text="")]
            with patch("get_img_spotify.requests.get", side_effect=responses):
                with self.assertRaises(ValueError):
                    get_image_spotify(self.link)
