# linkedin_mcp.py (essencial)
from __future__ import annotations
import json, re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from mcp import ClientSession, types
from mcp.client.streamable_http import streamablehttp_client  # precisa mcp>=1.12
import os

@dataclass
class MCPConfig:
    host: str = os.getenv("MCP_HOST", "localhost")
    port: int = int(os.getenv("MCP_PORT", "8080"))
    path: str = os.getenv("MCP_PATH", "/mcp")
    profile_tool: str = os.getenv("MCP_PROFILE_TOOL", "linkedin.fetch_profile")

    @property
    def url(self) -> str:
        # novo: string única para o endpoint
        return f"http://{self.host}:{self.port}{self.path}"

class LinkedInMCPClient:
    async def _call_tool_once(self, cfg: MCPConfig, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        # abre e fecha no MESMO task
        async with streamablehttp_client(cfg.url) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools = await session.list_tools()
                names = [t.name for t in tools.tools]
                if tool not in names:
                    raise RuntimeError(f"MCP tool '{tool}' not found. Available: {names}")

                result = await session.call_tool(tool, arguments=arguments)

        # extrai payload
        data: Dict[str, Any] = {}
        if getattr(result, "structuredContent", None) and isinstance(result.structuredContent, dict):
            data = result.structuredContent
        else:
            for block in result.content:
                if isinstance(block, types.TextContent):
                    txt = block.text or ""
                    try:
                        data = json.loads(txt)
                    except Exception:
                        data = {"raw_text": txt}
                    break
                if isinstance(block, types.JsonContent) and isinstance(block.data, dict):
                    data = block.data
                    break
        return data

    def __init__(self, cfg: Optional[MCPConfig] = None) -> None:
        self.cfg = cfg or MCPConfig()

    async def fetch_profile(self, url: str) -> Dict[str, Any]:
        data = await self._call_tool_once(self.cfg, self.cfg.profile_tool, {"url": url})
        return {
            "url": url,
            "headline": _dig(data, ["headline", "title"], ""),
            "summary": _dig(data, ["summary", "about"], ""),
            "skills": _ensure_list(_dig(data, ["skills"], [])),
            "experiences": _normalize_experiences(_dig(data, ["experiences","experience"], [])),
            "education": _normalize_education(_dig(data, ["education","educations"], [])),
        }

def _dig(d: Dict[str, Any], keys: List[str], default: Any) -> Any:
    for k in keys:
        v = d.get(k)
        if v is not None:
            return v
    return default

def _ensure_list(v: Any):
    if v is None:
        return []
    if isinstance(v, list):
        if v and isinstance(v[0], dict):
            out = []
            for item in v:
                name = item.get("name") or item.get("skill") or item.get("title")
                if name:
                    out.append(str(name))
            return out
        return [str(x) for x in v]
    if isinstance(v, str):
        return [v]
    return []

def _normalize_experiences(v: Any):
    out = []
    if not isinstance(v, list):
        return out
    for item in v:
        if not isinstance(item, dict):
            continue
        title = item.get("title") or item.get("position") or ""
        company = item.get("company") or item.get("organization") or ""
        start_year = item.get("startYear") or item.get("start_year") or item.get("from") or None
        end_year = item.get("endYear") or item.get("end_year") or item.get("to") or None
        out.append({"title": str(title), "company": str(company),
                    "start_year": _coerce_year(start_year), "end_year": _coerce_year(end_year)})
    return out

def _normalize_education(v: Any):
    out = []
    if not isinstance(v, list):
        return out
    for item in v:
        if not isinstance(item, dict):
            continue
        degree = item.get("degree") or item.get("degreeName") or item.get("title") or ""
        school = item.get("school") or item.get("organization") or item.get("institution") or ""
        out.append({"degree": str(degree), "school": str(school)})
    return out

def _coerce_year(val):
    if val is None: return None
    try:
        s = str(val)
        m = re.findall(r"(19|20)\d{2}", s)
        if m: return int(s[-4:])
        return int(float(val))
    except Exception:
        return None
