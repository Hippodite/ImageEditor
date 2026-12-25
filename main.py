import re
import json
import os
import threading
import urllib.request
import urllib.parse
from pathlib import Path

import flet as ft
import piexif


# ==================== 坐标解析 ====================

def parse_coord(s: str) -> float:
    s = (s or "").strip().replace("′", "'").replace("″", '"').replace("“", '"').replace("”", '"')
    if not s:
        raise ValueError("坐标为空")

    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        return float(s)

    direction = 1
    upper = s.upper()
    if upper.endswith(("S", "W")) or upper.startswith(("S", "W")):
        direction = -1

    nums = re.findall(r"\d+(?:\.\d+)?", s)
    if not nums:
        raise ValueError(f"无法解析坐标: {s}")

    deg = float(nums[0])
    minutes = float(nums[1]) if len(nums) > 1 else 0.0
    seconds = float(nums[2]) if len(nums) > 2 else 0.0
    val = abs(deg) + minutes / 60.0 + seconds / 3600.0
    return val * direction


def dec_to_dms_rational(val: float):
    val = abs(val)
    deg = int(val)
    rem = (val - deg) * 60.0
    minutes = int(rem)
    sec = (rem - minutes) * 60.0
    sec_num = int(round(sec * 10000))
    return ((deg, 1), (minutes, 1), (sec_num, 10000))


# ==================== 写入 EXIF GPS ====================

def write_gps_to_image(image_path: Path, lat: float, lon: float):
    try:
        exif_dict = piexif.load(str(image_path))
    except Exception:
        exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}

    if not isinstance(exif_dict, dict):
        exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}

    exif_dict.setdefault("GPS", {})

    lat_ref = "N" if lat >= 0 else "S"
    lon_ref = "E" if lon >= 0 else "W"

    exif_dict["GPS"][piexif.GPSIFD.GPSVersionID] = (2, 3, 0, 0)
    exif_dict["GPS"][piexif.GPSIFD.GPSMapDatum] = b"WGS-84"
    exif_dict["GPS"][piexif.GPSIFD.GPSLatitudeRef] = lat_ref.encode("ascii")
    exif_dict["GPS"][piexif.GPSIFD.GPSLatitude] = dec_to_dms_rational(lat)
    exif_dict["GPS"][piexif.GPSIFD.GPSLongitudeRef] = lon_ref.encode("ascii")
    exif_dict["GPS"][piexif.GPSIFD.GPSLongitude] = dec_to_dms_rational(lon)

    piexif.insert(piexif.dump(exif_dict), str(image_path))


# ==================== 地点查询坐标 ====================

