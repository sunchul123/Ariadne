from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder

def success_response(code=200,data=None,status_code=None):
    '''
    status_code 默认跟着 code 走。

    为什么需要这个参数？
    原来 JSONResponse(...) 不传 status_code，HTTP 状态码永远是 200，
    只有响应体里的 code 是 202。
    于是 POST /tasks/upload-material 这类异步接口出现「body 说 202、HTTP 说 200」的不一致，
    用 curl / Postman / 网关中间件看会误判成普通成功，也和接口文档写的 202 Accepted 不符。

    code 与 HTTP 状态码保持一致，本来就是这套统一响应格式的初衷（见 API接口文档.md），
    所以让 status_code 默认跟 code 走；个别接口想特事特办，显式传 status_code 覆盖即可。
    '''
    content = {
        "code": code,
        "data": data
    }

    # 目标:把任何的 FastAPI、Pydantic、ORM 对象 都要正常响应 →code、message、data
    return JSONResponse(
        content=jsonable_encoder(content),
        status_code=status_code or code
    )
