"""把生成图去水印、统一尺寸，然后逐张上传七牛，产出 name -> url 的映射

跑完会在 img_out/urls.json 里留下 {"p01": "http://...", "b01": "...", "c01": "..."}，
seed 脚本读它来填 cover_url / image_url。
"""
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path("/Users/liujiaqiang/Desktop/AI_project/云东AI购/yd_ai_shop")
SRC = ROOT / ".backup/img_gen"
DST = ROOT / ".backup/img_out"
DST.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(ROOT / "backend"))
from app.utils.qiniu_upload import upload_image  # noqa: E402

# 文件名 -> 资源编号。同秒并发会把文件名撞掉，所以这里按生成顺序手工登记。
GOODS = {
    "p01": SRC / "Professional_e_commerce_produc_2026-10-20T13-05-32.png",
    "p02": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-04.png",
    "p03": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-02.png",
    "p04": SRC / "Professional_e_commerce_produc_2026-10-20T13-05-59.png",
    "p05": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-01.png",
    "p06": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-36.png",
    "p07": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-37.png",
    "p08": SRC / "Professional_e_commerce_produc_2026-10-20T13-06-39.png",
    "p09": SRC / "p13/Professional_e_commerce_produc_2026-10-20T13-07-08.png",
    "p10": SRC / "p13/Professional_e_commerce_produc_2026-10-20T13-07-11.png",
    "p11": SRC / "p13/Professional_e_commerce_produc_2026-10-20T13-07-10.png",
    "p12": SRC / "p12/Professional_e_commerce_produc_2026-10-20T13-07-49.png",
    "p13": SRC / "p13/Professional_e_commerce_produc_2026-10-20T13-07-13.png",
    "p14": SRC / "p14/Professional_e_commerce_produc_2026-10-20T13-08-03.png",
    "p15": SRC / "p15/Professional_e_commerce_produc_2026-10-20T13-08-17.png",
    "p16": SRC / "p16/Professional_e_commerce_produc_2026-10-20T13-08-31.png",
    "p17": SRC / "p17/Professional_e_commerce_produc_2026-10-20T13-08-46.png",
    "p18": SRC / "p18/Professional_e_commerce_produc_2026-10-20T13-08-58.png",
    "p19": SRC / "p19/Professional_e_commerce_produc_2026-10-20T13-09-16.png",
    "p20": SRC / "p20/Professional_e_commerce_produc_2026-10-20T13-09-32.png",
    "p21": SRC / "p21/Professional_e_commerce_produc_2026-10-20T13-09-46.png",
    "p22": SRC / "p22/Professional_e_commerce_produc_2026-10-20T13-09-59.png",
    "p23": SRC / "p23/Professional_e_commerce_produc_2026-10-20T13-10-14.png",
    "p24": SRC / "p24/Professional_e_commerce_produc_2026-10-20T13-10-28.png",
}
BANNERS = {
    "b01": ("13-10-43", "red"),
    "b02": ("13-10-58", "tech"),
    "b03": ("13-11-12", "fashion"),
    "b04": ("13-11-30", "home"),
    "b05": ("13-11-45", "beauty"),
    "b06": ("13-11-59", "fresh"),
    "b07": ("13-12-11", "sports"),
    "b08": ("13-12-30", "member"),
}
ICONS = {
    "c01": "13-12-45",
    "c02": "13-13-02",
    "c03": "13-13-15",
    "c04": "13-13-33",
    "c05": "13-13-50",
    "c06": "13-14-03",
}


def clean_watermark(img: Image.Image) -> Image.Image:
    w, h = img.size
    box_w, box_h = int(w * 0.28), int(h * 0.085)
    src = img.crop((w - box_w, h - box_h * 2, w, h - box_h))
    img.paste(src, (w - box_w, h - box_h))
    return img


def render(src: Path, size, out: Path, quality=88):
    img = clean_watermark(Image.open(src).convert("RGB"))
    tw, th = size
    ratio = max(tw / img.width, th / img.height)
    img = img.resize((round(img.width * ratio), round(img.height * ratio)), Image.LANCZOS)
    left, top = (img.width - tw) // 2, (img.height - th) // 2
    img.crop((left, top, left + tw, top + th)).save(out, "JPEG", quality=quality, optimize=True)


def main():
    jobs = []
    for name, path in GOODS.items():
        jobs.append((name, path, (800, 800), "yd_ai_shop/goods"))
    for name, (ts, _) in BANNERS.items():
        jobs.append((name, SRC / name / f"Wide_e_commerce_promotional_ba_2026-10-20T{ts}.png", (1600, 800), "yd_ai_shop/banners"))
    for name, ts in ICONS.items():
        jobs.append((name, SRC / name / f"Flat_3D_icon_illustration_for__2026-10-20T{ts}.png", (400, 400), "yd_ai_shop/categories"))

    urls, failed = {}, []
    for name, path, size, prefix in jobs:
        if not path.exists():
            failed.append(f"{name}: 源文件不存在 {path}")
            continue
        out = DST / f"{name}.jpg"
        try:
            render(path, size, out)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name}: 处理失败 {exc}")
            continue
        try:
            res = upload_image(out.read_bytes(), "image/jpeg", prefix=prefix)
            urls[name] = res["url"]
            print(f"{name} ok  {out.stat().st_size // 1024}KB  {res['url']}")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name}: 上传失败 {exc}")

    (DST / "urls.json").write_text(json.dumps(urls, ensure_ascii=False, indent=1))
    print(f"\n成功 {len(urls)} / {len(jobs)}")
    if failed:
        print("失败：")
        for f in failed:
            print("  ", f)


if __name__ == "__main__":
    main()
