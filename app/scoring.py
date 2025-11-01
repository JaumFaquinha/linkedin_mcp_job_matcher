# app/scoring.py
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple, Set, Optional
import unicodedata
import math

# (opcional) fuzzy match melhora muito os acertos de skills
try:
    from rapidfuzz import fuzz  # pip install rapidfuzz
except Exception:
    fuzz = None  # fallback sem fuzzy

# ---------- Data Models ----------

@dataclass
class JobSpec:
    education_required: str
    min_years_experience: int
    required_skills: List[str]
    desired_skills: List[str]
    notes: str = ""

@dataclass
class ProfileView:
    url: str
    headline: str = ""
    summary: str = ""
    skills: List[str] = field(default_factory=list)
    experiences: List[Dict[str, Any]] = field(default_factory=list)
    education: List[Dict[str, Any]] = field(default_factory=list)

# ---------- Scoring Config ----------

WEIGHTS = {
    "required_skills": 0.55,
    "desired_skills":  0.15,
    "experience":      0.20,
    "education":       0.10,
}

# aliases/sinônimos básicos (expanda conforme sua vaga)
SKILL_ALIASES = {
    "sql": {"postgres", "postgresql", "tsql", "t-sql", "mysql", "mssql", "pl/sql", "plsql", "oracle sql", "bigquery", "athena"},
    "python": {"py"},
    "pandas": {"pd"},
    "polars": {"rust-polars"},
    "etl": {"elt", "pipeline", "data pipeline", "data ingestion"},
    "airflow": {"apache airflow"},
    "fastapi": {"fast api"},
    "docker": {"containers", "containerization"},
    "kubernetes": {"k8s"},
    "aws": {"amazon web services", "lambda", "s3", "glue"},
}

# mapeamento simples de nível de formação
EDU_LEVELS = {
    "phd": 4,
    "doctor": 4,
    "doutor": 4,
    "master": 3,
    "msc": 3,
    "mestr": 3,    # mestrado/mestrando
    "mba": 3,
    "bachelor": 2,
    "licenc": 2,   # licenciatura
    "gradua": 2,   # graduação
    "tecnol": 2,   # tecnólogo
    "associate": 1,
    "tecnico": 1,
}

# ---------- Helpers de normalização ----------

def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))

def _norm(s: str) -> str:
    return _strip_accents(s).casefold().strip()

def _skill_set(raw: List[str]) -> Set[str]:
    out: Set[str] = set()
    for item in raw or []:
        if not item:
            continue
        t = _norm(str(item))
        # tokeniza em delimitadores comuns
        for tok in [x.strip() for x in t.replace("/", " ").replace(",", " ").replace("|"," ").split() if x.strip()]:
            out.add(tok)
    return out

def _expand_with_aliases(skills: Set[str]) -> Set[str]:
    expanded = set(skills)
    for base, alts in SKILL_ALIASES.items():
        if base in skills or any(a in skills for a in alts):
            expanded.add(base)
            expanded.update(alts)
    return expanded

def _fuzzy_has(needle: str, haystack: Set[str], cutoff: int = 85) -> bool:
    if fuzz is None:
        # fallback: contains/startswith
        return any((needle in h) or h.startswith(needle) for h in haystack)
    return any(fuzz.partial_ratio(needle, h) >= cutoff for h in haystack)

# ---------- Cálculo de componentes ----------

