from __future__ import annotations
import io
import os
import csv
import json
import asyncio
from typing import List, Dict, Any, Optional

from fastapi import FastAPI, Request, UploadFile, Form
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .linkedin_mcp import LinkedInMCPClient, MCPConfig
from .scoring import JobSpec, ProfileView, score_profile

# -----------------------------
# Configs via ENV
# -----------------------------
MCP_CONCURRENCY = int(os.getenv("MCP_CONCURRENCY", "3"))
FETCH_TIMEOUT_S = float(os.getenv("FETCH_TIMEOUT_S", "60"))

# -----------------------------
# FastAPI setup
# -----------------------------
app = FastAPI(title="LinkedIn MCP Job Matcher (HTTP)")
templates = Jinja2Templates(directory="app/templates")
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/health", response_class=PlainTextResponse)
async def health():
    return "ok"


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


# -----------------------------
# Helpers
# -----------------------------
def _read_dataset_bytes(data: bytes, filename: str) -> List[str]:
    """
    Lê CSV/JSON (ou .txt linha a linha) e retorna URLs únicas do LinkedIn.
    Colunas aceitas: linkedin_url ou url.
    """
    name = (filename or "").lower()
    urls: List[str] = []

    if name.endswith(".csv"):
        s = data.decode("utf-8", errors="ignore")
        reader = csv.DictReader(io.StringIO(s))
        for row in reader:
            u = row.get("linkedin_url") or row.get("url") or ""
            if u:
                urls.append(u.strip())

    elif name.endswith(".json"):
        try:
            arr = json.loads(data.decode("utf-8", errors="ignore"))
            if isinstance(arr, list):
                for obj in arr:
                    if isinstance(obj, dict):
                        u = obj.get("linkedin_url") or obj.get("url") or ""
                        if u:
                            urls.append(str(u).strip())
        except Exception:
            # se não for JSON válido, cai para .txt
            pass

    if not urls:
        # fallback: .txt (um link por linha)
        s = data.decode("utf-8", errors="ignore")
        for line in s.splitlines():
            line = line.strip()
            if line:
                urls.append(line)

    # dedupe preservando ordem e garantindo que é do LinkedIn
    urls = [u for u in dict.fromkeys(urls) if "linkedin.com" in u]
    return urls


def _safe_components(comp: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """
    Garante que o template receba todos os campos numéricos esperados.
    """
    base = {
        "required": 0.0,
        "desired": 0.0,
        "education": 0.0,
        "experience": 0.0,
        "keywords": 0.0,
        "penalty": 0.0,
    }
    if not isinstance(comp, dict):
        return base
    out = base.copy()
    for k in out.keys():
        v = comp.get(k, 0.0)
        try:
            out[k] = float(v)
        except Exception:
            out[k] = 0.0
    return out


# -----------------------------
# Analyze endpoint
# -----------------------------
@app.post("/analyze")
async def analyze(
    request: Request,
    education_required: str = Form(...),
    required_skills: str = Form(""),
    desired_skills: str = Form(""),
    min_years_experience: float = Form(...),
    notes: str = Form(""),
    dataset: UploadFile | None = None,
):
    if dataset is None:
        return RedirectResponse("/", status_code=302)

    data = await dataset.read()
    urls = _read_dataset_bytes(data, dataset.filename or "dataset.csv")
    if not urls:
        return HTMLResponse("No valid LinkedIn URLs found in dataset.", status_code=400)

    spec = JobSpec(
        education_required=education_required,
        required_skills=[s.strip() for s in required_skills.split(",") if s.strip()],
        desired_skills=[s.strip() for s in desired_skills.split(",") if s.strip()],
        min_years_experience=float(min_years_experience),
        notes=notes,
    )

    # Cliente stateless; cada fetch abre/fecha a conexão internamente
    client = LinkedInMCPClient(MCPConfig())

    results: List[Dict[str, Any]] = []
    errors: List[str] = []
    sem = asyncio.Semaphore(MCP_CONCURRENCY)

    async def process(url: str):
        async with sem:
            try:
                # timeout protege travas/pendências do MCP
                prof = await asyncio.wait_for(client.fetch_profile(url), timeout=FETCH_TIMEOUT_S)

                pv = ProfileView(
                    url=prof.get("url", url),
                    headline=prof.get("headline", ""),
                    summary=prof.get("summary", ""),
                    skills=prof.get("skills", []),
                    experiences=prof.get("experiences", []),
                    education=prof.get("education", []),
                )
                score, components, explanation = score_profile(spec, pv)

                results.append({
                    "url": pv.url,
                    "score": float(score) if score is not None else 0.0,
                    "components": _safe_components(components),
                    # No front, evite expor mensagem crua de erro do MCP/HTTPX/etc.
                    "explanation": explanation or "",
                    "skills": pv.skills or [],
                })

            except Exception as e:
                # Não vaza pro explanation; acumula em 'errors' (mostrado num <details> no template)
                errors.append(f"{url} → {type(e).__name__}: {e}")
                # Ainda assim, gera entrada com score 0 para manter contagem e UX consistente
                results.append({
                    "url": url,
                    "score": 0.0,
                    "components": _safe_components(None),
                    "explanation": "Profile could not be analyzed.",
                    "skills": [],
                })

    await asyncio.gather(*(process(u) for u in urls))

    # Ordena e pega top 5
    results.sort(key=lambda x: x.get("score", 0.0), reverse=True)
    top5 = results[:5]

    return templates.TemplateResponse("results.html", {
        "request": request,
        "top5": top5,
        "total": len(results),
        "errors": errors,  # opcional: mostre num <details> no results.html
    })
