from httpx import AsyncClient


async def test_live(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_checks_database(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}


async def test_security_headers_present(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]


async def test_request_id_is_generated_and_propagated(client: AsyncClient) -> None:
    generated = await client.get("/api/v1/health/live")
    assert len(generated.headers["x-request-id"]) == 32

    propagated = await client.get(
        "/api/v1/health/live", headers={"X-Request-ID": "trace-abc-12345"}
    )
    assert propagated.headers["x-request-id"] == "trace-abc-12345"


async def test_malicious_request_id_is_replaced(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/health/live", headers={"X-Request-ID": "bad value<script>"}
    )
    assert response.headers["x-request-id"] != "bad value<script>"


async def test_unknown_route_uses_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nao-existe")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["error"]["request_id"] == response.headers["x-request-id"]
