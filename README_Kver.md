# Postalcode Cluster Density Lambda

## 클러스터 공간 밀집도 계산 및 S3 적재 자동화 시스템

클러스터링 결과를 기반으로 지역·클러스터별 배송 밀집도를 계산하고, 계산 결과를 S3에 CSV 형태로 저장하는 AWS Lambda 프로젝트입니다.  
클러스터링 완료 이후 EventBridge 트리거로 실행되며, Athena에서 당일 클러스터링 결과를 조회한 뒤 클러스터 면적, 평균 최근접 거리, km²당 물량 밀집도 등을 계산합니다.

---

## Executive Impact

| Area | Before | After |
|---|---|---|
| 클러스터 품질 확인 | 물량 수 중심 확인 | 공간 밀집도 지표 추가 |
| 배송 난이도 판단 | 운영자 경험 의존 | 면적/최근접 거리/밀도 기반 판단 |
| 결과 저장 | 일회성 조회 | S3 CSV로 일자별 저장 |
| 후속 분석 | 제한적 | Athena/S3 기반 장기 추적 가능 |

---

## Business Problem

배송 클러스터는 같은 물량 수라도 공간적으로 넓게 퍼져 있으면 실제 배송 난이도가 높아집니다.  
반대로 물량 수가 많아도 조밀하게 모여 있으면 배송 효율이 높을 수 있습니다.

기존에는 클러스터별 물량 수 위주로 품질을 판단했기 때문에 다음과 같은 한계가 있었습니다.

- 같은 물량 수라도 공간 분포 차이를 설명하기 어려움
- 넓게 퍼진 클러스터와 조밀한 클러스터를 구분하기 어려움
- 알고리즘 개선 후 공간적 품질 변화를 추적하기 어려움
- 일자별/지역별 클러스터링 결과를 장기적으로 비교하기 어려움

---

## My Role

- 클러스터 밀집도 지표 설계
- Athena 기반 당일 클러스터링 결과 조회 구조 구현
- 위경도 좌표를 meter 단위 거리 계산이 가능한 좌표계로 변환
- convex hull 면적, 평균 최근접 거리, km²당 물량 수 계산 로직 구현
- S3 CSV 저장 구조 설계
- EventBridge 기반 자동 실행 구성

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

Lambda는 Athena View 또는 Table에서 당일 클러스터링 결과를 조회합니다.

필요 컬럼 예시:

| Column | Description |
|---|---|
| `workflow_id` | 클러스터링 실행 ID |
| `shipping_uuid` | 배송 아이템 식별자 |
| `tracking_number` | 운송장 번호 |
| `Area` | 지역명 |
| `sector_code` | 섹터 코드 |
| `Lat` | 위도 |
| `Lng` | 경도 |
| `zipcode` | 우편번호 |
| `Cluster Type` | 클러스터 타입 |
| `Cluster Id` | 클러스터 ID |

### 2. Coordinate Transformation

위경도 좌표를 거리 계산에 적합한 좌표계로 변환합니다.

```python
Transformer.from_crs("EPSG:4326", "EPSG:5179", always_xy=True)
```

이를 통해 위경도 차이가 아니라 실제 meter 단위 거리 기반으로 계산할 수 있습니다.

### 3. Cluster Density Calculation

클러스터별로 다음 지표를 계산합니다.

| Metric | Description |
|---|---|
| `num_points` | 클러스터 내 배송지 수 |
| `area_m2` | 클러스터 convex hull 면적 |
| `area_km2` | km² 단위 면적 |
| `mean_nnd_m` | 평균 최근접 배송지 거리 |
| `cluster_density_pts_per_km2` | km²당 배송지 수 |

### 4. S3 Save

계산 결과는 CSV로 변환하여 S3에 저장합니다.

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
| Infra | AWS SAM |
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

실제 배포 시에는 `samconfig.example.toml`을 복사하여 `samconfig.toml`로 만든 뒤, 본인 AWS 환경에 맞게 값을 채우면 됩니다.

---

## Security / Redaction

포트폴리오 공개를 위해 다음 항목은 제거하거나 샘플 값으로 대체했습니다.

- 실제 AWS Account ID
- 실제 S3 Bucket
- Athena Database/Table
- ECR URI
- 배포 프로필
- 내부 테이블명
- 실제 송장번호/주소 데이터

---

## Key Takeaway

> 클러스터링 결과를 단순 물량 수가 아니라 공간 밀집도 관점에서 평가할 수 있도록 만들고,  
> Athena + Lambda + S3 기반으로 일자별 클러스터 품질 모니터링 체계를 구축했습니다.
