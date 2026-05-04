from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import boto3
import pandas as pd


@dataclass(frozen=True)
class AthenaConfig:
    database: str
    workgroup: Optional[str]
    output_location: str
    catalog: Optional[str] = None
    poll_interval_sec: float = 0.75
    timeout_sec: int = 55


class DBHandler:
    """Athena query runner (boto3).

    - Secrets(AccessKey/SecretKey)는 환경변수로 넣지 않고, Lambda 실행 Role 권한으로 해결하는 전제를 둔다.
    - 필요한 설정값(Database/WorkGroup/OutputLocation 등)은 ENV로 주입.
    """

    def __init__(self, cfg: Optional[AthenaConfig] = None):
        self.athena = boto3.client("athena")
        self.cfg = cfg or self._load_cfg_from_env()

    def _load_cfg_from_env(self) -> AthenaConfig:
        database = os.environ.get("ATHENA_DATABASE")
        output_location = os.environ.get("ATHENA_OUTPUT_LOCATION")

        if not database:
            raise ValueError("Missing env var: ATHENA_DATABASE")
        if not output_location:
            raise ValueError("Missing env var: ATHENA_OUTPUT_LOCATION (e.g. s3://bucket/prefix/)")

        return AthenaConfig(
            database=database,
            workgroup=os.environ.get("ATHENA_WORKGROUP") or None,
            output_location=output_location,
            catalog=os.environ.get("ATHENA_CATALOG") or None,
            poll_interval_sec=float(os.environ.get("ATHENA_POLL_INTERVAL_SEC", "0.75")),
            timeout_sec=int(os.environ.get("ATHENA_TIMEOUT_SEC", "55")),
        )

    def fetch_df(self, query: str) -> pd.DataFrame:
        """Run Athena query and return results as a DataFrame."""
        qid = self._start_query(query)
        self._wait_query(qid)
        rows = self._fetch_all_rows(qid)
        return self._rows_to_df(rows)

    # -----------------
    # Athena internals
    # -----------------
    def _start_query(self, query: str) -> str:
        args = {
            "QueryString": query,
            "QueryExecutionContext": {"Database": self.cfg.database},
            "ResultConfiguration": {"OutputLocation": self.cfg.output_location},
        }
        if self.cfg.catalog:
            args["QueryExecutionContext"]["Catalog"] = self.cfg.catalog
        if self.cfg.workgroup:
            args["WorkGroup"] = self.cfg.workgroup

        resp = self.athena.start_query_execution(**args)
        return resp["QueryExecutionId"]

    def _wait_query(self, query_execution_id: str) -> None:
        deadline = time.time() + self.cfg.timeout_sec
        while True:
            resp = self.athena.get_query_execution(QueryExecutionId=query_execution_id)
            status = resp["QueryExecution"]["Status"]["State"]

            if status in ("SUCCEEDED", "FAILED", "CANCELLED"):
                if status != "SUCCEEDED":
                    reason = resp["QueryExecution"]["Status"].get("StateChangeReason", "")
                    raise RuntimeError(f"Athena query {status}: {reason}")
                return

            if time.time() > deadline:
                raise TimeoutError(
                    f"Athena query timed out after {self.cfg.timeout_sec}s (QueryExecutionId={query_execution_id})"
                )

            time.sleep(self.cfg.poll_interval_sec)

    def _fetch_all_rows(self, query_execution_id: str) -> List[Dict]:
        paginator = self.athena.get_paginator("get_query_results")
        pages = paginator.paginate(QueryExecutionId=query_execution_id)

        rows: List[Dict] = []
        for page in pages:
            rows.extend(page.get("ResultSet", {}).get("Rows", []))
        return rows

    @staticmethod
    def _rows_to_df(rows: List[Dict]) -> pd.DataFrame:
        """Convert Athena rows (first row is header) to DataFrame."""
        if not rows:
            return pd.DataFrame()

        def _cell(v):
            # Athena returns {"VarCharValue": "..."}
            if not v:
                return None
            return v.get("VarCharValue")

        header = [_cell(c) for c in rows[0].get("Data", [])]
        data_rows = rows[1:]
        data = [[_cell(c) for c in r.get("Data", [])] for r in data_rows]

        df = pd.DataFrame(data, columns=header)
        return df
