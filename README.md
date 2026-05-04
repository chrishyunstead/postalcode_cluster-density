# Postalcode Cluster Density Lambda

클러스터링 결과를 기반으로 지역·클러스터별 배송 밀집도를 계산하고, 계산 결과를 S3에 CSV 형태로 저장하는 AWS Lambda 프로젝트입니다.

클러스터링이 완료된 이후 EventBridge 트리거로 실행되며, Athena에서 당일 클러스터링 결과를 조회한 뒤 클러스터 면적, 평균 최근접 거리, km²당 물량 밀집도 등을 계산합니다.

---

## 프로젝트 목적

배송 클러스터는 같은 권역이라도 물량이 넓게 퍼져 있는지, 특정 구역에 조밀하게 몰려 있는지에 따라 실제 배송 난이도가 달라집니다.

이 Lambda는 단순 물량 수가 아니라 **클러스터 내 좌표 분포와 공간 밀집도**를 계산하여 운영팀이 다음 항목을 확인할 수 있도록 만들었습니다.

- 클러스터별 물량 밀집도
- 지역별 평균 밀집도
- 평균 최근접 배송지 거리
- 클러스터 면적 기반 배송 난이도
- 일자별 클러스터링 결과 모니터링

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
Density Calculation
        ↓
Amazon S3 CSV Upload
```

---

## S3 Result Structure

계산 결과는 일자별 CSV 파일로 S3에 저장됩니다.

![Cluster Density S3 Result](docs/images/cluster_density_s3.png)

예시 구조:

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

## Core Logic

### 1. Athena에서 당일 클러스터링 결과 조회

Lambda는 Athena View 또는 Table에서 당일 클러스터링 결과를 조회합니다.

필요 컬럼 예시:

| Column | Description |
|---|---|
| workflow_id | 클러스터링 실행 ID |
| shipping_uuid | 배송 아이템 식별자 |
| tracking_number | 운송장 번호 |
| Area | 지역명 |
| sector_code | 섹터 코드 |
| Lat | 위도 |
| Lng | 경도 |
| zipcode | 우편번호 |
| Cluster Type | 클러스터 타입 |
| Cluster Id | 클러스터 ID |

---

### 2. 좌표계 변환

위경도 좌표를 거리 계산에 적합한 좌표계로 변환합니다.

```python
Transformer.from_crs("EPSG:4326", "EPSG:5179", always_xy=True)
```

이를 통해 위경도 차이가 아니라 실제 meter 단위 거리 기반으로 계산할 수 있습니다.

---

### 3. 클러스터별 밀집도 계산

클러스터별로 다음 지표를 계산합니다.

| Metric | Description |
|---|---|
| num_points | 클러스터 내 배송지 수 |
| area_m2 | 클러스터 convex hull 면적 |
| area_km2 | km² 단위 면적 |
| mean_nnd_m | 평균 최근접 배송지 거리 |
| cluster_density_pts_per_km2 | km²당 배송지 수 |

---

### 4. S3 저장

계산 결과는 CSV로 변환하여 S3에 저장합니다.

파일명 예시:

```text
run_status_YYYYMMDD_HHMMSS_lambda.csv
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

- AWS Lambda Container Image
- AWS SAM
- Amazon EventBridge
- Amazon Athena
- Amazon S3
- Python
- Pandas / NumPy
- PyProj
- Shapely
- SciPy cKDTree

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

실제 배포 시에는 `samconfig.example.toml`을 복사하여 `samconfig.toml`로 만든 뒤, 본인 AWS 환경에 맞게 값을 채우면 됩니다.

---

## Portfolio Note

이 저장소는 포트폴리오 공개용으로 정리되었습니다.

실제 운영 환경의 AWS Account ID, S3 Bucket, Athena Database/Table, ECR URI, 배포 프로필, 내부 테이블명은 모두 제거하거나 샘플값으로 대체했습니다.
