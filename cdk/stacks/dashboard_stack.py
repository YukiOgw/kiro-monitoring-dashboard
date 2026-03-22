"""Kiroユーザーアクティビティダッシュボード CDKスタック"""
import configparser
from pathlib import Path

from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    aws_dynamodb as dynamodb,
    aws_lambda as lambda_,
    aws_iam as iam,
    aws_apigateway as apigw,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
    aws_events as events,
    aws_events_targets as targets,
    CfnOutput,
)
from constructs import Construct


def _load_settings() -> configparser.ConfigParser:
    """settings.iniから設定を読み込む

    Returns:
        configparser.ConfigParser: 設定オブジェクト

    Raises:
        FileNotFoundError: settings.iniが見つからない場合
    """
    settings_path = Path(__file__).resolve().parent.parent.parent / "settings.ini"
    if not settings_path.exists():
        raise FileNotFoundError(f"設定ファイルが見つかりません: {settings_path}")
    config = configparser.ConfigParser()
    config.read(str(settings_path), encoding="utf-8")
    return config


_config = _load_settings()

# settings.iniから読み込み
KIRO_REPORT_BUCKET = _config.get("kiro_report", "source_bucket")
KIRO_REPORT_PREFIX = _config.get("kiro_report", "source_prefix")
SOURCE_REGION = _config.get("kiro_report", "source_region")
TABLE_NAME = _config.get("dashboard", "table_name")
USER_NAMES_TABLE_NAME = _config.get("dashboard", "user_names_table_name")
FRONTEND_BUCKET_NAME = _config.get("dashboard", "frontend_bucket_name")
ALLOWED_IPS = [
    ip.strip() for ip in _config.get("ip_restriction", "allowed_ips").split(",")
]


