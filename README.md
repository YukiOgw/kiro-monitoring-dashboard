# Kiro ユーザーアクティビティ ダッシュボード

Kiroのユーザーアクティビティレポート（CSV）を自動取り込みし、ユーザーごとのデイリークレジット消費量を可視化する簡易ダッシュボードです。

## アーキテクチャ

```
S3 (us-east-1)                       ap-northeast-1
┌──────────────────┐    ┌───────────────────────────────────────────┐
│ Kiro CSV出力      │    │                                           │
│ (user_report/)   │    │  EventBridge Scheduler (毎日 JST 10:00)   │
│                  │←───│       ↓                                   │
│                  │    │  Lambda [csv_importer]                     │
│                  │    │  (CSV取得・解析・DynamoDB書込)               │
│                  │    │       ↓                                   │
│                  │    │  DynamoDB [kiro-user-activity]             │
│                  │    │       ↑                                   │
│                  │    │  API Gateway → Lambda [api]               │
│                  │    │       ↑                                   │
│                  │    │  S3 静的ホスティング (HTML+JS+CSS)          │
│                  │    │  ※ バケットポリシーでIP制限                  │
└──────────────────┘    └───────────────────────────────────────────┘
```

## 前提条件

- Kiroユーザーアクティビティレポートが有効化済みであること
  - レポート出力先: `s3://kiro-user-activity-reports-{任意の識別子}/user-activity-reports/`
- AWS CDK v2 がインストール済みであること
- Python 3.12 以上
- AWS CLIが設定済みで、デプロイ先アカウントへのアクセス権があること

## プロジェクト構成

```
kiro-dashboard/
  cdk/                              CDKインフラ定義
    app.py                          CDKエントリポイント
    cdk.json                        CDK設定
    requirements.txt                CDK依存パッケージ
    stacks/
      dashboard_stack.py            全リソース定義
  lambda/
    csv_importer/index.py           CSV取り込みLambda
    api/index.py                    データ取得API Lambda
  frontend/
    index.html                      ダッシュボード画面
    style.css                       スタイルシート
    app.js                          グラフ描画ロジック（Chart.js）
```

## デプロイ手順

### 1. CDK依存パッケージのインストール

```bash
cd kiro-dashboard/cdk
pip install -r requirements.txt
```

### 2. CDKブートストラップ（初回のみ）

ap-northeast-1リージョンでCDKを初めて使う場合のみ実行してください。

```bash
cdk bootstrap aws://【AWSアカウントID】/ap-northeast-1
```

### 3. 初回デプロイ

```bash
cdk deploy
```

デプロイ完了後、以下の出力が表示されます。

```
Outputs:
KiroDashboardStack.ApiURL = https://xxxxxxxxxx.execute-api.ap-northeast-1.amazonaws.com/prod/
KiroDashboardStack.DashboardURL = http://kiro-dashboard-frontend-xxx.s3-website-ap-northeast-1.amazonaws.com
```

### 4. API URLの設定

`frontend/app.js` の先頭にある `API_BASE_URL` を、手順3で出力された `ApiURL` の値に書き換えてください。

```javascript
// 変更前
const API_BASE_URL = "https://xxxxxxxxxx.execute-api.ap-northeast-1.amazonaws.com/prod";

// 変更後（出力されたURLに置き換え。末尾のスラッシュは不要）
const API_BASE_URL = "https://abc1234567.execute-api.ap-northeast-1.amazonaws.com/prod";
```

### 5. フロントエンドの再デプロイ

API URLを書き換えた後、再度デプロイしてフロントエンド資材を更新します。

```bash
cdk deploy
```

### 6. 動作確認

デプロイ完了後、出力された `DashboardURL` にブラウザでアクセスしてください。

> **注意**: IP制限がかかっているため、許可されたIPアドレスからのみアクセス可能です。

## 使い方

1. ブラウザで `DashboardURL` にアクセス
2. 開始日・終了日を指定（デフォルトは直近7日間）
3. グラフ種別を選択（折れ線グラフ / 棒グラフ）
4. 「データ取得」ボタンをクリック
5. ユーザーごとのクレジット消費量がグラフで表示される
6. 画面下部のテーブルで詳細データ（メッセージ数、会話数など）を確認可能

## ユーザー名の表示

