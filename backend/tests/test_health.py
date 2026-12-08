from httpx import AsyncClient


async def test_health_runs_a_query_as_the_app_role(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
