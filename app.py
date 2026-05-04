import base64
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple
import logging
import traceback
import time
import boto3
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely.geometry import MultiPoint

from queries.cluster_query import ClusterProcessor
from utils.db_handler import DBHandler

logger = logging.getLogger()
logger.setLevel(logging.INFO)

def _log_env():
    # 민감값은 제외하고 찍기
    keys = [
        "AWS_REGION",
        "ATHENA_DATABASE",
        "ATHENA_WORKGROUP",
        "ATHENA_OUTPUT_LOCATION",
        "RESULT_S3_URI",
    ]
    env_view = {k: os.environ.get(k) for k in keys}
    logger.info("[env] %s", env_view)


def pack_df(df: pd.DataFrame, sample_n: int = 200) -> dict:
    if df is None:
        return {"count": 0, "columns": [], "data": []}
    df2 = df.copy().where(df.notna(), None)
    records = df2.to_dict(orient="records")
    return {
        "count": int(len(df2)),
        "columns": list(df2.columns),
        "data": records[:sample_n],
    }


def _json_response(status_code: int, payload: dict):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _parse_body(event: Dict[str, Any]) -> Dict[str, Any]:
    """REST API / HTTP API 테스트용 body 파서."""
    event = event or {}
    body = event.get("body")
    if event.get("isBase64Encoded") and isinstance(body, str) and body:
        try:
            body = base64.b64decode(body).decode("utf-8")
        except Exception:
            body = ""
    if isinstance(body, str) and body.strip():
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {}
    if isinstance(body, dict):
        return body
    return {}


def _mean_nearest_neighbor_distance(xy: np.ndarray) -> Tuple[float, int]:
    n = xy.shape[0]
    if n < 2:
        return float("nan"), n
    tree = cKDTree(xy)
    dists, _ = tree.query(xy, k=2)
    nnd = dists[:, 1]
    return float(np.mean(nnd)), n


def _cluster_area_m2(xy: np.ndarray) -> float:
    n = xy.shape[0]
    if n >= 3:
        hull = MultiPoint(xy).convex_hull
        area = float(hull.area)
        if np.isfinite(area) and area > 0:
            return area
    if n == 2:
        d = float(np.linalg.norm(xy[0] - xy[1]))
        r = max(d / 2.0, 10.0)
        return float(np.pi * r * r)
    if n == 1:
        r = 25.0
        return float(np.pi * r * r)
    return float("nan")


def _compute_cluster_metrics(group: pd.DataFrame, to_5179: Transformer) -> pd.Series:
    lngs = group["Lng"].to_numpy(dtype=float)
    lats = group["Lat"].to_numpy(dtype=float)
    xs, ys = to_5179.transform(lngs, lats)
    xy = np.column_stack([xs, ys])

    n = int(xy.shape[0])
    area_m2 = _cluster_area_m2(xy)
    area_km2 = area_m2 / 1e6 if np.isfinite(area_m2) else float("nan")
    mean_nnd_m, _ = _mean_nearest_neighbor_distance(xy)
    density = (n / area_km2) if (area_km2 and area_km2 > 0) else float("nan")

    return pd.Series(
        {
            "num_points": n,
            "area_m2": area_m2,
            "area_km2": area_km2,
            "mean_nnd_m": mean_nnd_m,
            "cluster_density_pts_per_km2": density,
        }
    )


def _s3_parse_uri(uri: str) -> Tuple[str, str]:
    if not uri.startswith("s3://"):
        raise ValueError("RESULT_S3_URI must start with s3://")
    no = uri[5:]
    parts = no.split("/", 1)
    bucket = parts[0]
    prefix = parts[1] if len(parts) > 1 else ""
    return bucket, prefix.rstrip("/")


def _upload_csv_to_s3(df: pd.DataFrame, key_name: str) -> Optional[Dict[str, str]]:
    uri = os.environ.get("RESULT_S3_URI")
    if not uri:
        logger.warning("[s3] RESULT_S3_URI is empty -> skip upload")
        return None

    bucket, prefix = _s3_parse_uri(uri)
    key = f"{prefix}/{key_name}" if prefix else key_name

    tmp_path = f"/tmp/{os.path.basename(key_name)}"
    df.to_csv(tmp_path, index=False)
    size = os.path.getsize(tmp_path)

    s3 = boto3.client("s3")

    # 1) 버킷 접근/존재 확인 로그
    try:
        loc = s3.get_bucket_location(Bucket=bucket)
        logger.info("[s3] bucket=%s location=%s", bucket, loc.get("LocationConstraint"))
    except Exception as e:
        logger.error("[s3] get_bucket_location failed bucket=%s err=%s", bucket, repr(e))
        raise

    # 2) 업로드 시도
    logger.info("[s3] uploading file tmp=%s bytes=%s -> s3://%s/%s", tmp_path, size, bucket, key)
    try:
        s3.upload_file(tmp_path, bucket, key)
    except Exception as e:
        logger.error("[s3] upload_file FAILED -> s3://%s/%s err=%s", bucket, key, repr(e))
        raise

    # 3) 업로드 확인(head_object)
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        logger.info("[s3] upload OK etag=%s size=%s", head.get("ETag"), head.get("ContentLength"))
    except Exception as e:
        logger.warning("[s3] head_object failed (upload may still be ok) err=%s", repr(e))

    return {"bucket": bucket, "key": key, "uri": f"s3://{bucket}/{key}", "bytes": str(size)}

