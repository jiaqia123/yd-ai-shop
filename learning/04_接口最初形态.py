from fastapi import FastAPI

app = FastAPI()

@app.get("/")
def read_root():
    # 2 获取参数
    # 3 操作数据库!!!!
    return {"message": "Hello, World!"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, reload=True)