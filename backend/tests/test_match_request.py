"""OpenDota "没有这场比赛" 与 "正在解析" 的区分: get_match_or_request 与 /api/analyze。

不依赖网络: get_match / request_parse 都打桩。2026-12-25 用户拿一场普通自定义房间
(约战内战) 来分析, 被旧的"录像已过期"文案误导; 实际是 Valve 不公开这类比赛,
OpenDota 拒绝受理, 和录像没关系。

用法: cd backend && python -m unittest discover -s tests -t .   (或仓库根目录 make check)
"""
import asyncio
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import analysis
from services.opendota import MatchNotRequestable, get_match_or_request, match_mode


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://api.opendota.com/api/matches/1")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError(str(status), request=request, response=response)


def _request_response(status: int) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://api.opendota.com/api/request/1"))


class GetMatchOrRequestTest(unittest.TestCase):
    def run_with(self, get_match, request_parse):
        sleep = AsyncMock()
        with (
            patch("services.opendota.get_match", get_match),
            patch("services.opendota.request_parse", request_parse),
            patch("services.opendota.asyncio.sleep", sleep),
        ):
            return asyncio.run(get_match_or_request(1, wait_rounds=3, interval=0))

    def test_existing_match_is_returned_without_requesting_parse(self):
        data = {"match_id": 1}
        request_parse = AsyncMock()
        self.assertEqual(self.run_with(AsyncMock(return_value=data), request_parse), data)
        request_parse.assert_not_awaited()

    def test_rejected_request_raises_not_requestable(self):
        with self.assertRaises(MatchNotRequestable):
            self.run_with(AsyncMock(side_effect=_http_error(404)), AsyncMock(return_value=_request_response(400)))

    def test_rate_limited_request_propagates_as_http_error(self):
        with self.assertRaises(httpx.HTTPStatusError) as ctx:
            self.run_with(AsyncMock(side_effect=_http_error(404)), AsyncMock(return_value=_request_response(429)))
        self.assertEqual(ctx.exception.response.status_code, 429)

    def test_upstream_failure_on_request_propagates_as_http_error(self):
        with self.assertRaises(httpx.HTTPStatusError) as ctx:
            self.run_with(AsyncMock(side_effect=_http_error(404)), AsyncMock(return_value=_request_response(503)))
        self.assertEqual(ctx.exception.response.status_code, 503)

    def test_accepted_but_unparsed_returns_none(self):
        result = self.run_with(AsyncMock(side_effect=_http_error(404)), AsyncMock(return_value=_request_response(200)))
        self.assertIsNone(result)

    def test_accepted_then_parsed_returns_match(self):
        data = {"match_id": 1, "objectives": []}
        result = self.run_with(
            AsyncMock(side_effect=[_http_error(404), _http_error(404), data]),
            AsyncMock(return_value=_request_response(200)),
        )
        self.assertEqual(result, data)

    def test_network_failure_on_request_still_polls(self):
        # request_parse 网络异常返回 None: 照常轮询, 说不定之前已经有人提交过
        data = {"match_id": 1}
        result = self.run_with(AsyncMock(side_effect=[_http_error(404), data]), AsyncMock(return_value=None))
        self.assertEqual(result, data)

    def test_non_404_error_propagates(self):
        with self.assertRaises(httpx.HTTPStatusError):
            self.run_with(AsyncMock(side_effect=_http_error(503)), AsyncMock())


@asynccontextmanager
async def _no_lock(*args, **kwargs):
    yield


class MatchModeLabelTest(unittest.TestCase):
    def test_event_lobby_is_not_labelled_as_normal_match(self):
        # 活动模式 (lobby_type=12) 用的还是全阵营选择, 只看 game_mode 会标成"普通匹配"
        label, note = match_mode(12, 22)
        self.assertEqual(label, "活动模式")
        self.assertIn("活动模式", note)

    def test_normal_and_ranked_labels_unchanged(self):
        self.assertEqual(match_mode(0, 22)[0], "普通匹配")
        self.assertEqual(match_mode(7, 22)[0], "天梯")
        self.assertEqual(match_mode(7, 22)[1], "天梯排位")


class AnalyzeEndpointTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(analysis.router)
        self.client = TestClient(app)

    def analyze(self, get_match_or_request):
        with (
            patch("routers.analysis._load_cached_analysis", new=AsyncMock(return_value=(None, None))),
            patch("routers.analysis.resource_lock", new=_no_lock),
            patch("routers.analysis.get_match_or_request", new=get_match_or_request),
        ):
            return self.client.post("/api/analyze", json={"match_id": 1})

    def test_not_requestable_is_404_and_does_not_blame_replay_expiry(self):
        res = self.analyze(AsyncMock(side_effect=MatchNotRequestable(1)))
        self.assertEqual(res.status_code, 404)
        detail = res.json()["detail"]
        self.assertIn("自定义房间", detail)
        self.assertNotIn("录像过期", detail)

    def test_pending_parse_is_409_with_retry_hint(self):
        res = self.analyze(AsyncMock(return_value=None))
        self.assertEqual(res.status_code, 409)
        self.assertIn("正在解析", res.json()["detail"])

    def test_opendota_outage_is_502(self):
        res = self.analyze(AsyncMock(side_effect=_http_error(503)))
        self.assertEqual(res.status_code, 502)
        self.assertIn("暂时不可用", res.json()["detail"])


if __name__ == "__main__":
    unittest.main()
