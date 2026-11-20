"""
领星 ERP 订单查询 API 客户端（直连领星原始接口）。

接口：POST https://gw.lingxingerp.com/amz-order/api/order/OrderList
鉴权：浏览器 F12 抓包得到的 auth-token / X-AK-* 请求头，在【配置】页填写
响应：{code:1, data:{data:[{amazonOrderId, orderStatus, orderTotalAmount, slist:[...]}]}, success:true}
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterable

import requests

from config.settings import AppSettings


class LingxingApiError(Exception):
    """领星 API 调用失败。"""


# ----------------------------------------------------------------------
@dataclass
class LingxingOrder:
    """领星 API 返回的单条订单完整数据。"""
    order_id: str
    order_status: str = ""
    asin: str = ""
    order_total_amount: float = 0.0
    raw: dict | None = None


# ----------------------------------------------------------------------
def parse_lingxing_headers(text: str) -> dict:
    """
    解析领星 OrderList 请求的 Request Headers。

    支持两种粘贴格式：
      1) JSON（默认）：{"auth-token": "...", "X-AK-Company-Id": "...", ...}
         也兼容 {"url": "...", "headers": {...}} 的嵌套形态；键名的下划线/大小写自动归一化
      2) 浏览器 F12 原文（含 POST 请求行 / Host），作为兜底

    :raises ValueError: 未找到 auth-token
    :returns: {api_url, auth_token, company_id, uid, zid, env_key, version}
    """
    text = text.strip().replace("`", "")
    if not text:
        raise ValueError("粘贴内容为空")

    # ---------- 方式 1：JSON ----------
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 格式错误：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON 顶层必须是对象 {…}")

        api_url = str(data.get("url") or data.get("api_url") or "").strip()
        nested = data.get("headers")
        raw_headers = nested if isinstance(nested, dict) else data
        headers = {}
        for k, v in raw_headers.items():
            if v is None or v == "":
                continue
            key = str(k).strip().lower().replace("_", "-")
            headers[key] = str(v).strip()

        auth = headers.get("auth-token", "")
        if not auth:
            raise ValueError(
                "JSON 中未找到 auth-token，请确认包含 \"auth-token\" 字段（或 \"auth_token\"）")
        return {
            "api_url": api_url,
            "auth_token": auth,
            "company_id": headers.get("x-ak-company-id", ""),
            "uid": headers.get("x-ak-uid", ""),
            "zid": headers.get("x-ak-zid", ""),
            "env_key": headers.get("x-ak-env-key", ""),
            "version": headers.get("x-ak-version", ""),
        }

    # ---------- 方式 2：F12 原文 ----------
    headers: dict[str, str] = {}
    request_line = ""
    methods = ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD")

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        upper = line.upper()
        first = upper.split(" ", 1)[0]
        if first in methods and " HTTP/" in upper:
            request_line = line
            continue
        if ":" in line:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()

    auth = headers.get("auth-token", "")
    if not auth:
        raise ValueError("未找到 auth-token，请粘贴 JSON 格式的请求头（含 auth-token 字段）。")

    api_url = ""
    if request_line and "host" in headers:
        parts = request_line.split()
        if len(parts) >= 2:
            api_url = f"https://{headers['host']}{parts[1]}"

    return {
        "api_url": api_url,
        "auth_token": auth,
        "company_id": headers.get("x-ak-company-id", ""),
        "uid": headers.get("x-ak-uid", ""),
        "zid": headers.get("x-ak-zid", ""),
        "env_key": headers.get("x-ak-env-key", ""),
        "version": headers.get("x-ak-version", ""),
    }


class LingxingApiClient:
    """领星 ERP 订单查询客户端，支持批量查询。"""

    def __init__(self, settings: AppSettings):
        self.settings = settings
        self._req_counter = 0

    # ------------------------------------------------------------------
    def _build_headers(self) -> dict:
        """构建领星原始接口请求头（auth-token + X-AK-* 系列）。"""
        s = self.settings
        if not s.lingxing_auth_token:
            raise LingxingApiError("未配置 auth-token，请在【配置】页填写或粘贴 Request Headers。")
        headers = {
            "Content-Type": "application/json",
            "auth-token": s.lingxing_auth_token,
            "X-AK-Company-Id": s.lingxing_company_id,
            "X-AK-ENV-KEY": s.lingxing_env_key,
            "X-AK-Uid": s.lingxing_uid,
            "X-AK-Zid": s.lingxing_zid,
            "X-AK-Version": s.lingxing_version,
            "AK-Client-Type": "web",
        }
        return {k: v for k, v in headers.items() if v}

    def _build_body(self, order_ids: list[str], order_status: str = "") -> dict:
        """构建请求体。order_status 非空时加入筛选（如 "Canceled,Pending"）。"""
        self._req_counter += 1
        body = {
            "exactSearch": 1,
            "fulfillmentChannel": "",
            "isMcfOrder": "0",
            "isReturn": "",
            "pageNo": 1,
            "pageSize": max(len(order_ids), 20),
            "req_time_sequence": f"/amz-order/api/order/OrderList$${self._req_counter}",
            "searchField": "amazonOrderId",
            "searchValue": ",".join(order_ids),
            "sortField": "purchaseDateLocal",
            "sortType": "desc",
        }
        if order_status:
            body["orderStatus"] = order_status
        return body

    def _post(self, body: dict) -> dict:
        """向领星原始接口发起请求并返回解析后的 JSON。"""
        url = self.settings.lingxing_order_url
        headers = self._build_headers()
        try:
            resp = requests.post(
                url,
                json=body,
                headers=headers,
                timeout=self.settings.request_timeout_sec,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            raise LingxingApiError(self._explain_http_error(exc)) from exc
        except ValueError as exc:
            raise LingxingApiError(f"返回非 JSON（可能 auth-token 已失效）: {exc}") from exc

    # ------------------------------------------------------------------
    def test_connection(self) -> str:
        """
        测试领星接口连通性：查询一个不存在的订单号，接口正常返回即视为连通。

        :returns: 成功消息
        :raises LingxingApiError: 失败原因
        """
        data = self._post(self._build_body(["000-0000000-0000000"]))
        if not isinstance(data, dict):
            raise LingxingApiError("返回格式异常，无法识别")
        if data.get("success") is False:
            raise LingxingApiError(f"领星返回失败: {data.get('msg') or '未知错误'}")
        if data.get("code") not in (None, 1, 0, 200):
            raise LingxingApiError(f"领星返回异常 code={data.get('code')}: {data.get('msg', '')}")
        return "连接成功 ✓  领星接口响应正常（auth-token 有效）"

    # ------------------------------------------------------------------
    def query_orders(
        self, order_ids: Iterable[str], order_status: str = "",
    ) -> dict[str, LingxingOrder]:
        """
        批量查询订单（直连领星 OrderList 接口）。

        :param order_ids: 订单号列表（不超过 200 个）
        :param order_status: 可选状态筛选，如 "Canceled,Pending"；空=不过滤
        :returns: {order_id: LingxingOrder}  只有查到的订单才在 dict 中
        :raises LingxingApiError: API 调用失败
        """
        ids = [oid.strip() for oid in order_ids if oid and oid.strip()]
        if not ids:
            return {}

        data = self._post(self._build_body(ids, order_status))

        if isinstance(data, dict) and data.get("success") is False:
            raise LingxingApiError(f"领星返回失败: {data.get('msg') or '未知错误'}")

        inner = (data or {}).get("data") or {}
        items = inner.get("data") or []

        result: dict[str, LingxingOrder] = {}
        for item in items:
            oid = (item.get("amazonOrderId") or "").strip()
            if not oid:
                continue
            slist = item.get("slist") or []
            asin = ""
            if slist and isinstance(slist, list):
                asin = (slist[0].get("asin") or "").strip()
            try:
                amt = float(item.get("orderTotalAmount") or 0)
            except (ValueError, TypeError):
                amt = 0.0
            result[oid] = LingxingOrder(
                order_id=oid,
                order_status=(item.get("orderStatus") or "").strip(),
                asin=asin,
                order_total_amount=amt,
                raw=item,
            )
        return result

    # ------------------------------------------------------------------
    @staticmethod
    def _explain_http_error(exc: requests.RequestException) -> str:
        """把 HTTP 错误码翻译成用户可读的说明。"""
        resp = getattr(exc, "response", None)
        if resp is None:
            return f"网络请求失败: {exc}"
        code = resp.status_code
        detail = ""
        try:
            body = resp.json()
            detail = body.get("message") or body.get("msg") or ""
        except ValueError:
            detail = (resp.text or "")[:150]
        mapping = {
            400: "请求参数异常",
            401: "auth-token 已失效，请在【配置】页贴入最新的 Request Headers",
            403: "无访问权限，可能是账号或店铺权限问题",
            404: "接口地址不存在，请检查 API 地址配置",
            502: "领星网关异常，请稍后重试",
        }
        reason = mapping.get(code, f"HTTP {code}")
        return f"{reason}" + (f"（{detail}）" if detail else "")
