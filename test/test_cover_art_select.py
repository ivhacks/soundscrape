import base64
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from cover_art_select import (
    PREVIEW_MAX_EDGE,
    Candidate,
    CoverArtPick,
    build_cover_prompt_parts,
    choose_best_cover_art,
    preview_for_vision,
)
from google_images_search import MAX_COVER_CANDIDATES, downselect_images


def _image(name):
    with open(f"test/images/{name}", "rb") as f:
        return f.read()


def _png(width, height):
    image = Image.new("RGB", (width, height), (10, 20, 30))
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _pick(index, acceptable, reason):
    return CoverArtPick(index=index, acceptable=acceptable, reason=reason)


def _text_blob(parts):
    texts = []
    for part in parts:
        if part["type"] == "text":
            texts.append(part["text"])
    return "\n".join(texts)


def _image_after_label(parts, label):
    for i, part in enumerate(parts):
        if part["type"] == "text" and part["text"] == label:
            image_part = parts[i + 1]
            url = image_part["image_url"]["url"]
            header, b64 = url.split(",", 1)
            raw = base64.b64decode(b64)
            image = Image.open(BytesIO(raw))
            return image.size, header, raw
    raise AssertionError(f"missing {label}")


class DownselectTests(TestCase):
    def test_downselect_drops_wide_image(self):
        kept = downselect_images([_png(800, 400), _png(400, 400)], None)
        self.assertEqual(len(kept), 1)
        image = Image.open(BytesIO(kept[0]))
        self.assertEqual(image.size, (400, 400))

    def test_downselect_caps_at_highest_resolution(self):
        images = []
        size = 80
        for _ in range(MAX_COVER_CANDIDATES + 4):
            images.append(_png(size, size))
            size += 20
        kept = downselect_images(images, None)
        self.assertEqual(len(kept), MAX_COVER_CANDIDATES)
        widths = []
        for image_bytes in kept:
            widths.append(Image.open(BytesIO(image_bytes)).width)
        self.assertEqual(widths, sorted(widths, reverse=True))
        self.assertEqual(widths[0], 300)
        self.assertEqual(widths[-1], 160)
        self.assertNotIn(80, widths)


