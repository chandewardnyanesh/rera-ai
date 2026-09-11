from fastapi import FastAPI

app = FastAPI(title="RERA AI API")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
