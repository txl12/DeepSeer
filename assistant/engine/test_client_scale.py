"""Synthetic frames only. No desktop capture or input."""
import unittest

import vision
from client_scale import normalize_frame, physical_point, supported


SIZES = ((1280, 720), (1360, 765), (1440, 810), (1536, 864), (1600, 900))


class ClientScaleTests(unittest.TestCase):
    def test_only_integer_client_sizes_in_the_allowlist(self):
        for size in SIZES:
            self.assertTrue(supported(size))
            self.assertTrue(supported(list(size)))
        for invalid in (None, 1, (), (1280,), (1280, 720, 0), (1280.0, 720),
                        (1280, 719), (1366, 768), (1920, 1080), (800, 450), ([1280], 720)):
            with self.subTest(size=invalid):
                self.assertFalse(supported(invalid))
                with self.assertRaises(ValueError):
                    physical_point(invalid, (0, 0))

    def test_edges_centers_and_clicks(self):
        for w, h in SIZES:
            self.assertEqual(physical_point((w, h), (0, 0)), (0, 0))
            self.assertEqual(physical_point((w, h), (1599, 899)), (w - 1, h - 1))
            self.assertEqual(physical_point((w, h), (800, 450)), (w // 2, h // 2))
        for xy, expected in [((1398, 645), (1118, 516)), ((903, 609), (722, 487)),
                             ((800, 608), (640, 486)), ((1267, 833), (1014, 666))]:
            self.assertEqual(physical_point((1280, 720), xy), expected)
            self.assertEqual(physical_point(vision.SIZE, xy), xy)

    def test_bad_points_never_clamped_into_button(self):
        for point in (None, (0,), (0, 1, 2), (True, 1), (0, 1.0), ('1', 0),
                      (-1, 0), (1, -1), (1600, 899), (1599, 900)):
            with self.subTest(point=point), self.assertRaises(ValueError):
                physical_point((1280, 720), point)


class FrameScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            # The packaged runtime adds its private Pillow path in View().
            vision.View().close()
            from PIL import Image
        except ImportError as error:
            raise unittest.SkipTest('Pillow is required for synthetic frames') from error
        cls.image = Image

    def test_original_size_is_an_identity_even_when_black(self):
        native = self.image.new('RGB', vision.SIZE)
        self.assertIs(normalize_frame(native), native)

    def test_mismatched_frame_rejected(self):
        for image in (None, self.image.new('RGB', (1280, 721), 'white')):
            with self.assertRaises(ValueError):
                normalize_frame(image)

    def test_each_black_border_fails_closed(self):
        for box in ((0, 0, 1280, 6), (0, 719, 1280, 720), (0, 0, 16, 720),
                    (1279, 0, 1280, 720)):
            with self.subTest(box=box):
                frame = self.image.new('RGBA', (1280, 720), 'white')
                frame.paste((0, 0, 0, 255), box)
                with self.assertRaises(ValueError):
                    normalize_frame(frame)

    def test_synthetic_markers_align_with_vision_after_resize(self):
        for size in SIZES:
            frame = self.image.new('RGB', size, '#183462')
            frame.paste('black', (0, 0, 20, 20))
            points = [(1398, 645), (903, 609), (1267, 833), (132, 796)]
            for point in points:
                x, y = physical_point(size, point)
                frame.paste('white', (x - 3, y - 3, x + 4, y + 4))
            normalized = normalize_frame(frame)
            self.assertEqual(normalized.size, vision.SIZE)
            for point in points:
                self.assertEqual(normalized.getpixel(point), (255, 255, 255))
