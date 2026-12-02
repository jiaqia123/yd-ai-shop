"""
FastAPI + 七牛云 Kodo：最简单的图片上传示例（单文件、面向过程）

安装依赖：
    pip install fastapi uvicorn python-multipart qiniu

运行：
    uvicorn learn.七牛云对象存储Kodo:app --reload
    # 或在 learn 目录下：
    # uvicorn 七牛云对象存储Kodo:app --reload

然后浏览器打开 http://127.0.0.1:8000/ 即可上传图片。
"""
# fastapi 实现最简单的七牛云图片上传功能    尽量在一个文件中面向过程去写 实在不行 2个也行吧 再多问我一下
# 切记ai写完你需要改
# QINIU_ACCESS_KEY：BhSXix09hwXA6aWq3whRXM2fkSGrhuFU4UQL53II
# QINIU_SECRET_KEY：19ljPoG-ZKWTyIZSl2Xt8yb1dBNHSUwEqKID6mFq
# QINIU_BUCKET：yundong-ai
# QINIU_DOMAIN：tn70yrboe.hd-bkt.clouddn.com
import os
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from qiniu import Auth, put_data
from dotenv import load_dotenv
load_dotenv()

# ========== 七牛云配置（改成你自己的）==========
ACCESS_KEY = os.getenv("QINIU_ACCESS_KEY")
SECRET_KEY = os.getenv("QINIU_SECRET_KEY")
BUCKET_NAME = os.getenv("QINIU_BUCKET")
# 绑定的 CDN/自定义域名，不要末尾斜杠，例如 https://cdn.example.com
DOMAIN = os.getenv("QINIU_DOMAIN")

# 允许的图片类型
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}

app = FastAPI(title="七牛云图片上传")
auth = Auth(ACCESS_KEY, SECRET_KEY)

@app.get("/", response_class=HTMLResponse)
def index():
    """简单上传页，方便本地试一下。"""
    return """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <title>七牛云图片上传</title>
  <style>
    body { font-family: sans-serif; max-width: 480px; margin: 40px auto; }
    img { max-width: 100%; margin-top: 16px; }
  </style>
</head>
<body>
  <h1>上传图片到七牛云</h1>
  <form id="f">
    <input type="file" name="file" accept="image/*" required />
    <button type="submit">上传</button>
  </form>
  <pre id="out"></pre>
  <img id="preview" alt="" />
  <script>
    document.getElementById("f").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const res = await fetch("/upload", { method: "POST", body: fd });
      const data = await res.json();
      document.getElementById("out").textContent = JSON.stringify(data, null, 2);
      if (data.url) document.getElementById("preview").src = data.url;
    };
  </script>
</body>
</html>
"""

@app.post("/upload")
async def upload_image(file: UploadFile = File(...)):
    """接收一张图片，上传到七牛，返回可访问 URL。"""
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的类型: {file.content_type}")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")

    # 用 uuid + 原扩展名，避免重名覆盖
    ext = Path(file.filename or "img.jpg").suffix.lower() or ".jpg"
    key = f"uploads/{uuid.uuid4().hex}{ext}"

    token = auth.upload_token(BUCKET_NAME, key, 3600)
    ret, info = put_data(token, key, data)

    if info.status_code != 200 or ret is None:
        raise HTTPException(status_code=500, detail=f"上传失败: {info}")

    url = f"{DOMAIN.rstrip('/')}/{ret['key']}".replace("https://", "http://")
    return {
        "key": ret["key"],
        "hash": ret.get("hash"),
        "url": url,
    }

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
