from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.pipeline import analyze_plot, approve_crop, simulate_crop

app = FastAPI(title="AgroTraceAi API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    plot_id: str = Field(..., min_length=1)
    place_name: Optional[str] = None
    region: Optional[str] = None
    area_acres: float = Field(1.0, gt=0)
    budget_inr: float = Field(0.0, ge=0)
    season: Optional[str] = None
    soil_ph: Optional[float] = None
    moisture_pct: Optional[float] = None
    top_n: int = Field(5, ge=1, le=100)
    use_live_supabase: bool = True
    db_path: Optional[str] = None


class SimulateRequest(BaseModel):
    crop_name: str = Field(..., min_length=1)
    analysis_or_step2: Optional[Dict[str, Any]] = None
    plot_input: Optional[Dict[str, Any]] = None
    extra_acres: List[float] = Field(default_factory=lambda: [0.0, 100.0, 200.0, 400.0])
    use_live_supabase: bool = True
    db_path: Optional[str] = None


class ApproveRequest(BaseModel):
    crop_id: str = Field(..., min_length=1)
    plot_id: str = Field(..., min_length=1)
    region: str = Field(..., min_length=1)
    area_acres: float = Field(..., gt=0)
    sync_supabase: bool = True
    db_path: Optional[str] = None


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "data_gov_key_configured": bool(os.getenv("DATA_GOV_API_KEY")),
        "supabase_url_configured": bool(os.getenv("SUPABASE_URL")),
    }


@app.post("/analyze")
def post_analyze(req: AnalyzeRequest) -> Dict[str, Any]:
    plot_input: Dict[str, Any] = {
        "plot_id": req.plot_id,
        "place_name": req.place_name or req.region,
        "region": req.region or req.place_name,
        "area_acres": req.area_acres,
        "budget_inr": req.budget_inr,
        "season": req.season,
    }
    if req.soil_ph is not None:
        plot_input["soil_ph"] = req.soil_ph
    if req.moisture_pct is not None:
        plot_input["moisture_pct"] = req.moisture_pct

    try:
        kwargs: Dict[str, Any] = {
            "top_n": req.top_n,
            "use_live_supabase": req.use_live_supabase,
        }
        if req.db_path:
            kwargs["db"] = req.db_path
        return analyze_plot(plot_input, **kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"analyze failed: {exc}") from exc


@app.post("/simulate")
def post_simulate(req: SimulateRequest) -> Dict[str, Any]:
    payload = req.analysis_or_step2
    if not payload:
        if not req.plot_input:
            raise HTTPException(
                status_code=400,
                detail="Provide either analysis_or_step2 or plot_input.",
            )
        analyze_kwargs: Dict[str, Any] = {"use_live_supabase": req.use_live_supabase}
        if req.db_path:
            analyze_kwargs["db"] = req.db_path
        payload = analyze_plot(req.plot_input, **analyze_kwargs)

    acres_tuple: Tuple[float, ...] = tuple(float(x) for x in req.extra_acres)

    try:
        sim_kwargs: Dict[str, Any] = {
            "extra_acres": acres_tuple,
            "use_live_supabase": req.use_live_supabase,
        }
        if req.db_path:
            sim_kwargs["db"] = req.db_path
        return simulate_crop(payload, crop_name=req.crop_name, **sim_kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"simulate failed: {exc}") from exc


@app.post("/approve")
def post_approve(req: ApproveRequest) -> Dict[str, Any]:
    try:
        return approve_crop(
            crop_id=req.crop_id,
            plot_id=req.plot_id,
            region=req.region,
            area_acres=req.area_acres,
            sync_supabase=req.sync_supabase,
            db=req.db_path,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"approve failed: {exc}") from exc