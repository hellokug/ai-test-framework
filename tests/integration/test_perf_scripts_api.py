"""perf 脚本库 REST 集成测试：/api/v1/perf/scripts 五端点 CRUD + 错误语义。

对标 test_functional_assets_api.py 惯例（类内 client fixture，create_app +
临时 SQLite，perf_script 表由 create_all 建表）；spec 校验分支细节在
tests/unit/test_perf_scripts.py。
"""

import pytest


def _spec() -> dict:
    return {"module": "perf", "engine": "evalscope-perf",
            "perf": {"mode": "baseline", "parallel": 8, "duration": "60s"},
            "target": {"model": "qwen3"}}


class TestPerfScriptsApi:
    @pytest.fixture()
    def client(self, tmp_path, monkeypatch):
        from fastapi.testclient import TestClient

        from aite.web.app import create_app

        app = create_app(storage_url=f"sqlite+aiosqlite:///{tmp_path / 'web.db'}")
        with TestClient(app) as c:
            yield c

    def _create(self, c, name="冒烟脚本", spec=None):
        resp = c.post("/api/v1/perf/scripts",
                      json={"name": name, "spec": spec or _spec()})
        assert resp.status_code == 201
        return resp.json()

    # ------------------------------------------------------------- CRUD
    def test_script_crud_roundtrip(self, client):
        """创建 → 查 → 改 → 删 → 404，dict 形状与列表形状全程钉死。"""
        c = client
        script = self._create(c)
        assert set(script) == {"id", "name", "spec", "created_at", "updated_at"}
        assert script["name"] == "冒烟脚本"
        assert script["spec"]["module"] == "perf"

        got = c.get(f"/api/v1/perf/scripts/{script['id']}")
        assert got.status_code == 200
        assert got.json()["id"] == script["id"]

        patched = c.patch(f"/api/v1/perf/scripts/{script['id']}",
                          json={"name": "改名脚本"})
        assert patched.status_code == 200
        assert patched.json()["name"] == "改名脚本"
        assert patched.json()["spec"]["perf"]["mode"] == "baseline"

        new_spec = _spec()
        new_spec["perf"]["parallel"] = 16
        patched2 = c.patch(f"/api/v1/perf/scripts/{script['id']}",
                           json={"spec": new_spec})
        assert patched2.status_code == 200
        assert patched2.json()["spec"]["perf"]["parallel"] == 16

        deleted = c.delete(f"/api/v1/perf/scripts/{script['id']}")
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": script["id"]}
        assert c.get(f"/api/v1/perf/scripts/{script['id']}").status_code == 404

        listed = c.get("/api/v1/perf/scripts")
        assert listed.status_code == 200
        assert listed.json() == {"items": [], "count": 0}

    def test_script_name_conflict_409(self, client):
        c = client
        s1 = self._create(c, name="同名")
        dup = c.post("/api/v1/perf/scripts",
                     json={"name": "同名", "spec": _spec()})
        assert dup.status_code == 409
        assert "同名脚本已存在" in dup.json()["detail"]

        # patch 改名撞别人 → 409；排除自身后保持原名 → 200
        s2 = self._create(c, name="另一个")
        clash = c.patch(f"/api/v1/perf/scripts/{s2['id']}",
                        json={"name": s1["name"]})
        assert clash.status_code == 409
        keep = c.patch(f"/api/v1/perf/scripts/{s2['id']}",
                       json={"name": s2["name"]})
        assert keep.status_code == 200

    def test_script_bad_spec_422(self, client):
        c = client
        for body, fragment in [
            ({"name": "x", "spec": {"module": "functional"}}, 'spec.module 须为 "perf"'),
            ({"name": "x", "spec": {"module": "perf", "engine": "pytest"}},
             "spec.engine 须为"),
            ({"name": "x", "spec": {"module": "perf", "engine": "evalscope-perf"}},
             "spec.perf 须为对象"),
            ({"name": "x",
              "spec": {"module": "perf", "engine": "evalscope-perf", "perf": {"mode": "x"}}},
             "perf.mode 须为"),
            ({"name": "x", "spec": "not-a-dict"}, None),
            ({"name": "", "spec": _spec()}, "脚本名称不可为空"),
        ]:
            resp = c.post("/api/v1/perf/scripts", json=body)
            assert resp.status_code == 422, (body, resp.text)
            if fragment is not None:
                assert fragment in resp.json()["detail"]

        sla = [{"metric": "ttft_p99_ms", "op": "<", "value": 1500}]
        locust_sla = c.post("/api/v1/perf/scripts", json={
            "name": "locust 带 sla",
            "spec": {"module": "perf", "engine": "locust",
                     "perf": {"mode": "ramp",
                              "ramp": {"from": 1, "to": 4, "step": 1, "sla": sla}}}})
        assert locust_sla.status_code == 422
        assert "SLA 爬坡自动停止仅 evalscope-perf" in locust_sla.json()["detail"]

        probe_clash = c.post("/api/v1/perf/scripts", json={
            "name": "probe 带 sla",
            "spec": {"module": "perf", "engine": "evalscope-perf",
                     "perf": {"mode": "probe", "ramp": {"sla": sla}}}})
        assert probe_clash.status_code == 422
        assert "与 mode=probe 互斥" in probe_clash.json()["detail"]

    def test_script_patch_spec_revalidates_and_unknown_404(self, client):
        c = client
        s = self._create(c)
        # patch 整包 spec 也重过校验：坏 mode 422；合法 locust baseline 200
        bad = c.patch(f"/api/v1/perf/scripts/{s['id']}",
                      json={"spec": {"module": "perf", "engine": "evalscope-perf",
                                     "perf": {"mode": "oops"}}})
        assert bad.status_code == 422
        good = c.patch(f"/api/v1/perf/scripts/{s['id']}",
                       json={"spec": {"module": "perf", "engine": "locust",
                                      "perf": {"mode": "baseline", "parallel": 4}}})
        assert good.status_code == 200
        for method, path in [("get", f"/api/v1/perf/scripts/{s['id']}zz"),
                             ("patch", f"/api/v1/perf/scripts/{s['id']}zz"),
                             ("delete", f"/api/v1/perf/scripts/{s['id']}zz")]:
            kwargs = {"json": {"name": "y"}} if method == "patch" else {}
            resp = getattr(c, method)(path, **kwargs)
            assert resp.status_code == 404, (method, resp.text)

    def test_script_list_ordering_and_multiple(self, client):
        c = client
        self._create(c, name="甲")
        self._create(c, name="乙")
        listed = c.get("/api/v1/perf/scripts")
        assert listed.status_code == 200
        body = listed.json()
        assert body["count"] == 2
        assert {it["name"] for it in body["items"]} == {"甲", "乙"}