def _http_json(url: str, headers=None, timeout=12):
    req = urllib.request.Request(
        url,
        headers=headers or {"User-Agent": "PhotoLocationTool/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def geocode_nominatim(place: str):
    q = urllib.parse.quote(place)
    url = f"https://nominatim.openstreetmap.org/search?format=json&limit=1&accept-language=zh-CN&q={q}"
    data = _http_json(url, headers={"User-Agent": "PhotoLocationTool/1.0 (personal use)"})
    if data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None


def geocode_wikipedia(place: str):
    q = urllib.parse.quote(place)
    url = (
        "https://zh.wikipedia.org/w/api.php?action=query&prop=coordinates"
        f"&titles={q}&format=json&redirects=1"
    )
    data = _http_json(url)
    pages = data.get("query", {}).get("pages", {})
    for _, page in pages.items():
        coords = page.get("coordinates")
        if coords:
            return float(coords[0]["lat"]), float(coords[0]["lon"])
    return None


def geocode_deepseek(place: str):
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return None

    url = "https://api.deepseek.com/chat/completions"
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是地理坐标助手。只返回 JSON，不要解释。"
                    '格式：{"lat": 数字, "lon": 数字}。'
                    "坐标使用 WGS-84。不确定就返回 {\"lat\": null, \"lon\": null}。"
                ),
            },
            {"role": "user", "content": f"地点：{place}"},
        ],
        "temperature": 0,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))

    content = data["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        return None

    obj = json.loads(match.group(0))
    lat, lon = obj.get("lat"), obj.get("lon")
    if lat is None or lon is None:
        return None
    return float(lat), float(lon)


def query_location(place: str):
    place = place.strip()
    if not place:
        raise ValueError("地点不能为空")

    errors = []
    for name, fn in (
        ("OpenStreetMap", geocode_nominatim),
        ("中文维基百科", geocode_wikipedia),
        ("DeepSeek", geocode_deepseek),
    ):
        try:
            result = fn(place)
            if result:
                lat, lon = result
                return lat, lon, name
        except Exception as e:
            errors.append(f"{name}: {e}")

    raise RuntimeError("未查到坐标。\n" + "\n".join(errors))


# ==================== Flet 界面 ====================

def extract_paths(result):
    """兼容 Flet 不同返回结构：FilePickerResultEvent / list[FilePickerFile] / list[str]"""
    if result is None:
        return []

    files = getattr(result, "files", result)
    if not files:
        return []

    paths = []
    for f in files:
        if isinstance(f, str):
            p = f
        elif isinstance(f, Path):
            p = str(f)
        else:
            p = getattr(f, "path", None)
        if p:
            paths.append(Path(p))
    return paths


async def main(page: ft.Page):
    page.title = "Photo-Location"
    page.padding = 16
    page.scroll = ft.ScrollMode.AUTO

    selected_files = []

    # 关键修复：FilePicker 必须在启动时创建并挂载到 page.services，不能临时创建
    file_picker = ft.FilePicker()
    try:
        page.services.append(file_picker)
    except Exception:
        try:
            page.overlay.append(file_picker)
        except Exception:
            pass

    target_text = ft.Text("未选择图片", size=13)
    place_field = ft.TextField(label="按地点查询（如：长白山、天坛）", expand=True)
    lat_field = ft.TextField(label="纬度（十进制或度分秒）", width=260)
    lon_field = ft.TextField(label="经度（十进制或度分秒）", width=260)
    status_text = ft.Text("就绪", color=ft.Colors.BLUE)

    log_list = ft.ListView(expand=True, spacing=4, auto_scroll=True)
    log_box = ft.Container(
        content=log_list,
        height=240,
        padding=10,
        border=ft.Border.all(1, ft.Colors.GREY_400),
        border_radius=8,
    )

    def log(msg: str):
        log_list.controls.append(ft.Text(msg, size=12, selectable=True))
        page.update()

    def apply_selected_files(paths):
        nonlocal selected_files
        if not paths:
            return
        selected_files = paths
        if len(selected_files) == 1:
            target_text.value = str(selected_files[0])
        else:
            target_text.value = f"已选择 {len(selected_files)} 张图片"
        log(f"已选择 {len(selected_files)} 张图片")
        page.update()

    def on_file_pick(e: ft.FilePickerResultEvent):
        paths = extract_paths(e)
        if paths:
            apply_selected_files(paths)

    file_picker.on_result = on_file_pick

    async def pick_files(_):
        try:
            result = await file_picker.pick_files(
                dialog_title="选择图片",
                allow_multiple=True,
                allowed_extensions=["jpg", "jpeg", "tif", "tiff"],
            )
            paths = extract_paths(result)
            if paths:
                apply_selected_files(paths)
        except Exception as e:
            log(f"选择图片出错：{e}")
            page.show_dialog(ft.SnackBar(ft.Text(f"选择图片出错：{e}")))

    def clear_selection(_):
        nonlocal selected_files
        selected_files = []
        target_text.value = "未选择图片"
        page.update()

    def convert_lat(_):
        try:
            lat_field.value = f"{parse_coord(lat_field.value):.6f}"
            page.update()
        except Exception as e:
            page.show_dialog(ft.SnackBar(ft.Text(f"纬度解析失败：{e}")))

    def convert_lon(_):
        try:
            lon_field.value = f"{parse_coord(lon_field.value):.6f}"
            page.update()
        except Exception as e:
            page.show_dialog(ft.SnackBar(ft.Text(f"经度解析失败：{e}")))

    def do_query(_):
        place = (place_field.value or "").strip()
        if not place:
            page.show_dialog(ft.SnackBar(ft.Text("请先输入地点")))
            return

        status_text.value = "查询中..."
        page.update()

        def worker():
            try:
                lat, lon, source = query_location(place)
                lat_field.value = f"{lat:.6f}"
                lon_field.value = f"{lon:.6f}"
                status_text.value = f"已获取（{source}）"
                log(f"地点查询成功 [{source}]：{place} -> {lat:.6f}, {lon:.6f}")
            except Exception as e:
                status_text.value = "查询失败"
                log(f"地点查询失败：{e}")
            page.update()

        threading.Thread(target=worker, daemon=True).start()

    def start_write(_):
        if not selected_files:
            page.show_dialog(ft.SnackBar(ft.Text("请先选择图片")))
            return

        try:
            lat = parse_coord(lat_field.value)
            lon = parse_coord(lon_field.value)
        except Exception as e:
            page.show_dialog(ft.SnackBar(ft.Text(f"坐标错误：{e}")))
            return

        if not (-90 <= lat <= 90):
            page.show_dialog(ft.SnackBar(ft.Text("纬度必须在 -90 到 90 之间")))
            return

        if not (-180 <= lon <= 180):
            page.show_dialog(ft.SnackBar(ft.Text("经度必须在 -180 到 180 之间")))
            return

        lat_field.value = f"{lat:.6f}"
        lon_field.value = f"{lon:.6f}"
        page.update()

        files = list(selected_files)

        def worker():
            log(f"开始处理 {len(files)} 张图片...")
            ok = 0
            fail = 0
            for i, p in enumerate(files, 1):
                try:
                    if p.suffix.lower() not in {".jpg", ".jpeg", ".tif", ".tiff"}:
                        raise ValueError("不支持的格式")
                    if not p.exists():
                        raise FileNotFoundError(f"文件不存在：{p}")
                    write_gps_to_image(p, lat, lon)
                    ok += 1
                    log(f"[{i}/{len(files)}] 成功：{p}")
                except Exception as e:
                    fail += 1
                    log(f"[{i}/{len(files)}] 失败：{p} -> {e}")
            log(f"完成：成功 {ok}，失败 {fail}")

        threading.Thread(target=worker, daemon=True).start()

    page.add(
        ft.Text("图片 GPS 写入工具", size=22, weight=ft.FontWeight.BOLD),
        ft.Row(
            [
                ft.Button("选择单张/多张图片", on_click=pick_files),
                ft.Button("清除选择", on_click=clear_selection),
            ]
        ),
        target_text,
        ft.Row([place_field, ft.Button("查询坐标", on_click=do_query)]),
        status_text,
        ft.Row([lat_field, ft.Button("转十进制", on_click=convert_lat)]),
        ft.Row([lon_field, ft.Button("转十进制", on_click=convert_lon)]),
        ft.Button(
            "开始写入 GPS",
            on_click=start_write,
            bgcolor=ft.Colors.BLUE,
            color=ft.Colors.WHITE,
        ),
        log_box,
    )


if __name__ == "__main__":
    ft.run(main)
