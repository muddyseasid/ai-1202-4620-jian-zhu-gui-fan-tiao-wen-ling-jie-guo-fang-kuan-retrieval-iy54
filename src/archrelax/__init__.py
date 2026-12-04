"""建筑规范条文零结果放宽检索后端服务包。"""

from archrelax.db_store import BuildingCodeLedger, resolve_arc_db_path
from archrelax.pipeline import CodeRelaxPipeline
from archrelax.seed_loader import load_arc_baseline_seed, load_arc_dirty_bundle

PACKAGE_NAME = "archrelax"
SERVICE_TITLE = "建筑规范条文零结果放宽检索"
DEFAULT_PORT = 18259
DEFAULT_ENDPOINT = "/api/v1/articles"
METRIC_FIELD = "citation_weight"
METRIC_UNIT = "weight"
ALT_METRIC_UNIT = "pct"
ZONE_FIELD = "code_discipline"
ARCHETYPE_MODE = "relaxation"
RESULT_COLLECTION_KEY = "matched_articles"


def describe_arc_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "BuildingCodeLedger",
    "CodeRelaxPipeline",
    "describe_arc_package",
    "load_arc_baseline_seed",
    "load_arc_dirty_bundle",
    "resolve_arc_db_path",
]
