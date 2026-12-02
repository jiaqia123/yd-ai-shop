"""业务异常

Service 层不 import fastapi —— 业务代码不应该知道「HTTP 404」这种东西。
这里只定义「这件事为什么不成立」，状态码挂在类上，
main.py 注册的全局处理器再把它翻译成 {"detail": "..."} 的 JSON 响应。

好处有两个：
    1. service 可以被 CLI 脚本、定时任务复用，不用假装自己在处理 HTTP 请求
    2. router 里一行 try/except 都不用写，正常流程从头到尾直着写
"""


class ServiceError(Exception):
    """所有业务异常的基类"""

    status_code = 400
    default_message = "业务处理失败"

    def __init__(self, message: str | None = None):
        self.message = message or self.default_message
        super().__init__(self.message)


class BadRequestError(ServiceError):
    """请求本身没毛病，但违反业务规则：重名、重复手机号、管理员自保限制等"""

    status_code = 400
    default_message = "请求不符合业务规则"


class UnauthorizedError(ServiceError):
    """没登录、凭证过期"""

    status_code = 401
    default_message = "未登录或登录已失效"


class ForbiddenError(ServiceError):
    """登录了，但这件事不归你管"""

    status_code = 403
    default_message = "没有权限执行该操作"


class NotFoundError(ServiceError):
    """要操作的东西不存在"""

    status_code = 404
    default_message = "资源不存在"


class ServerError(ServiceError):
    """服务端自身配置或内部错误（例如七牛参数没配全）"""

    status_code = 500
    default_message = "服务端内部错误"


class UpstreamError(ServiceError):
    """依赖的第三方服务出错（七牛云不可用、返回非 200 等）"""

    status_code = 502
    default_message = "第三方服务异常"