def _score_skill_lists(required: List[str], desired: List[str], prof_skills_raw: List[str]) -> Tuple[float, Dict[str, float]]:
    prof = _expand_with_aliases(_skill_set(prof_skills_raw))
    req_norm = [_norm(s) for s in (required or []) if str(s).strip()]
    des_norm = [_norm(s) for s in (desired or []) if str(s).strip()]

    # required: todos contam igualmente
    req_hits = 0
    for r in req_norm:
        ok = (r in prof) or _fuzzy_has(r, prof)
        if not ok:
            # tenta aliases
            alts = SKILL_ALIASES.get(r, set())
            ok = any((a in prof) or _fuzzy_has(a, prof) for a in alts)
        if ok:
            req_hits += 1
    req_score = (req_hits / max(1, len(req_norm))) if req_norm else 1.0

    # desired: média simples dos que bateram
    des_hits = 0
    for d in des_norm:
        ok = (d in prof) or _fuzzy_has(d, prof)
        if not ok:
            alts = SKILL_ALIASES.get(d, set())
            ok = any((a in prof) or _fuzzy_has(a, prof) for a in alts)
        if ok:
            des_hits += 1
    des_score = (des_hits / max(1, len(des_norm))) if des_norm else 1.0

    return req_score, {
        "required_skills_hit_ratio": req_score,
        "desired_skills_hit_ratio": des_score,
        "normalized_profile_skills_count": float(len(prof)),
    }

def _years_from_experiences(exps: List[Dict[str, Any]]) -> float:
    # soma aproximada de períodos. se end_year ausente: assume atual
    import datetime as dt
    current_year = dt.date.today().year
    total = 0.0
    for e in exps or []:
        sy = e.get("start_year")
        ey = e.get("end_year")
        try:
            sy = int(sy) if sy is not None else None
        except Exception:
            sy = None
        try:
            ey = int(ey) if ey is not None else None
        except Exception:
            ey = None
        if sy is None:
            continue
        if ey is None or ey < sy:
            ey = current_year
        total += max(0, ey - sy)
    return float(total)

def _education_level(edu: List[Dict[str, Any]]) -> int:
    # mapeia pelo texto do degree
    best = 0
    for e in edu or []:
        degree = _norm(str(e.get("degree","")))
        for key, lvl in EDU_LEVELS.items():
            if key in degree:
                best = max(best, lvl)
    return best

# ---------- Score final + justificativa ----------

def score_profile(spec: JobSpec, profile: ProfileView) -> Tuple[float, Dict[str, float], str]:
    """
    Retorna (score 0..100, componentes, justificativa).
    """
    # Skills
    req_score, comp_sk = _score_skill_lists(spec.required_skills, spec.desired_skills, profile.skills)

    # Experiência
    try:
        min_years = float(spec.min_years_experience)
    except Exception:
        min_years = 0.0
    yrs = _years_from_experiences(profile.experiences)
    exp_score = min(1.0, yrs / max(1.0, min_years))

    # Educação
    edu_lvl = _education_level(profile.education)
    # target simples: bachelor~2, master~3, phd~4 (ajuste conforme sua regra)
    target = 2 if _norm(spec.education_required).startswith(("bachelor","gradua","licenc","tecnol")) else 3
    edu_score = 1.0 if edu_lvl >= target else (0.6 if target==2 and edu_lvl==1 else 0.0)

    # Agregado
    final = (
        WEIGHTS["required_skills"] * req_score +
        WEIGHTS["desired_skills"]  * comp_sk["desired_skills_hit_ratio"] +
        WEIGHTS["experience"]      * exp_score +
        WEIGHTS["education"]       * edu_score
    ) * 100.0

    components = {
        **comp_sk,
        "experience_years": yrs,
        "experience_score": exp_score,
        "education_level": float(edu_lvl),
        "education_score": edu_score,
    }

    # Justificativa curta
    reasons = []
    reasons.append(f"Matched {round(comp_sk['required_skills_hit_ratio']*100)}% of required skills")
    if spec.desired_skills:
        reasons.append(f"{round(comp_sk['desired_skills_hit_ratio']*100)}% of desired skills")
    reasons.append(f"{yrs:.1f} years experience vs required {min_years:g}")
    reasons.append(f"Education level {edu_lvl} (target {'>=2 Bachelor' if target==2 else '>=3 Master'})")

    return round(final, 2), components, " | ".join(reasons)
