import httpx

from fastapi import FastAPI, HTTPException, Response


app = FastAPI(
    title="Green Network Metrics Gateway",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

EXPORTER_URL = "http://127.0.0.1:9108/metrics"


@app.get("/metrics")
async def metrics():
    try:
        async with httpx.AsyncClient(
            timeout=8,
            trust_env=False,
        ) as client:
            result = await client.get(EXPORTER_URL)
            result.raise_for_status()

        return Response(
            content=result.content,
            headers={
                "Content-Type": result.headers.get(
                    "content-type",
                    "text/plain",
                )
            },
        )

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="Network exporter unavailable",
        ) from exc
