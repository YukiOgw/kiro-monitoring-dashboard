"""KiroユーザーアクティビティCSVをS3から取得しDynamoDBに書き込むLambda"""
import csv
import io
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import boto3


TABLE_NAME = os.environ["TABLE_NAME"]
SOURCE_BUCKET = os.environ["SOURCE_BUCKET"]
SOURCE_PREFIX = os.environ["SOURCE_PREFIX"]

s3_client = boto3.client("s3", region_name="us-east-1")
dynamodb = boto3.resource("dynamodb", region_name="ap-northeast-1")
table = dynamodb.Table(TABLE_NAME)


def handler(event: dict, context: Any) -> dict:
    """CSVを取り込む。日数指定で過去分の一括取り込みにも対応

    Args:
        event (dict): イベント。以下のパラメータをサポート:
            - days_back (int): 遡る日数（デフォルト: 1 = 前日のみ）
            - start_date (str): 開始日（YYYY-MM-DD形式、days_backより優先）
            - end_date (str): 終了日（YYYY-MM-DD形式、デフォルト: 前日）
        context (Any): Lambdaコンテキスト

    Returns:
        dict: 処理結果
    """
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)

    # 終了日の決定
    end_date_str = event.get("end_date")
    if end_date_str:
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        end_date = yesterday

    # 開始日の決定
    start_date_str = event.get("start_date")
    if start_date_str:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        days_back = int(event.get("days_back", 1))
        start_date = now - timedelta(days=days_back)

    print(f"取り込み期間: {start_date.strftime('%Y-%m-%d')} 〜 {end_date.strftime('%Y-%m-%d')}")

    total_records = 0
    total_files = 0
    current_date = start_date

    while current_date <= end_date:
        date_prefix = current_date.strftime("%Y/%m/%d/00/")
        full_prefix = f"{SOURCE_PREFIX}/{date_prefix}"

        print(f"CSVファイルを検索中: s3://{SOURCE_BUCKET}/{full_prefix}")

        csv_keys = _list_csv_keys(full_prefix)
        for key in csv_keys:
            records = _process_csv(key)
            total_records += records
            total_files += 1

        current_date += timedelta(days=1)

    msg = f"{total_files}ファイルから{total_records}件のレコードを取り込みました"
    print(f"処理完了: {msg}")
    return {"statusCode": 200, "body": msg}


def _list_csv_keys(prefix: str) -> list[str]:
    """指定プレフィックス配下のCSVファイルキーを取得する

    Args:
        prefix (str): S3プレフィックス

    Returns:
        list[str]: CSVファイルのS3キーリスト
    """
    keys = []
    paginator = s3_client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=SOURCE_BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".csv"):
                keys.append(obj["Key"])
    print(f"CSVファイル {len(keys)}件を検出: {keys}")
    return keys


def _process_csv(key: str) -> int:
    """S3上のCSVファイルを読み込みDynamoDBに書き込む

    Args:
        key (str): S3オブジェクトキー

    Returns:
        int: 書き込んだレコード数
    """
    print(f"CSVファイルを処理中: {key}")
    response = s3_client.get_object(Bucket=SOURCE_BUCKET, Key=key)
    body = response["Body"].read().decode("utf-8")
    reader = csv.DictReader(io.StringIO(body))

    count = 0
    with table.batch_writer() as batch:
        for row in reader:
            item = _build_item(row)
            if item:
                batch.put_item(Item=item)
                count += 1

    print(f"  {key}: {count}件書き込み完了")
    return count


def _build_item(row: dict) -> dict | None:
    """CSVの1行からDynamoDBアイテムを構築する

    Args:
        row (dict): CSVの1行データ

    Returns:
        dict | None: DynamoDBアイテム。必須フィールドが欠けている場合はNone
    """
    user_id = row.get("UserId", "").strip()
    date = row.get("Date", "").strip()

    if not user_id or not date:
        return None

    return {
        "UserId": user_id,
        "Date": date,
        "ClientType": row.get("Client_Type", ""),
        "SubscriptionTier": row.get("Subscription_Tier", ""),
        "TotalMessages": _to_int(row.get("Total_messages", "0")),
        "ChatConversations": _to_int(row.get("Chat_Conversations", "0")),
        "CreditsUsed": _to_decimal(row.get("Credits_Used", "0")),
        "OverageEnabled": row.get("Overage_Enabled", ""),
        "OverageCap": _to_int(row.get("Overage_Cap", "0")),
        "OverageCreditsUsed": _to_decimal(row.get("Overage_Credits_Used", "0")),
    }


def _to_int(value: str) -> int:
    """文字列を整数に変換する。小数値が来た場合はDecimal経由で四捨五入する

    Args:
        value (str): 変換対象の文字列

    Returns:
        int: 変換後の整数値
    """
    if not value or not value.strip():
        return 0
    return int(
        Decimal(value.strip()).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )


def _to_decimal(value: str) -> Decimal:
    """文字列をDecimal型に変換する。小数点第2位で四捨五入する

    Args:
        value (str): 変換対象の文字列

    Returns:
        Decimal: 変換後のDecimal値
    """
    if not value or not value.strip():
        return Decimal("0")
    return Decimal(value.strip()).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
