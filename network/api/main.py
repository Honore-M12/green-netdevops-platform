from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from ansible_service import ACTIVE_LINKS, get_link_status, manage_link


app = FastAPI(
    title="Green NetDevOps Network API",
    description="Network automation and interface management",
    version="1.0.0"
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/links")
def list_links():
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            links = list(executor.map(get_link_status, ACTIVE_LINKS))

        return {"links": links}

    except RuntimeError as exc:
        return JSONResponse(
            status_code=500,
            content={"error": str(exc)},
        )


@app.get("/links/{link_id}")
def read_link(link_id: str):
    try:
        return get_link_status(link_id)

    except KeyError:
        return JSONResponse(
            status_code=404,
            content={"error": "Unknown link identifier"},
        )

    except RuntimeError as exc:
        return JSONResponse(
            status_code=500,
            content={"error": str(exc)},
        )


def execute_link_action(link_id: str, action: str):
    try:
        return manage_link(link_id, action)

    except KeyError:
        return JSONResponse(
            status_code=404,
            content={"error": "Unknown link identifier"},
        )

    except PermissionError as exc:
        return JSONResponse(
            status_code=403,
            content={"error": str(exc)},
        )

    except RuntimeError as exc:
        return JSONResponse(
            status_code=500,
            content={"error": str(exc)},
        )


@app.post("/links/{link_id}/disable")
def disable_link(link_id: str):
    return execute_link_action(link_id, "disable")


@app.post("/links/{link_id}/enable")
def enable_link(link_id: str):
    return execute_link_action(link_id, "enable")


@app.post("/links/reset")
def reset_links():
    failed = []

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            link_id: executor.submit(
                manage_link, link_id, "enable"
            )
            for link_id in ACTIVE_LINKS
        }

        for link_id, future in futures.items():
            try:
                result = future.result()

                if result.get("status") != "up":
                    failed.append(link_id)

            except (RuntimeError, KeyError, PermissionError):
                failed.append(link_id)

    if failed or not ACTIVE_LINKS:
        return JSONResponse(
            status_code=500,
            content={
                "error": "Network reset incomplete: "
                + ", ".join(failed)
            },
        )

    return {
        "reset": True,
        "links": len(ACTIVE_LINKS),
    }
