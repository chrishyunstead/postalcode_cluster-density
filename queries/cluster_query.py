from __future__ import annotations

import os
import pandas as pd


class ClusterProcessor:
    def __init__(self, db_handler):
        self.db_handler = db_handler

    def fetch_df_cluster(self) -> pd.DataFrame:
        """
        Fetch clustered delivery points from Athena.

        The table/view name is intentionally configurable so this repository can be
        shared as a portfolio project without exposing an internal database schema.
        Expected columns:
        - workflow_id, shipping_uuid, tracking_number
        - area, sector_code, lat, lng, zipcode
        - cluster_type, cluster_id
        """
        table_name = os.environ.get(
            "CLUSTER_RESULT_TABLE",
            "sample_delivery_cluster_results",
        )
        workflow_id = os.environ.get(
            "WORKFLOW_ID_EXPR",
            "CONCAT(date_format(current_timestamp AT TIME ZONE 'Asia/Seoul', '%Y%m%d'), '_01')",
        )

        query = f"""
            SELECT
                workflow_id,
                shipping_uuid,
                tracking_number,
                area AS "Area",
                sector_code,
                lat AS "Lat",
                lng AS "Lng",
                zipcode,
                cluster_type AS "Cluster Type",
                cluster_id AS "Cluster Id"
            FROM {table_name}
            WHERE year  = CAST(date_format(current_timestamp AT TIME ZONE 'Asia/Seoul', '%Y') AS integer)
              AND month = CAST(date_format(current_timestamp AT TIME ZONE 'Asia/Seoul', '%m') AS integer)
              AND day   = CAST(date_format(current_timestamp AT TIME ZONE 'Asia/Seoul', '%d') AS integer)
              AND workflow_id = {workflow_id};
        """
        return self.db_handler.fetch_df(query)
