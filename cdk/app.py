#!/usr/bin/env python3
"""Kiroユーザーアクティビティダッシュボード CDKアプリケーション"""
import configparser
from pathlib import Path

import aws_cdk as cdk

from stacks.dashboard_stack import KiroDashboardStack


def _load_deploy_region() -> str:
    """settings.iniからデプロイ先リージョンを読み込む

    Returns:
        str: デプロイ先リージョン
    """
    settings_path = Path(__file__).resolve().parent.parent / "settings.ini"
    config = configparser.ConfigParser()
    config.read(str(settings_path), encoding="utf-8")
    return config.get("dashboard", "deploy_region")


app = cdk.App()

KiroDashboardStack(
    app,
    "KiroDashboardStack",
    env=cdk.Environment(region=_load_deploy_region()),
)

app.synth()
