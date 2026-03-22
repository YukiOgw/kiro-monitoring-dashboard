"""Kiroダッシュボード用API Lambda"""
import json
import os
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key


TABLE_NAME = os.environ["TABLE_NAME"]
USER_NAMES_TABLE_NAME = os.environ.get("USER_NAMES_TABLE_NAME", "")

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)
user_names_table = (
    dynamodb.Table(USER_NAMES_TABLE_NAME) if USER_NAMES_TABLE_NAME else None
)


def handler(event: dict, context: Any) -> dict:
    """API Gatewayからのリクエストを処理する

    Args:
        event (dict): API Gatewayイベント
        context (Any): Lambdaコンテキスト

    Returns:
        dict: API Gatewayレスポンス

    クエリパラメータ:
        user_id (str): 特定ユーザーのデータを取得（省略時は全ユーザー）
        start_date (str): 開始日（YYYY-MM-DD形式）
        end_date (str): 終了日（YYYY-MM-DD形式）
    """
    params = event.get("queryStringParameters") or {}
    user_id = params.get("user_id")
    start_date = params.get("start_date")
    end_date = params.get("end_date")

    try:
        if user_id:
            items = _query_by_user(user_id, start_date, end_date)
        else:
            items = _scan_all(start_date, end_date)

        # ユーザー名マッピングを取得してレスポンスに含める
        user_name_map = _get_user_name_map()

        return _response(200, {
            "data": items,
            "userNames": user_name_map,
        })
    except Exception as e:
        print(f"エラー発生: {e}")
        return _response(500, {"error": str(e)})


def _get_user_name_map() -> dict[str, str]:
    """ユーザー名テーブルから全マッピングを取得する

    Returns:
        dict[str, str]: UserId→UserNameのマッピング辞書
    """
    if not user_names_table:
        return {}

    try:
        name_map: dict[str, str] = {}
        scan_kwargs: dict[str, Any] = {}
        while True:
            response = user_names_table.scan(**scan_kwargs)
            for item in response.get("Items", []):
                uid = item.get("UserId", "")
                uname = item.get("UserName", "")
                if uid and uname:
                    name_map[uid] = uname
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
        return name_map
    except Exception as e:
        print(f"ユーザー名テーブル読み取りエラー: {e}")
        return {}


def _query_by_user(
    user_id: str,
    start_date: str | None,
    end_date: str | None,
) -> list[dict]:
    """特定ユーザーのデータをクエリする

    Args:
        user_id (str): ユーザーID
        start_date (str | None): 開始日
        end_date (str | None): 終了日

    Returns:
        list[dict]: クエリ結果
    """
    key_condition = Key("UserId").eq(user_id)
    if start_date and end_date:
        key_condition = key_condition & Key("Date").between(
            start_date, end_date
        )
    elif start_date:
        key_condition = key_condition & Key("Date").gte(start_date)
    elif end_date:
        key_condition = key_condition & Key("Date").lte(end_date)

    response = table.query(KeyConditionExpression=key_condition)
    return response.get("Items", [])


def _scan_all(
    start_date: str | None,
    end_date: str | None,
) -> list[dict]:
    """全ユーザーのデータをスキャンする

    Args:
        start_date (str | None): 開始日
        end_date (str | None): 終了日

    Returns:
        list[dict]: スキャン結果
    """
    scan_kwargs: dict[str, Any] = {}

    if start_date and end_date:
        scan_kwargs["FilterExpression"] = (
            Key("Date").between(start_date, end_date)
        )
    elif start_date:
        scan_kwargs["FilterExpression"] = Key("Date").gte(start_date)
    elif end_date:
        scan_kwargs["FilterExpression"] = Key("Date").lte(end_date)

    items: list[dict] = []
    while True:
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return items


def _response(status_code: int, body: dict) -> dict:
    """API Gatewayレスポンスを構築する

    Args:
        status_code (int): HTTPステータスコード
        body (dict): レスポンスボディ

    Returns:
        dict: API Gatewayレスポンス
    """
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body, default=str, ensure_ascii=False),
    }