class CoverArtSelectTests(TestCase):
    def test_no_candidates(self):
        with self.assertRaises(ValueError):
            choose_best_cover_art([])

    def test_garbage_bytes(self):
        with self.assertRaises(ValueError):
            choose_best_cover_art([b"this is not an image"])

    def test_one_candidate_skips_model(self):
        with patch("cover_art_select.vision_parse") as parse:
            choice = choose_best_cover_art([_image("1.png")])
        parse.assert_not_called()
        self.assertEqual(choice.index, 0)
        self.assertEqual(choice.reason, "only usable candidate")

    def test_one_valid_among_garbage(self):
        with patch("cover_art_select.vision_parse") as parse:
            choice = choose_best_cover_art([b"nope", _image("1.png"), b"also nope"])
        parse.assert_not_called()
        self.assertEqual(choice.index, 1)

    def test_only_cropped_is_used(self):
        with patch("cover_art_select.vision_parse") as parse:
            choice = choose_best_cover_art([_image("1_cropped_non_square.png")])
        parse.assert_not_called()
        self.assertEqual(choice.index, 0)

    def test_cropped_is_not_sent_when_a_square_exists(self):
        images = [
            _image("1_cropped_non_square.png"),
            _image("1_low_res_300x300.png"),
            _image("1.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(2, True, "sharp square"),
        ) as parse:
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 2)
        self.assertEqual(choice.reason, "sharp square")
        parts = parse.call_args.args[0]
        blob = _text_blob(parts)
        self.assertNotIn("819x1024", blob)
        self.assertIn("Candidate 1: 300x300, 172500 bytes", blob)
        self.assertIn("Candidate 2: 1024x1024, 2695881 bytes", blob)

    def test_wide_image_is_dropped_when_a_square_exists(self):
        images = [_png(800, 1000), _png(500, 500), _png(640, 640)]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(1, True, "square"),
        ) as parse:
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 1)
        blob = _text_blob(parse.call_args.args[0])
        self.assertNotIn("800x1000", blob)
        self.assertIn("Candidate 1: 500x500", blob)
        self.assertIn("Candidate 2: 640x640", blob)

    def test_almost_square_is_kept(self):
        images = [_png(900, 1000), _png(1000, 1000)]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(0, True, "close enough"),
        ) as parse:
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 0)
        blob = _text_blob(parse.call_args.args[0])
        self.assertIn("Candidate 0: 900x1000", blob)
        self.assertIn("Candidate 1: 1000x1000", blob)

    def test_degraded_set_sends_true_size_and_file_size(self):
        images = [
            _image("1.png"),
            _image("1_low_res_300x300.png"),
            _image("1_shrunk_blown_up.png"),
            _image("1_lossy_4x.png"),
            _image("1_very_lossy.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(0, True, "clean original"),
        ) as parse:
            choice = choose_best_cover_art(images)

        self.assertEqual(choice.index, 0)
        parts = parse.call_args.args[0]
        blob = _text_blob(parts)
        self.assertIn("Candidate 0: 1024x1024, 2695881 bytes", blob)
        self.assertIn("Candidate 1: 300x300, 172500 bytes", blob)
        self.assertIn("Candidate 2: 1024x1024, 789603 bytes", blob)
        self.assertIn("Candidate 3: 1024x1024, 1715907 bytes", blob)
        self.assertIn("Candidate 4: 1024x1024, 474807 bytes", blob)
        self.assertIs(parse.call_args.args[1], CoverArtPick)

        low_size, low_header, low_raw = _image_after_label(parts, "Candidate 1:")
        self.assertEqual(low_size, (300, 300))
        self.assertEqual(low_header, "data:image/png;base64")
        self.assertEqual(low_raw, images[1])

        original_size, original_header, _ = _image_after_label(parts, "Candidate 0:")
        self.assertLessEqual(original_size[0], PREVIEW_MAX_EDGE)
        self.assertLessEqual(original_size[1], PREVIEW_MAX_EDGE)
        self.assertEqual(original_header, "data:image/png;base64")
        self.assertLess(original_size[0], 1024)

        blown_size, _, _ = _image_after_label(parts, "Candidate 2:")
        self.assertLessEqual(max(blown_size), PREVIEW_MAX_EDGE)

    def test_image_2_preview_is_downscaled_but_prompt_says_1200(self):
        raw = _image("2.png")
        preview, mime = preview_for_vision(raw)
        preview_image = Image.open(BytesIO(preview))
        self.assertEqual(mime, "png")
        self.assertLessEqual(preview_image.width, PREVIEW_MAX_EDGE)
        self.assertLessEqual(preview_image.height, PREVIEW_MAX_EDGE)
        self.assertLess(len(preview), len(raw))

        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(0, True, "big one"),
        ) as parse:
            choose_best_cover_art([raw, _image("2_low_res_300x300.png")])
        blob = _text_blob(parse.call_args.args[0])
        self.assertIn("Candidate 0: 1200x1200, 3138744 bytes", blob)
        self.assertIn("Candidate 1: 300x300, 214327 bytes", blob)

    def test_low_res_preview_is_the_original_file(self):
        raw = _image("1_low_res_300x300.png")
        preview, mime = preview_for_vision(raw)
        self.assertEqual(mime, "png")
        self.assertEqual(preview, raw)

    def test_model_picks_low_res_over_upscale(self):
        images = [
            _image("1_low_res_300x300.png"),
            _image("1_shrunk_blown_up.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(0, True, "300 is sharp, 1024 is mush"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 0)
        self.assertEqual(choice.reason, "300 is sharp, 1024 is mush")

    def test_model_picks_original_when_pixels_tie(self):
        images = [_image("1_shrunk_blown_up.png"), _image("1.png")]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(1, True, "same pixels, the original is sharp"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 1)

    def test_bad_index_falls_back_to_highest_resolution(self):
        images = [
            _image("1_low_res_300x300.png"),
            _image("1_shrunk_blown_up.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(9, True, "nope"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 1)
        self.assertIn("bad index", choice.reason)

    def test_bad_index_same_pixels_uses_larger_file(self):
        images = [_image("1_shrunk_blown_up.png"), _image("1.png")]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(4, True, "nope"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 1)

    def test_rejected_candidates_fall_back_to_highest_resolution(self):
        images = [
            _image("1_low_res_300x300.png"),
            _image("1_very_lossy.png"),
            _image("1_shrunk_blown_up.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(0, False, "all of these look bad"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 2)
        self.assertIn("no acceptable cover", choice.reason)

    def test_vision_error_falls_back_to_highest_resolution(self):
        images = [
            _image("1_lossy_4x.png"),
            _image("2.png"),
        ]
        with patch(
            "cover_art_select.vision_parse",
            side_effect=ValueError("model blew up"),
        ):
            choice = choose_best_cover_art(images)
        self.assertEqual(choice.index, 1)
        self.assertIn("vision failed", choice.reason)

    def test_build_parts_includes_every_degraded_file(self):
        names = [
            "2.png",
            "2_lossy_4x.png",
            "2_low_res_300x300.png",
            "2_shrunk_blown_up.png",
            "2_very_lossy.png",
            "2_cropped_non_square.png",
        ]
        candidates = []
        for index, name in enumerate(names):
            raw = _image(name)
            image = Image.open(BytesIO(raw))
            candidates.append(Candidate(index, raw, image.width, image.height))
        blob = _text_blob(build_cover_prompt_parts(candidates))
        self.assertIn("Candidate 0: 1200x1200, 3138744 bytes", blob)
        self.assertIn("Candidate 1: 1200x1200, 2209402 bytes", blob)
        self.assertIn("Candidate 2: 300x300, 214327 bytes", blob)
        self.assertIn("Candidate 3: 1024x1024, 1039273 bytes", blob)
        self.assertIn("Candidate 4: 1200x1200, 990539 bytes", blob)
        self.assertIn("Candidate 5: 960x1200, 2505722 bytes", blob)

    def test_prompt_rejects_remixes_cover_for_non_remix_track(self):
        raw = _image("1.png")
        image = Image.open(BytesIO(raw))
        candidates = [Candidate(0, raw, image.width, image.height)]
        blob = _text_blob(
            build_cover_prompt_parts(
                candidates,
                artist="Zedd",
                title="Clarity",
                album="Clarity",
                remix=False,
            )
        )
        self.assertIn("Track: Clarity", blob)
        self.assertIn("Artist: Zedd", blob)
        self.assertIn("Album: Clarity", blob)
        self.assertIn("This track is NOT a remix", blob)
        self.assertIn("REMIXES", blob)
        self.assertNotIn("This track IS a remix", blob)

    def test_prompt_prefers_remixes_cover_for_remix_track(self):
        raw = _image("1.png")
        image = Image.open(BytesIO(raw))
        candidates = [Candidate(0, raw, image.width, image.height)]
        blob = _text_blob(
            build_cover_prompt_parts(
                candidates,
                artist="Zedd",
                title="Clarity",
                album="Clarity (Remixes)",
                remix=True,
            )
        )
        self.assertIn("This track IS a remix", blob)
        self.assertIn("Prefer the remix-release cover", blob)
        self.assertNotIn("This track is NOT a remix", blob)

    def test_choose_best_passes_release_context_to_vision(self):
        images = [_image("1_low_res_300x300.png"), _image("1.png")]
        with patch(
            "cover_art_select.vision_parse",
            return_value=_pick(1, True, "original album cover"),
        ) as parse:
            choice = choose_best_cover_art(
                images,
                artist="Zedd",
                title="Clarity",
                album="Clarity",
                remix=False,
            )
        self.assertEqual(choice.index, 1)
        blob = _text_blob(parse.call_args.args[0])
        self.assertIn("Track: Clarity", blob)
        self.assertIn("This track is NOT a remix", blob)