class KiroDashboardStack(Stack):
    """Kiroダッシュボードのインフラを定義するスタック"""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # DynamoDB テーブル
        table = self._create_dynamodb_table()

        # ユーザー名管理テーブル
        user_names_table = self._create_user_names_table()

        # CSV取り込みLambda
        csv_importer = self._create_csv_importer_lambda(table)

        # EventBridge Scheduler（毎日JST 10:00 = UTC 01:00）
        self._create_schedule(csv_importer)

        # API Lambda
        api_lambda = self._create_api_lambda(table, user_names_table)

        # API Gateway
        api = self._create_api_gateway(api_lambda)

        # フロントエンド用S3バケット（静的ホスティング + IP制限）
        frontend_bucket = self._create_frontend_bucket()

        # フロントエンドデプロイ
        self._deploy_frontend(frontend_bucket, api)

        # 出力
        CfnOutput(self, "DashboardURL", value=frontend_bucket.bucket_website_url)
        CfnOutput(self, "ApiURL", value=api.url)

    def _create_dynamodb_table(self) -> dynamodb.Table:
        """ユーザーアクティビティデータを格納するDynamoDBテーブルを作成する

        Returns:
            dynamodb.Table: 作成されたテーブル
        """
        return dynamodb.Table(
            self,
            "KiroActivityTable",
            table_name=TABLE_NAME,
            partition_key=dynamodb.Attribute(
                name="UserId", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="Date", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )

    def _create_user_names_table(self) -> dynamodb.Table:
        """ユーザーID→ユーザー名のマッピングテーブルを作成する

        Returns:
            dynamodb.Table: 作成されたテーブル
        """
        return dynamodb.Table(
            self,
            "UserNamesTable",
            table_name=USER_NAMES_TABLE_NAME,
            partition_key=dynamodb.Attribute(
                name="UserId", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )

    def _create_csv_importer_lambda(self, table: dynamodb.Table) -> lambda_.Function:
        """S3からCSVを取得しDynamoDBに書き込むLambdaを作成する

        Args:
            table (dynamodb.Table): 書き込み先テーブル

        Returns:
            lambda_.Function: 作成されたLambda関数
        """
        fn = lambda_.Function(
            self,
            "CsvImporterFunction",
            function_name="kiro-dashboard-csv-importer",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_asset("../lambda/csv_importer"),
            timeout=Duration.minutes(5),
            memory_size=256,
            environment={
                "TABLE_NAME": table.table_name,
                "SOURCE_BUCKET": KIRO_REPORT_BUCKET,
                "SOURCE_PREFIX": KIRO_REPORT_PREFIX,
            },
        )
        table.grant_write_data(fn)

        # us-east-1のS3バケットへの読み取り権限
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:ListBucket"],
                resources=[
                    f"arn:aws:s3:::{KIRO_REPORT_BUCKET}",
                    f"arn:aws:s3:::{KIRO_REPORT_BUCKET}/*",
                ],
            )
        )
        return fn

    def _create_schedule(self, fn: lambda_.Function) -> None:
        """毎日JST 10:00にLambdaを実行するスケジュールを作成する

        Args:
            fn (lambda_.Function): 実行対象のLambda関数
        """
        rule = events.Rule(
            self,
            "DailyImportRule",
            rule_name="kiro-dashboard-daily-import",
            schedule=events.Schedule.cron(minute="0", hour="1"),  # UTC 01:00 = JST 10:00
        )
        rule.add_target(targets.LambdaFunction(fn))

    def _create_api_lambda(
        self,
        table: dynamodb.Table,
        user_names_table: dynamodb.Table,
    ) -> lambda_.Function:
        """API用Lambdaを作成する

        Args:
            table (dynamodb.Table): 読み取り元テーブル
            user_names_table (dynamodb.Table): ユーザー名テーブル

        Returns:
            lambda_.Function: 作成されたLambda関数
        """
        fn = lambda_.Function(
            self,
            "ApiFunction",
            function_name="kiro-dashboard-api",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_asset("../lambda/api"),
            timeout=Duration.seconds(30),
            memory_size=128,
            environment={
                "TABLE_NAME": table.table_name,
                "USER_NAMES_TABLE_NAME": user_names_table.table_name,
            },
        )
        table.grant_read_data(fn)
        user_names_table.grant_read_data(fn)
        return fn

    def _create_api_gateway(self, fn: lambda_.Function) -> apigw.RestApi:
        """API Gatewayを作成する

        Args:
            fn (lambda_.Function): バックエンドLambda関数

        Returns:
            apigw.RestApi: 作成されたAPI Gateway
        """
        api = apigw.RestApi(
            self,
            "KiroDashboardApi",
            rest_api_name="kiro-dashboard-api",
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=apigw.Cors.ALL_ORIGINS,
                allow_methods=apigw.Cors.ALL_METHODS,
            ),
        )
        integration = apigw.LambdaIntegration(fn)
        activity = api.root.add_resource("activity")
        activity.add_method("GET", integration)
        return api

    def _create_frontend_bucket(self) -> s3.Bucket:
        """静的ホスティング用S3バケットをIP制限付きで作成する

        Returns:
            s3.Bucket: 作成されたバケット
        """
        bucket = s3.Bucket(
            self,
            "FrontendBucket",
            bucket_name=FRONTEND_BUCKET_NAME,
            website_index_document="index.html",
            public_read_access=False,
            block_public_access=s3.BlockPublicAccess(
                block_public_acls=True,
                ignore_public_acls=True,
                block_public_policy=False,
                restrict_public_buckets=False,
            ),
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # IP制限付きバケットポリシー
        bucket.add_to_resource_policy(
            iam.PolicyStatement(
                effect=iam.Effect.ALLOW,
                principals=[iam.AnyPrincipal()],
                actions=["s3:GetObject"],
                resources=[f"{bucket.bucket_arn}/*"],
                conditions={
                    "IpAddress": {
                        "aws:SourceIp": ALLOWED_IPS,
                    }
                },
            )
        )
        return bucket

    def _deploy_frontend(self, bucket: s3.Bucket, api: apigw.RestApi) -> None:
        """フロントエンド資材をS3にデプロイする

        Args:
            bucket (s3.Bucket): デプロイ先バケット
            api (apigw.RestApi): API GatewayのURL参照用
        """
        s3deploy.BucketDeployment(
            self,
            "DeployFrontend",
            sources=[s3deploy.Source.asset("../frontend")],
            destination_bucket=bucket,
        )
