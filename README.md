# Postalcode Cluster Density Lambda

> Korean version: [README_Kver.md](./README_Kver.md)

## Automated Cluster Spatial Density Calculation and S3 Upload System

This AWS Lambda project calculates spatial delivery density by region and cluster based on clustering results, then stores the calculated output as CSV files in S3.  
It runs through an EventBridge trigger after clustering is completed, queries the day's clustering results from Athena, and calculates metrics such as cluster area, mean nearest-neighbor distance, and delivery density per km².

---

## Executive Impact

| Area | Before | After |
|---|---|---|
| Cluster quality review | Mainly based on delivery count | Added spatial density metrics |
| Delivery difficulty judgment | Operator experience-based | Area / nearest distance / density-based |
| Result storage | One-time query | Daily CSV storage in S3 |
| Follow-up analysis | Limited | Long-term tracking through Athena/S3 |

---

## Business Problem

Even with the same number of delivery items, a cluster can be much harder to deliver if the stops are spatially dispersed.  
Conversely, a cluster with many items can still be efficient if the stops are densely packed.

The existing review process focused mainly on delivery count, which created several limitations:

- It was difficult to explain spatial distribution differences for clusters with the same volume
- Dispersed clusters and dense clusters were hard to distinguish
- Spatial quality changes after algorithm improvements were difficult to track
- Long-term comparison by date and region was limited

---

## My Role

- Designed cluster density metrics
- Implemented Athena-based query structure for daily clustering results
- Converted latitude/longitude coordinates into a projection suitable for meter-based distance calculation
- Implemented convex hull area, mean nearest-neighbor distance, and delivery density per km²
- Designed S3 CSV storage structure
- Configured EventBridge-based automation

---

## Architecture

```text
Postalcode Clustering Completed
        ↓
Amazon EventBridge
        ↓
Cluster Density Lambda
        ↓
Athena Query
        ↓
Coordinate Transformation
        ↓
Density Calculation
        ↓
Amazon S3 CSV Upload
```

---

## Core Logic

### 1. Athena Query

The Lambda queries the day's clustering result from an Athena view or table.

Example columns:

| Column | Description |
|---|---|
| `workflow_id` | Clustering execution ID |
| `shipping_uuid` | Delivery item identifier |
| `tracking_number` | Tracking number |
| `Area` | Area name |
| `sector_code` | Sector code |
| `Lat` | Latitude |
| `Lng` | Longitude |
| `zipcode` | Postal code |
| `Cluster Type` | Cluster type |
| `Cluster Id` | Cluster ID |

### 2. Coordinate Transformation

Latitude/longitude coordinates are transformed into a coordinate reference system suitable for distance calculation.

```python
Transformer.from_crs("EPSG:4326", "EPSG:5179", always_xy=True)
```

This enables calculation based on actual meter distance instead of raw latitude/longitude differences.

### 3. Cluster Density Calculation

The following metrics are calculated by cluster.

| Metric | Description |
|---|---|
| `num_points` | Number of delivery points in the cluster |
| `area_m2` | Convex hull area of the cluster |
| `area_km2` | Area in km² |
| `mean_nnd_m` | Mean nearest-neighbor distance |
| `cluster_density_pts_per_km2` | Delivery points per km² |

### 4. S3 Save

The output is converted to CSV and stored in S3.

```text
run_status_YYYYMMDD_HHMMSS_lambda.csv
```

---

## S3 Result Structure

![Cluster Density S3 Result](docs/images/cluster_density_s3.png)

```text
s3://<RESULT_BUCKET>/cluster_density/
├── run_status_20260429_150050_lambda.csv
├── run_status_20260430_150051_lambda.csv
├── run_status_20260501_150048_lambda.csv
├── run_status_20260502_150048_lambda.csv
├── run_status_20260503_150049_lambda.csv
└── run_status_20260504_150049_lambda.csv
```

---

## Output Example

```json
{
  "ok": true,
  "message": "cluster density calculation completed",
  "s3": {
    "bucket": "<RESULT_BUCKET>",
    "key": "cluster_density/run_status_20260504_150049_lambda.csv",
    "uri": "s3://<RESULT_BUCKET>/cluster_density/run_status_20260504_150049_lambda.csv"
  },
  "summary": {
    "rows": 89,
    "areas": 12,
    "clusters": 45
  }
}
```

---

## Tech Stack

| Category | Stack |
|---|---|
| Compute | AWS Lambda Container Image |
| Infrastructure | AWS SAM |
| Scheduler | Amazon EventBridge |
| Query | Amazon Athena |
| Storage | Amazon S3 |
| Language | Python |
| Data | Pandas, NumPy |
| Spatial | PyProj, Shapely |
| Distance | SciPy cKDTree |

---

## Repository Structure

```text
postalcode-cluster-density/
├── app.py
├── template.yaml
├── Dockerfile
├── requirements.txt
├── queries/
│   └── cluster_query.py
├── utils/
│   └── db_handler.py
├── events/
│   └── event.json
├── docs/
│   └── images/
│       └── cluster_density_s3.png
├── samconfig.example.toml
├── SECURITY_REDACTION.md
└── README.md
```

---

## Deployment

```bash
sam build --no-cached
sam deploy --config-env default
```

For actual deployment, copy `samconfig.example.toml` to `samconfig.toml` and fill in values for your AWS environment.

---

## Security / Redaction

The following items were removed or replaced with sample values for the public portfolio repository.

- Actual AWS Account ID
- Actual S3 bucket
- Athena database/table names
- ECR URI
- Deployment profile
- Internal table names
- Actual tracking number / address data

---

## Key Takeaway

> I built a monitoring pipeline that evaluates clustering results not only by delivery count but also by spatial density, using Athena + Lambda + S3 to track daily cluster quality.