def lambda_handler(event, context):
    t0 = time.time()
    try:
        event = event or {}
        body = _parse_body(event)

        logger.info("[lambda] request_id=%s function=%s", getattr(context, "aws_request_id", None), getattr(context, "function_name", None))
        logger.info("[lambda] event_keys=%s isBase64=%s", list(event.keys()), event.get("isBase64Encoded"))
        logger.info("[lambda] body=%s", body)
        _log_env()

        # 1) Athena에서 원본 DF 로딩
        logger.info("[step1] fetch df from athena START")
        db = DBHandler()
        processor = ClusterProcessor(db)
        df = processor.fetch_df_cluster()
        logger.info("[step1] fetch df from athena DONE rows=%s elapsed=%.2fs", 0 if df is None else len(df), time.time() - t0)

        if df is None or df.empty:
            now_kst = datetime.utcnow() + timedelta(hours=9)
            stamp = now_kst.strftime("%Y%m%d_%H%M%S")
            run_id = os.environ.get("GITHUB_RUN_ID", "lambda")

            status_df = pd.DataFrame([{
                "stamp_kst": stamp,
                "run_id": run_id,
                "status": "NO_ROWS",
                "athena_database": os.environ.get("ATHENA_DATABASE"),
                "athena_workgroup": os.environ.get("ATHENA_WORKGROUP"),
            }])

            file_name = f"run_status_{stamp}_{run_id}.csv"
            s3_info = _upload_csv_to_s3(status_df, file_name)

            payload = {"ok": True, "message": "No rows returned from Athena", "s3": s3_info}
            return _json_response(200, payload)

        # 2) 계산 로직
        t1 = time.time()
        logger.info("[step2] compute metrics START")

        to_5179 = Transformer.from_crs("EPSG:4326", "EPSG:5179", always_xy=True)
        df_except_blue = df[df["Cluster Type"] != "BLUE"].reset_index(drop=True)
        df_clean = df_except_blue.dropna(subset=["Area", "Cluster Id", "Lat", "Lng"]).copy()

        cluster_metrics = (
            df_clean.groupby(["Area", "Cluster Id"], as_index=False)
            .apply(lambda g: _compute_cluster_metrics(g, to_5179))
        )

        area_avg_density = (
            cluster_metrics.groupby("Area", as_index=False)
            .agg(
                num_clusters=("Cluster Id", "nunique"),
                avg_cluster_density_pts_per_km2=("cluster_density_pts_per_km2", "mean"),
                median_cluster_density_pts_per_km2=("cluster_density_pts_per_km2", "median"),
                avg_cluster_area_km2=("area_km2", "mean"),
                avg_mean_nnd_m=("mean_nnd_m", "mean"),
            )
            .sort_values("Area")
        )
        logger.info(
            "[step2] compute metrics DONE areas=%s clusters=%s out_rows=%s elapsed=%.2fs",
            int(df_clean["Area"].nunique()),
            int(df_clean["Cluster Id"].nunique()),
            int(len(area_avg_density)),
            time.time() - t1,
        )

        # 3) 결과 저장
        t2 = time.time()
        now_kst = datetime.utcnow() + timedelta(hours=9)
        stamp = now_kst.strftime("%Y%m%d_%H%M%S")
        run_id = os.environ.get("GITHUB_RUN_ID", "lambda")
        file_name = f"area_avg_density_{stamp}_{run_id}.csv"
        logger.info("[step3] upload START file=%s", file_name)

        s3_info = _upload_csv_to_s3(area_avg_density, file_name)
        logger.info("[step3] upload DONE s3=%s elapsed=%.2fs", s3_info, time.time() - t2)

        payload = {
            "ok": True,
            "rows": int(len(df)),
            "areas": int(df_clean["Area"].nunique()),
            "clusters": int(df_clean["Cluster Id"].nunique()),
            "s3": s3_info,
            "sample": pack_df(area_avg_density, sample_n=50),
            "elapsed_sec": round(time.time() - t0, 2),
        }
        return _json_response(200, payload)

    except Exception as e:
        logger.error("[FATAL] %s", repr(e))
        logger.error(traceback.format_exc())
        return _json_response(500, {"ok": False, "error": str(e)})
