"""Tes parsing JPEG dan konversi warna."""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from master.frames import decode_rgb, jpeg_size, rgb_to_nv12


def make_jpeg(width, height, color=(120, 60, 200)):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


@pytest.mark.parametrize("size", [(64, 48), (1280, 720), (1920, 1080)])
def test_jpeg_size(size):
    assert jpeg_size(make_jpeg(*size)) == size


def test_jpeg_size_rejects_non_jpeg():
    assert jpeg_size(b"bukan jpeg") == (0, 0)
    assert jpeg_size(b"") == (0, 0)


def test_decode_rgb_letterbox():
    image = np.asarray(decode_rgb(make_jpeg(100, 100, (255, 0, 0)), 320, 180))
    assert image.shape == (180, 320, 3)
    assert image.dtype == np.uint8
    # tengah = isi gambar, pinggir kiri atas = letterbox hitam
    assert tuple(image[90, 160])[0] > 200
    assert tuple(image[0, 0]) == (0, 0, 0)


def test_decode_rgb_mirror():
    jpeg = make_jpeg(64, 64, (255, 0, 0))
    plain = np.asarray(decode_rgb(jpeg, 64, 64))
    mirrored = np.asarray(decode_rgb(jpeg, 64, 64, mirror=True))
    assert plain.shape == mirrored.shape


def test_rgb_to_nv12_length_and_black():
    nv12 = rgb_to_nv12(np.zeros((720, 1280, 3), dtype=np.uint8))
    assert len(nv12) == 1280 * 720 * 3 // 2
    y_plane = np.frombuffer(nv12[: 1280 * 720], dtype=np.uint8)
    chroma = np.frombuffer(nv12[1280 * 720 :], dtype=np.uint8)
    assert y_plane.min() == 16 and y_plane.max() == 16
    assert chroma.min() == 128 and chroma.max() == 128


def test_rgb_to_nv12_white_and_odd_size():
    nv12 = rgb_to_nv12(np.full((480, 854, 3), 255, dtype=np.uint8))
    y_plane = np.frombuffer(nv12[: 854 * 480], dtype=np.uint8)
    assert y_plane.min() >= 234
    with pytest.raises(ValueError):
        rgb_to_nv12(np.zeros((481, 1280, 3), dtype=np.uint8))
