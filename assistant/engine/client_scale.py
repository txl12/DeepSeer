"""Map a whole, unpadded Seer client to and from the 1600x900 vision grid."""

BASE = (1600, 900)
SIZES = (BASE, (1536, 864), (1440, 810), (1360, 765), (1280, 720))


def _pair(value):
    return (isinstance(value, (tuple, list)) and len(value) == 2
            and all(type(n) is int for n in value))


def supported(size):
    return _pair(size) and tuple(size) in SIZES


def physical_point(size, xy):
    """Find the client pixel containing the normalized pixel's center."""
    if (not supported(size) or not _pair(xy)
            or any(n < 0 or n >= limit for n, limit in zip(xy, BASE))):
        raise ValueError('Invalid game client size or reference point')
    return tuple((2 * n + 1) * edge // (2 * limit)
                 for n, edge, limit in zip(xy, size, BASE))


def normalize_frame(image):
    """Reject padding rather than stretching it into the button geometry."""
    size = getattr(image, 'size', None)
    if not supported(size):
        raise ValueError('Unsupported game client size')
    if tuple(size) == BASE:
        return image

    # View initializes the private Pillow installation only on Windows.
    from PIL import Image
    if image.mode != 'RGB':
        image = image.convert('RGB')
    w, h = size
    edges = ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h))
    if any(image.crop(box).getbbox() is None for box in edges):
        raise ValueError('Black border on game client')
    return image.resize(BASE, Image.Resampling.BICUBIC)
