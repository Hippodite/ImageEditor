"""核心模块的自测（不需要界面，直接 ``python -m unittest`` 跑）。

覆盖：坐标解析、坐标系纠偏、EXIF 写入/读取、格式转换、裁剪、日期、批量流水线。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import (adjust, ai, coords, convert, create, cropimage, exif,  # noqa: E402
                      geocode, imagefile, pipeline)


def make_jpeg(path: Path, size=(1200, 900), color=(120, 150, 130)) -> Path:
    Image.new("RGB", size, color).save(path, format="JPEG", quality=90)
    return path


def make_webp_with_jpg_name(path: Path, size=(800, 600)) -> Path:
    Image.new("RGB", size, (200, 120, 90)).save(path, format="WEBP", quality=90)
    return path


class TestCoords(unittest.TestCase):
    def test_plain_decimal(self):
        self.assertAlmostEqual(coords.parse_coord("27.94757"), 27.94757)
        self.assertAlmostEqual(coords.parse_coord("-116.3581"), -116.3581)

    def test_dms_with_letters(self):
        value = coords.parse_coord("27°56'51.2\"N")
        self.assertAlmostEqual(value, 27 + 56 / 60 + 51.2 / 3600, places=6)
        south = coords.parse_coord("S 33°51'12\"")
        self.assertLess(south, 0)
        east = coords.parse_coord("116°21′29″E")
        self.assertAlmostEqual(east, 116 + 21 / 60 + 29 / 3600, places=6)

    def test_full_width_quotes(self):
        self.assertAlmostEqual(coords.parse_coord("27°56′51.2″"), 27.947555, places=5)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            coords.parse_coord("")
        with self.assertRaises(ValueError):
            coords.parse_coord("abc")

    def test_validate(self):
        with self.assertRaises(ValueError):
            coords.validate(120, 30)

    def test_gcj_round_trip(self):
        lat, lon = 39.908722, 116.397499
        g_lat, g_lon = coords.wgs84_to_gcj02(lat, lon)
        self.assertGreater(abs(g_lat - lat) + abs(g_lon - lon), 0.001)
        back_lat, back_lon = coords.gcj02_to_wgs84(g_lat, g_lon)
        self.assertAlmostEqual(back_lat, lat, places=6)
        self.assertAlmostEqual(back_lon, lon, places=6)

    def test_bd09_round_trip(self):
        lat, lon = 31.2304, 121.4737
        b_lat, b_lon = coords.gcj02_to_bd09(*coords.wgs84_to_gcj02(lat, lon))
        back = coords.to_wgs84(b_lat, b_lon, coords.BD09)
        self.assertAlmostEqual(back[0], lat, places=5)
        self.assertAlmostEqual(back[1], lon, places=5)

    def test_outside_china_is_identity(self):
        self.assertEqual(coords.to_wgs84(48.8584, 2.2945, coords.GCJ02), (48.8584, 2.2945))


class TestExif(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="imgtest_"))

    def test_write_and_read_gps(self):
        path = make_jpeg(self.tmp / "a.jpg")
        exif.write_gps(path, 27.94757, 116.35811)
        info = exif.read_info(path)
        self.assertIsNotNone(info.gps)
        self.assertAlmostEqual(info.gps.lat, 27.94757, places=5)
        self.assertAlmostEqual(info.gps.lon, 116.35811, places=5)
        self.assertEqual(info.gps.datum, "WGS-84")
        self.assertEqual(info.format, "JPEG")

    def test_southern_and_western(self):
        path = make_jpeg(self.tmp / "b.jpg")
        exif.write_gps(path, -33.8568, -70.6321)
        gps = exif.read_info(path).gps
        self.assertLess(gps.lat, 0)
        self.assertLess(gps.lon, 0)
        self.assertAlmostEqual(gps.lat, -33.8568, places=5)

    def test_datetime(self):
        path = make_jpeg(self.tmp / "c.jpg")
        moment = datetime(2019, 5, 4, 7, 6, 5)
        exif.write_datetime(path, moment)
        info = exif.read_info(path)
        self.assertEqual(info.taken_at, "2019:05:04 07:06:05")
        self.assertEqual(info.tag_datetime, "2019:05:04 07:06:05")

    def test_broken_thumbnail_does_not_block(self):
        """真机相机照片的 IFD1 常常是空的，早先 piexif 会因此报 "isn't JPEG"。"""
        path = make_jpeg(self.tmp / "d.jpg")
        import piexif
        broken = {
            "0th": {piexif.ImageIFD.Make: b"NIKON CORPORATION"},
            "Exif": {},
            "GPS": {},
            "1st": {
                piexif.ImageIFD.JPEGInterchangeFormat: 1,
                piexif.ImageIFD.JPEGInterchangeFormatLength: 1,
            },
            "thumbnail": None,
        }
        piexif.insert(piexif.dump(broken), str(path))
        exif.write_gps(path, 27.9472, 116.3581)   # 不应抛异常
        info = exif.read_info(path)
        self.assertIsNotNone(info.gps)
        self.assertAlmostEqual(info.gps.lat, 27.9472, places=5)
        self.assertIn("NIKON", info.camera)

    def test_real_camera_photo(self):
        """用一张真的相机 JPEG 走一遍，防止只在合成图上"测试通过"。"""
        real = Path(r"D:\Hildico\studio\Python\ImageEditor\PhotoLocation_v1.0"
                    r"\PhotoLacation_windows\Blue-throated_macaw_in_flight.jpg")
        if not real.exists():
            self.skipTest("示例相机照片不在本机")
        import shutil
        copy = self.tmp / "real.jpg"
        shutil.copy2(real, copy)
        result = pipeline.apply_location([copy], 27.94757, 116.35811)
        self.assertTrue(result[0].ok, result[0].message)
        info = exif.read_info(copy)
        self.assertAlmostEqual(info.gps.lat, 27.94757, places=5)
        self.assertIn("D3", info.camera)
        self.assertEqual(info.taken_at, "2016:03:22 16:50:12")


class TestImageFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="imgtest_"))

    def test_webp_disguised_as_jpg(self):
        path = make_webp_with_jpg_name(self.tmp / "fake.jpg")
        self.assertEqual(imagefile.true_format(path), "WEBP")
        prepared = imagefile.prepare(path)
        self.assertTrue(prepared.converted)
        self.assertEqual(imagefile.true_format(prepared.work), "JPEG")
        imagefile.cleanup(prepared)

    def test_real_jpeg_not_reencoded(self):
        path = make_jpeg(self.tmp / "real.jpg")
        prepared = imagefile.prepare(path)
        self.assertFalse(prepared.converted)
        self.assertEqual(imagefile.true_format(prepared.work), "JPEG")
        imagefile.cleanup(prepared)

    def test_png_with_alpha_converts(self):
        path = self.tmp / "alpha.png"
        Image.new("RGBA", (100, 100), (255, 0, 0, 128)).save(path)
        prepared = imagefile.prepare(path)
        self.assertTrue(prepared.converted)
        with Image.open(prepared.work) as img:
            self.assertEqual(img.mode, "RGB")
        imagefile.cleanup(prepared)

    def test_backup_once(self):
        path = make_jpeg(self.tmp / "keep.jpg")
        first = imagefile.backup_once(path)
        self.assertTrue(first.exists())
        path.write_bytes(b"changed")
        second = imagefile.backup_once(path)
        self.assertEqual(first, second)
        self.assertNotEqual(first.read_bytes(), b"changed")


class TestCrop(unittest.TestCase):
    def test_crop_size_and_file(self):
        tmp = Path(tempfile.mkdtemp(prefix="imgtest_"))
        source = make_jpeg(tmp / "big.jpg", size=(1000, 800))
        out = tmp / "out.jpg"
        width, height = cropimage.crop_copy(source, (100, 80, 500, 500), out)
        self.assertEqual((width, height), (500, 500))
        with Image.open(out) as img:
            self.assertEqual(img.size, (500, 500))

    def test_box_clamped(self):
        box = cropimage.normalize_box((-50, -50, 2000, 2000), 800, 600)
        self.assertEqual(box[0], 0)
        self.assertEqual(box[1], 0)
        self.assertLessEqual(box[2], 800)
        self.assertLessEqual(box[3], 600)


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pipe_"))

    def test_batch_mixed_formats(self):
        good = make_jpeg(self.tmp / "one.jpg")
        tricky = make_webp_with_jpg_name(self.tmp / "two.jpg")
        results = pipeline.apply_location([good, tricky], 30.123456, 120.654321)
        self.assertTrue(all(r.ok for r in results))
        self.assertTrue(all(r.in_place for r in results))
        self.assertTrue(results[1].converted)
        for path in (good, tricky):
            info = exif.read_info(path)
            self.assertEqual(info.format, "JPEG")
            self.assertAlmostEqual(info.gps.lat, 30.123456, places=5)
            self.assertTrue(Path(str(path) + ".orig").exists())

    def test_date_batch(self):
        paths = [make_jpeg(self.tmp / f"d{i}.jpg") for i in range(3)]
        moment = datetime(2020, 1, 2, 3, 4, 5)
        results = pipeline.apply_datetime(paths, moment)
        self.assertTrue(all(r.ok for r in results))
        for path in paths:
            self.assertEqual(exif.read_info(path).taken_at, "2020:01:02 03:04:05")

    def test_broken_file_reports_error(self):
        broken = self.tmp / "broken.jpg"
        broken.write_bytes(b"not an image at all")
        results = pipeline.apply_location([broken], 1.0, 1.0)
        self.assertFalse(results[0].ok)
        self.assertIn("图片", results[0].message)


# ==========================================================================
# v2.1 新增：查询源 / 调色 / 格式转换 / 图片创作 / AI
# ==========================================================================

from unittest import mock  # noqa: E402


def make_gradient(path: Path, size=(240, 160)) -> Path:
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(size[1]):
        for x in range(size[0]):
            px[x, y] = (x % 256, y % 256, (x + y) % 256)
    img.save(path, format="PNG")
    return path


def make_transparent_png(path: Path, size=(300, 200)) -> Path:
    """透明背景 + 中央一块不透明的红色主体。"""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([100, 40, 200, 190], fill=(220, 30, 30, 255))
    img.save(path, format="PNG")
    return path


class TestGeocodeSources(unittest.TestCase):
    def test_find_latlon_nested(self):
        data = {"data": {"list": [{"latitude": "27.9", "longitude": "116.3"}]}}
        self.assertEqual(geocode.find_latlon(data), (27.9, 116.3))

    def test_find_latlon_none(self):
        self.assertIsNone(geocode.find_latlon({"ok": True, "items": []}))

    def test_custom_url_placeholder(self):
        url = geocode.build_custom_url("https://a.com/s?q={q}&k=1", "西湖")
        self.assertEqual(url, "https://a.com/s?q=%E8%A5%BF%E6%B9%96&k=1")

    def test_amap_requires_key(self):
        with self.assertRaises(ValueError):
            geocode.amap("西湖", "")

    def test_amap_gcj02_converted_to_wgs84(self):
        g_lat, g_lon = coords.wgs84_to_gcj02(27.94757, 116.35811)
        fake = {"status": "1", "geocodes": [{"location": f"{g_lon:.6f},{g_lat:.6f}"}]}
        with mock.patch.object(geocode, "_http_json", return_value=fake):
            lat, lon = geocode.amap("抚州", "testkey")
        self.assertAlmostEqual(lat, 27.94757, places=4)
        self.assertAlmostEqual(lon, 116.35811, places=4)

    def test_custom_source_dispatch(self):
        with mock.patch.object(geocode, "custom", return_value=(30.0, 120.0)) as mocked:
            lat, lon, name = geocode.query_location(
                "西湖", "custom:我的源", custom_sources=[{"name": "我的源", "url": "https://x/{q}"}])
        self.assertEqual((lat, lon, name), (30.0, 120.0, "我的源"))
        mocked.assert_called_once_with("西湖", "https://x/{q}")

    def test_missing_custom_source_reports(self):
        with self.assertRaises(RuntimeError):
            geocode.query_location("西湖", "custom:不存在", custom_sources=[])

    def test_osm_falls_back_to_wikipedia(self):
        with mock.patch.object(geocode, "nominatim", return_value=None), \
                mock.patch.object(geocode, "wikipedia", return_value=(30.25, 120.15)), \
                mock.patch.object(geocode, "deepseek", return_value=None):
            lat, lon, name = geocode.query_location("西湖")
        self.assertEqual(name, "中文维基")
        self.assertEqual((lat, lon), (30.25, 120.15))

    def test_amap_error_status_raises(self):
        with mock.patch.object(geocode, "_http_json", return_value={"status": "0", "info": "INVALID_USER_KEY"}):
            with self.assertRaises(RuntimeError) as ctx:
                geocode.amap("西湖", "bad")
        self.assertIn("INVALID_USER_KEY", str(ctx.exception))

    def test_source_label(self):
        self.assertEqual(geocode.source_label("amap"), "高德地图")
        self.assertEqual(geocode.source_label("custom:我的源"), "我的源")


class TestAdjust(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="adj_"))
        self.source = make_gradient(self.tmp / "g.png")

    def test_exposure_brightens(self):
        with Image.open(self.source) as img:
            before = sum(ImageStat.Stat(img).mean)
            out = adjust.apply_adjust(img, {"exposure": 0.5})
            after = sum(ImageStat.Stat(out).mean)
        self.assertGreater(after, before)

    def test_mono_has_equal_channels(self):
        with Image.open(self.source) as img:
            out = adjust.apply_adjust(img, adjust.PRESETS["mono"][1])
        r, g, b = out.split()
        self.assertEqual(r.tobytes(), g.tobytes())
        self.assertEqual(g.tobytes(), b.tobytes())

    def test_warm_temperature_shifts_channels(self):
        flat = Image.new("RGB", (20, 20), (128, 128, 128))
        warm = adjust.apply_adjust(flat, {"temperature": 1.0}).getpixel((1, 1))
        cool = adjust.apply_adjust(flat, {"temperature": -1.0}).getpixel((1, 1))
        self.assertGreater(warm[0], warm[2])
        self.assertGreater(cool[2], cool[0])

    def test_alpha_channel_is_kept(self):
        rgba = Image.new("RGBA", (40, 40), (200, 100, 50, 128))
        out = adjust.apply_adjust(rgba, {"contrast": 0.2})
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.getpixel((1, 1))[3], 128)

    def test_apply_copy_and_preview(self):
        out = adjust.apply_copy(self.source, {"exposure": 0.3, "sharpen": 0.5}, self.tmp / "out.jpg")
        self.assertTrue(out.exists())
        with Image.open(out) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size, (240, 160))
        uri = adjust.preview_uri(self.source, adjust.PRESETS["film"][1])
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))

    def test_normalize_params_ignores_bad_values(self):
        params = adjust.normalize_params({"exposure": "abc", "brightness": 0.1, "unknown": 9})
        self.assertEqual(params["exposure"], 0.0)
        self.assertAlmostEqual(params["brightness"], 0.1)


class TestConvert(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="conv_"))
        self.source = make_transparent_png(self.tmp / "alpha.png")   # 300×200 RGBA

    def test_all_targets_keep_size(self):
        for target in convert.TARGET_ORDER:
            out = self.tmp / ("out" + convert.TARGETS[target]["ext"])
            path, size = convert.convert_copy(self.source, target, out)
            self.assertGreater(size, 0)
            with Image.open(path) as img:
                self.assertEqual(img.format, target)
                expected = (256, 256) if target == "ICO" else (300, 200)
                self.assertEqual(img.size, expected, target)

    def test_alpha_handling(self):
        for target in ("PNG", "WEBP", "TIFF"):
            out = self.tmp / ("a" + convert.TARGETS[target]["ext"])
            convert.convert_copy(self.source, target, out)
            with Image.open(out) as img:
                self.assertEqual(img.mode, "RGBA", target)
                self.assertEqual(img.getpixel((2, 2))[3], 0, target)
        for target in ("JPEG", "BMP"):
            out = self.tmp / ("b" + convert.TARGETS[target]["ext"])
            convert.convert_copy(self.source, target, out)
            with Image.open(out) as img:
                self.assertEqual(img.mode, "RGB", target)

    def test_png_and_webp_lossless_pixels(self):
        with Image.open(self.source) as src:
            expected = src.convert("RGBA").tobytes()
        for target in ("PNG", "WEBP"):
            out = self.tmp / ("loss" + convert.TARGETS[target]["ext"])
            convert.convert_copy(self.source, target, out)
            with Image.open(out) as img:
                self.assertEqual(img.convert("RGBA").tobytes(), expected, target)

    def test_ico_has_multiple_sizes(self):
        out = self.tmp / "icon.ico"
        convert.convert_copy(self.source, "ICO", out)
        with Image.open(out) as img:
            sizes = img.info.get("sizes") or set()
        self.assertGreaterEqual(len(sizes), 6)
        self.assertIn((256, 256), sizes)
        self.assertIn((16, 16), sizes)

    def test_jpeg_to_jpeg_is_byte_copy(self):
        jpg = self.tmp / "cam.jpg"
        Image.new("RGB", (100, 80), (10, 20, 30)).save(jpg, format="JPEG", quality=90)
        out = self.tmp / "copy.jpg"
        convert.convert_copy(jpg, "JPEG", out)
        self.assertEqual(out.read_bytes(), jpg.read_bytes())

    def test_result_name(self):
        self.assertEqual(convert.result_name("风景.jpg", "PNG"), "风景.png")
        self.assertEqual(convert.human_size(2 * 1048576), "2.00 MB")


class TestCreate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="create_"))
        self.alpha = make_transparent_png(self.tmp / "alpha.png")
        self.photo = make_gradient(self.tmp / "photo.png", size=(400, 200))

    def test_id_photo_sizes(self):
        for key in create.ID_ORDER:
            out, w, h = create.make_id_photo(self.alpha, key, "white", self.tmp / f"{key}.jpg")
            self.assertEqual((w, h), create.ID_SPECS[key]["px"])
            with Image.open(out) as img:
                self.assertEqual(img.format, "JPEG")
                self.assertEqual(img.size, (w, h))

    def test_transparent_image_gets_background_color(self):
        out, _w, _h = create.make_id_photo(self.alpha, "1inch", "blue", self.tmp / "blue.jpg")
        with Image.open(out) as img:
            r, g, b = img.getpixel((3, 3))
        self.assertAlmostEqual(r, 67, delta=14)
        self.assertAlmostEqual(g, 142, delta=14)
        self.assertAlmostEqual(b, 219, delta=14)

    def test_plain_photo_without_alpha_keeps_center(self):
        out, w, h = create.make_id_photo(self.photo, "1inch", "red", self.tmp / "plain.jpg")
        with Image.open(out) as img:
            self.assertEqual(img.size, (w, h))
            # 普通照片不改底色：角落不应变成红色
            r, g, b = img.getpixel((3, 3))
        self.assertFalse(r > 180 and g < 60 and b < 60)

    def test_cutout_callback_enables_background(self):
        def fake_cutout(pil_img):
            rgba = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
            w, h = pil_img.size
            ImageDraw.Draw(rgba).ellipse([w * 0.3, h * 0.1, w * 0.7, h * 0.9], fill=(230, 190, 160, 255))
            return rgba

        out, w, h = create.make_id_photo(self.photo, "2inch", "red", self.tmp / "cut.jpg", cutout=fake_cutout)
        with Image.open(out) as img:
            self.assertEqual(img.size, (w, h))
            r, g, b = img.getpixel((3, 3))
            centre = img.getpixel((w // 2, int(h * 0.5)))
        self.assertGreater(r, 180)
        self.assertLess(g, 60)
        self.assertGreater(centre[0], 150)      # 中间是人像而不是红底

    def test_icon_png_and_ico(self):
        png, ico = create.make_icon(self.photo, self.tmp)
        with Image.open(png) as img:
            self.assertEqual(img.size, (512, 512))
        with Image.open(ico) as img:
            sizes = img.info.get("sizes") or set()
        self.assertIn((256, 256), sizes)
        self.assertIn((16, 16), sizes)


class TestAi(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ai_"))

    def test_capabilities_shape(self):
        caps = ai.capabilities()
        self.assertEqual(set(caps), {"cutout", "erase"})

    def test_erase_removes_box(self):
        img = Image.new("RGB", (400, 300), (30, 90, 180))
        ImageDraw.Draw(img).rectangle([150, 100, 250, 200], fill=(240, 40, 40))
        src = self.tmp / "in.jpg"
        img.save(src, format="JPEG", quality=95)
        out = ai.erase_copy(src, (140, 90, 120, 120), self.tmp / "erased.jpg")
        with Image.open(out) as result:
            self.assertEqual(result.format, "JPEG")
            r, g, b = result.getpixel((200, 150))
        # 红色被抹掉，颜色回到周围蓝色附近
        self.assertLess(r, 80)
        self.assertGreater(b, 140)

    def test_erase_result_name(self):
        self.assertEqual(ai.erase_result_name("a.jpg"), "a_erased.jpg")
        self.assertEqual(ai.cutout_result_name("a.jpg"), "a_cutout.png")

    @unittest.skipUnless(ai.capabilities().get("cutout") and ai.model_ready(), "本机没有 AI 抠图环境/模型")
    def test_cutout_makes_background_transparent(self):
        img = Image.new("RGB", (600, 800), (245, 245, 245))
        draw = ImageDraw.Draw(img)
        draw.ellipse([220, 120, 380, 320], fill=(235, 190, 160))        # 头
        draw.rounded_rectangle([120, 320, 480, 780], radius=80, fill=(60, 90, 140))  # 肩膀
        src = self.tmp / "portrait.jpg"
        img.save(src, format="JPEG", quality=92)
        out = ai.cutout_copy(src, self.tmp / "cut.png")
        with Image.open(out) as result:
            self.assertEqual(result.mode, "RGBA")
            self.assertEqual(result.size, (600, 800))
            self.assertLess(result.getpixel((5, 5))[3], 20)      # 背景透明
            self.assertGreater(result.getpixel((300, 400))[3], 200)  # 主体不透明


if __name__ == "__main__":
    unittest.main(verbosity=2)