デフォルトではユーザーIDがそのまま表示されますが、ユーザー名管理テーブル（`kiro-user-names`）にマッピングを登録すると、グラフやテーブルにユーザー名が表示されます。

### テーブル構成

| 項目 | 値 |
|---|---|
| テーブル名 | `kiro-user-names`（settings.iniで変更可能） |
| パーティションキー | `UserId` (String) |
| ソートキー | なし |

| 属性名 | 型 | 説明 |
|---|---|---|
| `UserId` | String | KiroのユーザーID（CSVの`UserId`と一致させる） |
| `UserName` | String | 表示用のユーザー名 |

### 登録方法

DynamoDBコンソールの「項目を探索」→「kiro-user-names」→「項目を作成」から登録してください。

```json
{
  "UserId": "12345678-abcd-1234-efgh-123456789012",
  "UserName": "田中太郎"
}
```

> **補足**: マッピングが登録されていないユーザーはユーザーIDがそのまま表示されます。テーブルにデータがなくてもダッシュボードは正常に動作します。

## データ取り込みについて

- CSV取り込みLambdaは毎日 JST 10:00（UTC 01:00）に自動実行されます
- Kiroのレポートは UTC 00:00（JST 09:00）に生成されるため、1時間の余裕を持たせています
- 取り込み対象は前日分のCSVファイルです
- 同一ユーザー・同一日付のデータは上書き（Upsert）されます

### 手動でCSVを取り込みたい場合

AWSコンソールまたはAWS CLIからLambdaを手動実行できます。

前日分のみ取り込む場合（デフォルト動作）:

```bash
aws lambda invoke \
  --function-name kiro-dashboard-csv-importer \
  --region ap-northeast-1 \
  output.json
```

過去7日分を一括取り込みする場合:

```bash
aws lambda invoke \
  --function-name kiro-dashboard-csv-importer \
  --region ap-northeast-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"days_back": 7}' \
  output.json
```

日付範囲を指定して取り込む場合:

```bash
aws lambda invoke \
  --function-name kiro-dashboard-csv-importer \
  --region ap-northeast-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"start_date": "2026-03-01", "end_date": "2026-03-22"}' \
  output.json
```

> **補足**: 同一ユーザー・同一日付のデータは上書き（Upsert）されるため、重複取り込みの心配はありません。

## IP制限の変更

許可IPアドレスを変更する場合は、`settings.ini` の `[ip_restriction]` セクションを編集し、再デプロイしてください。

```ini
[ip_restriction]
allowed_ips = xxx.xxx.xxx.xxx,yyy.yyy.yyy.yyy,新しいIP,...
```

## 設定ファイル（settings.ini）

すべての環境依存値は `settings.ini` で管理しています。コードの変更なしに環境を切り替えられます。

```ini
[kiro_report]
# KiroユーザーアクティビティレポートのS3バケット名
source_bucket = kiro-user-activity-reports-{任意の識別子}
# レポートCSVのS3プレフィックス
source_prefix = user-activity-reports/AWSLogs/{AWSアカウントID}/KiroLogs/user_report/us-east-1
# レポート元S3バケットのリージョン
source_region = us-east-1

[dashboard]
# ダッシュボード用DynamoDBテーブル名
table_name = kiro-user-activity
# ユーザー名管理用DynamoDBテーブル名
user_names_table_name = kiro-user-names
# フロントエンド用S3バケット名
frontend_bucket_name = kiro-dashboard-frontend-{任意の識別子}
# デプロイ先リージョン
deploy_region = ap-northeast-1

[ip_restriction]
# 許可するIPアドレス（カンマ区切り）
allowed_ips = xxx.xxx.xxx.xxx,yyy.yyy.yyy.yyy
```

### カスタマイズ例

- 別のKiroレポートバケットを使う場合 → `[kiro_report]` セクションを変更
- フロントエンドバケット名を変える場合 → `[dashboard]` の `frontend_bucket_name` を変更
- ユーザー名テーブル名を変える場合 → `[dashboard]` の `user_names_table_name` を変更
- IP制限を変更する場合 → `[ip_restriction]` の `allowed_ips` を変更

## リソースの削除

```bash
cd kiro-dashboard/cdk
cdk destroy
```

> **注意**: DynamoDBテーブルは `RemovalPolicy.RETAIN` に設定されているため、スタック削除後も残ります。
> テーブルも削除したい場合は、AWSコンソールから手動で削除してください。
