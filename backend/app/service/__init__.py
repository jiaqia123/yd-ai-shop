"""业务逻辑层（Service）

分工约定：
    router/   只回答「这个 URL 干什么」——收参数、调 service、声明 response_model
    service/  只回答「这件事按什么规则做成」——校验、权限、默认值、状态流转

硬约束：本层不 import fastapi，出错只抛 exceptions.ServiceError，
由 main.py 里的全局处理器统一翻译成 HTTP 响应。
"""
