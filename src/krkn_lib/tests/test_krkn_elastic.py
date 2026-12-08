import datetime
import os
import time
import uuid
import unittest
from unittest import mock

from elasticsearch import AuthorizationException, NotFoundError, RequestError
from opensearchpy import NotFoundError as OpenSearchNotFoundError

from krkn_lib.elastic.krkn_elastic import (
    DETECT_BACKEND_MAX_ATTEMPTS,
    KrknElastic,
)
from krkn_lib.models.elastic.models import (
    ElasticAlert,
    ElasticChaosRunTelemetry,
    ElasticMetric,
)
from krkn_lib.gpu import GpuScenarioTelemetry
from krkn_lib.models.telemetry import ChaosRunTelemetry, ScenarioTelemetry
from krkn_lib.tests import BaseTest
from krkn_lib.utils import SafeLogger


class TestKrknElasticTelemetry(unittest.TestCase):
    def setUp(self):
        self.client = KrknElastic.__new__(KrknElastic)
        self.client.safe_logger = mock.Mock(spec=SafeLogger)
        self.client.es = mock.Mock()
        self.client._gpu_prepared_indices = {}
        self.indices = self.client.es.indices

    @staticmethod
    def _gpu_run():
        run = ChaosRunTelemetry()
        scenario = ScenarioTelemetry()
        scenario.gpu = GpuScenarioTelemetry(fault_type="vram-pressure")
        run.scenarios.append(scenario)
        return run

    def test_index_mapping_keeps_gpu_telemetry_in_source_only(self):
        mapping = ElasticChaosRunTelemetry.index_mapping()
        scenarios = mapping["properties"]["scenarios"]
        self.assertEqual(scenarios["type"], "nested")
        self.assertEqual(
            scenarios["properties"]["gpu"], {"type": "object", "enabled": False}
        )

    def test_prepare_creates_new_index_with_canonical_mapping(self):
        for not_found in (NotFoundError, OpenSearchNotFoundError):
            with self.subTest(backend=not_found.__module__):
                self.indices.create.reset_mock()
                self.indices.get.side_effect = not_found(404, "missing", {})
                self.client.prepare_telemetry_index("runs")
                self.indices.create.assert_called_once_with(
                    index="runs",
                    body={"mappings": ElasticChaosRunTelemetry.index_mapping()},
                )

    def test_prepare_returns_when_index_creation_is_forbidden(self):
        for require_gpu in (False, True):
            with self.subTest(require_gpu=require_gpu):
                self.indices.get.side_effect = NotFoundError(404, "missing", {})
                self.indices.create.side_effect = AuthorizationException(
                    403, "denied", {}
                )
                if require_gpu:
                    self.client._gpu_prepared_indices["runs"] = self.client.es

                self.client.prepare_telemetry_index(
                    "runs", require_gpu=require_gpu
                )

                self.indices.create.assert_called_once_with(
                    index="runs",
                    body={"mappings": ElasticChaosRunTelemetry.index_mapping()},
                )
                self.client.safe_logger.warning.assert_called_once()
                warning = self.client.safe_logger.warning.call_args.args[0]
                self.assertIn("runs", warning)
                self.assertIn("template", warning)
                if require_gpu:
                    self.assertIn("GPU", warning)
                    self.assertEqual(
                        self.client.push_telemetry(self._gpu_run(), "runs"), -1
                    )
                    self.client.es.index.assert_not_called()

                    self.indices.get.side_effect = None
                    self.indices.get.return_value = {
                        "runs": {"mappings": ElasticChaosRunTelemetry.index_mapping()}
                    }
                    self.client.prepare_telemetry_index("runs", require_gpu=True)
                    self.assertGreaterEqual(
                        self.client.push_telemetry(self._gpu_run(), "runs"), 0
                    )
                    self.client.es.index.assert_called_once()

                self.indices.create.reset_mock()
                self.client.safe_logger.warning.reset_mock()

    def test_prepare_updates_only_the_write_index_of_an_alias(self):
        self.indices.get.return_value = {
            "runs-1": {
                "aliases": {"runs": {"is_write_index": False}},
                "mappings": {"properties": {"scenarios": {"type": "object"}}},
            },
            "runs-2": {
                "aliases": {"runs": {"is_write_index": True}},
                "mappings": {"properties": {"scenarios": {"type": "nested"}}},
            },
        }
        self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.indices.put_mapping.assert_called_once_with(
            index="runs-2",
            body={"properties": {"scenarios": {
                "type": "nested",
                "properties": {"gpu": {"type": "object", "enabled": False}},
            }}},
        )

    def test_prepare_adds_scenarios_mapping_when_missing(self):
        self.indices.get.return_value = {"runs": {"mappings": {}}}
        self.client.prepare_telemetry_index("runs", require_gpu=True)
        scenarios = self.indices.put_mapping.call_args.kwargs["body"]["properties"]["scenarios"]
        self.assertEqual(scenarios["type"], "nested")
        self.assertFalse(scenarios["properties"]["gpu"]["enabled"])

    def test_prepare_rejects_incompatible_mappings_only_for_gpu(self):
        for scenarios in (
            {"type": "object"},
            {"type": "nested", "properties": {"gpu": {"type": "object"}}},
        ):
            with self.subTest(scenarios=scenarios):
                self.indices.get.return_value = {
                    "runs": {"mappings": {"properties": {"scenarios": scenarios}}}
                }
                self.client.prepare_telemetry_index("runs")
                with self.assertRaisesRegex(ValueError, "use a new index"):
                    self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.indices.put_mapping.assert_not_called()

    def test_prepare_checks_index_created_by_concurrent_runner(self):
        self.indices.get.side_effect = [
            NotFoundError(404, "missing", {}),
            {"runs": {"mappings": ElasticChaosRunTelemetry.index_mapping()}},
        ]
        self.indices.create.side_effect = RequestError(
            400, "resource_already_exists_exception", {}
        )
        self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.assertEqual(self.indices.get.call_count, 2)
        self.indices.put_mapping.assert_not_called()

    def test_prepare_does_not_ignore_a_denied_mapping_update(self):
        self.indices.get.return_value = {"runs": {"mappings": {}}}
        self.indices.put_mapping.side_effect = AuthorizationException(
            403, "denied", {}
        )
        with self.assertRaises(AuthorizationException):
            self.client.prepare_telemetry_index("runs", require_gpu=True)

    def test_gpu_telemetry_requires_explicit_mapping_preparation(self):
        run = self._gpu_run()
        self.indices.get.return_value = {
            "runs": {"mappings": ElasticChaosRunTelemetry.index_mapping()}
        }

        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.indices.get.assert_not_called()
        self.client.es.index.assert_not_called()

        self.client.prepare_telemetry_index("runs")
        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.client.es.index.assert_not_called()

        self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.assertGreaterEqual(self.client.push_telemetry(run, "runs"), 0)
        self.indices.get.assert_called_with(index="runs")
        self.assertEqual(self.indices.get.call_count, 2)
        self.client.es.index.assert_called_once()
        indexed = self.client.es.index.call_args.kwargs["body"]
        self.assertEqual(
            indexed["scenarios"][0]["gpu"],
            run.scenarios[0].gpu.to_dict(),
        )

        self.assertEqual(self.client.push_telemetry(run, "other"), -1)
        self.client.es.index.assert_called_once()

    def test_unprepared_gpu_index_logs_actionable_guidance(self):
        result = self.client.push_telemetry(self._gpu_run(), "runs")
        self.assertEqual(result, -1)
        self.client.es.index.assert_not_called()
        self.client.safe_logger.error.assert_called_once_with(
            "GPU telemetry index runs is not prepared; call "
            "prepare_telemetry_index(index, require_gpu=True) "
            "before push_telemetry"
        )

    def test_gpu_preparation_of_missing_index_allows_write(self):
        run = self._gpu_run()
        self.indices.get.side_effect = NotFoundError(404, "missing", {})

        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.client.prepare_telemetry_index("runs", require_gpu=True)

        self.indices.create.assert_called_once()
        self.assertGreaterEqual(self.client.push_telemetry(run, "runs"), 0)
        self.client.es.index.assert_called_once()

    def test_failed_gpu_repreparation_blocks_later_write(self):
        run = self._gpu_run()
        self.indices.get.return_value = {
            "runs": {"mappings": ElasticChaosRunTelemetry.index_mapping()}
        }
        self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.indices.get.return_value = {
            "runs": {
                "mappings": {"properties": {"scenarios": {"type": "object"}}}
            }
        }

        with self.assertRaisesRegex(ValueError, "use a new index"):
            self.client.prepare_telemetry_index("runs", require_gpu=True)

        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.client.es.index.assert_not_called()

    def test_gpu_preparation_does_not_authorize_another_backend_client(self):
        run = self._gpu_run()
        self.indices.get.return_value = {
            "runs": {"mappings": ElasticChaosRunTelemetry.index_mapping()}
        }
        self.client.prepare_telemetry_index("runs", require_gpu=True)
        self.client.es = mock.Mock(spec=["index"])

        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.client.es.index.assert_not_called()

    def test_gpu_preparation_fails_when_mapping_cannot_be_inspected(self):
        self.indices.get.side_effect = AuthorizationException(
            403, "denied", {}
        )
        with self.assertRaises(AuthorizationException):
            self.client.prepare_telemetry_index("runs", require_gpu=True)
        run = self._gpu_run()

        self.assertEqual(self.client.push_telemetry(run, "runs"), -1)
        self.indices.get.assert_called_once_with(index="runs")
        self.client.es.index.assert_not_called()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_push_telemetry_exception_logs_error_not_info(
        self, mock_es_class, mock_requests_get
    ):
        response = mock_requests_get.return_value
        response.status_code = 200
        response.json.return_value = {"version": {"number": "7.17"}}
        mock_es_instance = mock_es_class.return_value
        mock_es_instance.index.side_effect = Exception("timeout")
        mock_logger = mock.Mock(spec=SafeLogger)
        client = KrknElastic(mock_logger, "http://localhost", 9200)

        self.assertEqual(
            client.push_telemetry(ChaosRunTelemetry(), "test-index"), -1
        )
        mock_es_instance.index.assert_called_once()
        mock_logger.error.assert_called_once()
        self.assertIn("timeout", mock_logger.error.call_args.args[0])
        for call in mock_logger.info.call_args_list:
            self.assertNotIn("timeout", call.args[0])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_push_telemetry(
        self, mock_opensearch_class, mock_requests_get
    ):
        response = mock_requests_get.return_value
        response.status_code = 200
        response.json.return_value = {"version": {"distribution": "opensearch"}}
        mock_client = mock_opensearch_class.return_value
        client = KrknElastic(SafeLogger(), "https://opensearch.example.com", 9200)
        run = ChaosRunTelemetry()
        run.run_uuid = "test-run"
        index = "test-opensearch-telemetry"

        self.assertGreaterEqual(client.push_telemetry(run, index), 0)
        mock_client.index.assert_called_once()
        self.assertEqual(mock_client.index.call_args.kwargs["index"], index)
        self.assertEqual(
            mock_client.index.call_args.kwargs["body"]["run_uuid"], run.run_uuid
        )


class TestKrknElastic(BaseTest):

    def test_push_search_alert(self):
        run_uuid = str(uuid.uuid4())
        index = "test-push-alert"
        alert_1 = ElasticAlert(
            alert="alert_1",
            severity="WARNING",
            created_at=datetime.datetime.now(),
            run_uuid=run_uuid,
            phase="pre",
        )
        alert_2 = ElasticAlert(
            alert="alert_2",
            severity="ERROR",
            created_at=datetime.datetime.now(),
            run_uuid=run_uuid,
            phase="post",
        )
        result = self.lib_elastic.push_alert(alert_1, index)
        self.assertNotEqual(result, -1)
        result = self.lib_elastic.push_alert(alert_2, index)
        self.assertNotEqual(result, -1)
        time.sleep(1)
        alerts = self.lib_elastic.search_alert(run_uuid, index)
        self.assertEqual(len(alerts), 2)

        alert = next(alert for alert in alerts if alert.alert == "alert_1")
        self.assertIsNotNone(alert)
        self.assertEqual(alert.severity, "WARNING")
        self.assertEqual(alert.phase, "pre")

        alert = next(alert for alert in alerts if alert.alert == "alert_2")
        self.assertIsNotNone(alert)
        self.assertEqual(alert.severity, "ERROR")
        self.assertEqual(alert.phase, "post")

    def test_push_search_metric(self):
        run_uuid = str(uuid.uuid4())
        index = "test-push-metric"
        timestamp = datetime.datetime.now()
        metric_1 = ElasticMetric(
            run_uuid=run_uuid,
            metricName="metric_1",
            timestamp=timestamp,
            value=1.0,
        )
        result = self.lib_elastic.push_metric(metric_1, index)
        self.assertNotEqual(result, -1)
        time.sleep(1)
        metrics = self.lib_elastic.search_metric(run_uuid, index)
        self.assertEqual(len(metrics), 1)
        metric = metrics[0]

        self.assertIsNotNone(metric)
        self.assertEqual(
            metric.timestamp, timestamp.strftime("%Y-%m-%dT%H:%M:%S.%f")
        )
        self.assertEqual(metric.run_uuid, run_uuid)
        self.assertEqual(metric["value"], 1.0)

    def test_push_search_telemetry(self):
        run_uuid = str(uuid.uuid4())
        index = "test-push-telemetry"
        example_data = self.get_ChaosRunTelemetry_json(run_uuid)
        telemetry = ChaosRunTelemetry(json_dict=example_data)
        res = self.lib_elastic.push_telemetry(telemetry, index)
        self.assertNotEqual(res, -1)
        time.sleep(3)
        result = self.lib_elastic.search_telemetry(
            run_uuid=run_uuid, index=index
        )

        self.assertEqual(len(result), 1)

    def test_upload_metric_to_elasticsearch(self):
        bad_metric_uuid = str(uuid.uuid4())
        good_metric_uuid = str(uuid.uuid4())
        name = f"metric-{self.get_random_string(5)}"
        index = "test-upload-metric"
        # testing bad metric
        self.lib_elastic.upload_metrics_to_elasticsearch(
            run_uuid=bad_metric_uuid,
            raw_data={
                "name": 1,
                "timestamp": "bad",
                "value": "bad",
            },
            index=index,
        )

        self.assertEqual(
            len(self.lib_elastic.search_metric(bad_metric_uuid, index)), 0
        )

        time_now = datetime.datetime.now()
        self.lib_elastic.upload_metrics_to_elasticsearch(
            run_uuid=good_metric_uuid,
            raw_data=[{"name": name, "timestamp": time_now, "value": 3.14}],
            index=index,
        )
        time.sleep(1)
        metric = self.lib_elastic.search_metric(good_metric_uuid, index)
        self.assertEqual(len(metric), 1)
        self.assertEqual(metric[0].name, name)
        self.assertEqual(
            metric[0].timestamp, time_now.strftime("%Y-%m-%dT%H:%M:%S.%f")
        )
        self.assertEqual(metric[0].value, 3.14)

    def test_search_alert_not_existing(self):
        self.assertEqual(
            len(self.lib_elastic.search_alert("notexisting", "notexisting")), 0
        )

    def test_search_metric_not_existing(self):
        self.assertEqual(
            len(self.lib_elastic.search_metric("notexisting", "notexisting")),
            0,
        )

    def test_search_telemetry_not_existing(self):
        self.assertEqual(
            len(
                self.lib_elastic.search_telemetry("notexisting", "notexisting")
            ),
            0,
        )

    def test_upload_correct(self):
        timestamp = datetime.datetime.now()
        run_uuid = str(uuid.uuid4())
        index = "chaos_test"
        time = self.lib_elastic.upload_data_to_elasticsearch(
            {"timestamp": timestamp, "run_uuid": run_uuid}, index
        )
        self.assertGreater(time, 0)

    def test_upload_no_index(self):
        time = self.lib_elastic.upload_data_to_elasticsearch(
            {"timestamp": datetime.datetime.now()}, ""
        )

        self.assertEqual(time, 0)

    def test_upload_bad_es_url(self):
        elastic = KrknElastic(
            SafeLogger(),
            "http://localhost",
        )
        time = elastic.upload_data_to_elasticsearch(
            {"timestamp": datetime.datetime.now()}, "chaos_test"
        )

        self.assertEqual(time, -1)

    def _testupload_blank_es_url(self):
        es_url = ""
        with self.assertRaises(Exception):
            _ = KrknElastic(
                SafeLogger(),
                es_url,
            )

    def test_push_alert_no_es_client(self):
        """Test push_alert returns -1 when es client is not initialized"""
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        alert = ElasticAlert(
            alert="test", severity="WARNING", run_uuid="test-uuid"
        )
        result = elastic.push_alert(alert, "test-index")
        self.assertEqual(result, -1)

    def test_push_metric_no_es_client(self):
        """Test push_metric returns -1 when es client is not initialized"""
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        metric = ElasticMetric(run_uuid="test-uuid")
        result = elastic.push_metric(metric, "test-index")
        self.assertEqual(result, -1)

    def test_push_telemetry_no_es_client(self):
        """Test push_telemetry returns -1 when es not initialized"""
        run_uuid = str(uuid.uuid4())
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        telemetry = ChaosRunTelemetry(
            json_dict=self.get_ChaosRunTelemetry_json(run_uuid)
        )
        result = elastic.push_telemetry(telemetry, "test-index")
        self.assertEqual(result, -1)

    def test_search_alert_no_es_client(self):
        """Test search_alert returns [] when es client is not initialized"""
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        result = elastic.search_alert("test-uuid", "test-index")
        self.assertEqual(result, [])

    def test_search_metric_no_es_client(self):
        """Test search_metric returns [] when es client is not initialized"""
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        result = elastic.search_metric("test-uuid", "test-index")
        self.assertEqual(result, [])

    def test_search_telemetry_no_es_client(self):
        """Test search_telemetry returns [] when es not initialized"""
        elastic = KrknElastic(SafeLogger(), "http://localhost")
        elastic.es = None
        result = elastic.search_telemetry("test-uuid", "test-index")
        self.assertEqual(result, [])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_push_metric_exception_logs_error_not_print(
        self, mock_es_class, mock_requests_get
    ):
        """push_metric exception is logged at error level and not printed."""
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"number": "7.17"},
            "tagline": "You Know, for Search",
        }
        mock_requests_get.return_value = mock_response

        mock_es_instance = mock.MagicMock()
        mock_es_instance.index.side_effect = Exception("connection reset")
        mock_es_class.return_value = mock_es_instance

        mock_logger = mock.MagicMock(spec=SafeLogger)
        client = KrknElastic(mock_logger, "http://localhost", 9200)

        metric = ElasticMetric(run_uuid="test-uuid")
        with mock.patch("builtins.print") as mock_print:
            result = client.push_metric(metric, "test-index")

        self.assertEqual(result, -1)
        mock_logger.error.assert_called()
        mock_print.assert_not_called()


class TestKrknElasticOpenSearch(BaseTest):
    """Test suite for OpenSearch backend support using mocks"""

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_initialization(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test that OpenSearch backend initializes correctly"""
        # Mock auto-detection to return opensearch
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
            username="test_user",
            password="test_pass",
        )

        self.assertIsNotNone(client.es)
        self.assertEqual(client.backend_type, "opensearch")
        mock_opensearch_class.assert_called_once()

    def test_elasticsearch_initialization(self):
        """Test that Elasticsearch backend initializes correctly (default)"""
        self.assertIsNotNone(self.lib_elastic.es)
        self.assertEqual(self.lib_elastic.backend_type, "elasticsearch")

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", False)
    def test_opensearch_not_installed(self, mock_requests_get):
        """Test auto-detecting OpenSearch when not installed raises
        exception"""
        # Mock auto-detection to return opensearch
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        with self.assertRaises(Exception) as context:
            _ = KrknElastic(
                SafeLogger(),
                os.getenv("ELASTIC_URL"),
                int(os.getenv("ELASTIC_PORT")),
            )
        self.assertIn("opensearch-py is not installed", str(context.exception))

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_push_alert(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test push alert with OpenSearch backend"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        run_uuid = str(uuid.uuid4())
        index = "test-opensearch-alert"
        alert = ElasticAlert(
            alert="opensearch_alert_1",
            severity="WARNING",
            created_at=datetime.datetime.now(),
            run_uuid=run_uuid,
        )

        # Mock the index method to succeed
        mock_client.index.return_value = {"result": "created"}

        result = client.push_alert(alert, index)
        self.assertNotEqual(result, -1)

        # Verify index was called with correct parameters
        mock_client.index.assert_called_once()
        call_args = mock_client.index.call_args
        self.assertEqual(call_args[1]["index"], index)
        self.assertIn("body", call_args[1])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_push_metric(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test push metric with OpenSearch backend"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        run_uuid = str(uuid.uuid4())
        index = "test-opensearch-metric"
        timestamp = datetime.datetime.now()
        metric = ElasticMetric(
            run_uuid=run_uuid,
            metricName="opensearch_metric_1",
            timestamp=timestamp,
            value=2.71,
        )

        # Mock the index method to succeed
        mock_client.index.return_value = {"result": "created"}

        result = client.push_metric(metric, index)
        self.assertNotEqual(result, -1)

        # Verify index was called with correct parameters
        mock_client.index.assert_called_once()
        call_args = mock_client.index.call_args
        self.assertEqual(call_args[1]["index"], index)
        self.assertIn("body", call_args[1])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_upload_metrics(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test upload metrics to OpenSearch"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        run_uuid = str(uuid.uuid4())
        name = f"opensearch-metric-{self.get_random_string(5)}"
        index = "test-opensearch-upload-metric"
        time_now = datetime.datetime.now()

        # Mock the push_metric method
        with mock.patch.object(
            client, "push_metric", return_value=1
        ) as mock_push:
            result = client.upload_metrics_to_elasticsearch(
                run_uuid=run_uuid,
                raw_data=[
                    {"name": name, "timestamp": time_now, "value": 3.14}
                ],
                index=index,
            )
            self.assertGreaterEqual(result, 0)
            mock_push.assert_called()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    @mock.patch(
        "krkn_lib.elastic.krkn_elastic.OpenSearchNotFoundError", Exception
    )
    def test_opensearch_search_not_existing(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test searching for non-existing data in OpenSearch"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        # Mock search to raise NotFoundError
        from elasticsearch import NotFoundError

        mock_client.search.side_effect = NotFoundError("test", "not found", {})

        self.assertEqual(
            len(client.search_alert("notexisting", "notexisting")), 0
        )
        self.assertEqual(
            len(client.search_metric("notexisting", "notexisting")), 0
        )
        self.assertEqual(
            len(client.search_telemetry("notexisting", "notexisting")), 0
        )

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_upload_data(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test upload_data_to_elasticsearch with OpenSearch backend"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_client.index.return_value = {"result": "created"}
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        timestamp = datetime.datetime.now()
        run_uuid = str(uuid.uuid4())
        index = "opensearch_chaos_test"
        time_result = client.upload_data_to_elasticsearch(
            {"timestamp": timestamp, "run_uuid": run_uuid}, index
        )
        self.assertGreater(time_result, 0)
        mock_client.index.assert_called_once()

    def test_is_not_found_error_elasticsearch(self):
        """Test _is_not_found_error helper with Elasticsearch NotFoundError"""
        from elasticsearch import NotFoundError

        error = NotFoundError("test", "not found", {})
        result = self.lib_elastic._is_not_found_error(error)
        self.assertTrue(result)

    def test_is_not_found_error_opensearch(self):
        """Test _is_not_found_error helper with OpenSearch NotFoundError"""
        try:
            from opensearchpy import NotFoundError as OpenSearchNotFoundError

            error = OpenSearchNotFoundError("test", "not found", {})
            result = self.lib_elastic._is_not_found_error(error)
            self.assertTrue(result)
        except ImportError:
            self.skipTest("opensearch-py not installed")

    def test_is_not_found_error_other_exception(self):
        """Test _is_not_found_error helper with other exceptions"""
        error = ValueError("some other error")
        result = self.lib_elastic._is_not_found_error(error)
        self.assertFalse(result)

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_search_with_results(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test searching returns results with OpenSearch"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://test-opensearch.example.com",
            9200,
        )

        run_uuid = str(uuid.uuid4())
        index = "test-index"

        # Mock search to return results
        mock_client.search.return_value = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "run_uuid": run_uuid,
                            "metricName": "test_metric",
                            "timestamp": ("2024-01-01T00:00:00.000000"),
                            "value": 1.0,
                        }
                    }
                ]
            }
        }

        metrics = client.search_metric(run_uuid, index)
        self.assertEqual(len(metrics), 1)
        self.assertEqual(metrics[0].run_uuid, run_uuid)

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_url_parsing(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test that OpenSearch URL is correctly parsed"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        # Test with https URL
        client = KrknElastic(
            SafeLogger(),
            "https://opensearch.example.com",
            9200,
        )

        # Verify client was created successfully
        self.assertIsNotNone(client.es)
        self.assertEqual(client.backend_type, "opensearch")

        # Verify OpenSearch was called with correct parameters
        call_args = mock_opensearch_class.call_args
        self.assertIn("hosts", call_args[1])
        self.assertEqual(
            call_args[1]["hosts"][0]["host"], "opensearch.example.com"
        )
        self.assertEqual(call_args[1]["hosts"][0]["port"], 9200)
        self.assertTrue(call_args[1]["use_ssl"])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_opensearch_http_url(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test that OpenSearch handles http URLs correctly"""
        # Mock auto-detection
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": "opensearch"}
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        # Test with http URL
        client = KrknElastic(
            SafeLogger(),
            "http://opensearch.example.com",
            9200,
        )

        # Verify client was created successfully
        self.assertIsNotNone(client.es)
        self.assertEqual(client.backend_type, "opensearch")

        # Verify use_ssl is False for http
        call_args = mock_opensearch_class.call_args
        self.assertFalse(call_args[1]["use_ssl"])

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_auto_detect_opensearch(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test auto-detection of OpenSearch backend"""
        # Mock the info endpoint response for OpenSearch
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "name": "opensearch-node",
            "cluster_name": "opensearch-cluster",
            "version": {
                "distribution": "opensearch",
                "number": "2.5.0",
                "build_type": "tar",
            },
            "tagline": ("The OpenSearch Project: https://opensearch.org/"),
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        # Create client (auto-detection is now default)
        client = KrknElastic(
            SafeLogger(),
            "https://opensearch.example.com",
            9200,
        )

        # Verify it detected OpenSearch
        self.assertEqual(client.backend_type, "opensearch")
        mock_requests_get.assert_called_once()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_auto_detect_elasticsearch(
        self, mock_elasticsearch_class, mock_requests_get
    ):
        """Test auto-detection of Elasticsearch backend"""
        # Mock the info endpoint response for Elasticsearch
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "name": "elasticsearch-node",
            "cluster_name": "elasticsearch-cluster",
            "version": {
                "number": "7.17.13",
                "build_flavor": "default",
                "build_type": "docker",
            },
            "tagline": "You Know, for Search",
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_elasticsearch_class.return_value = mock_client

        # Create client (auto-detection is now default)
        client = KrknElastic(
            SafeLogger(),
            "https://elasticsearch.example.com",
            9200,
        )

        # Verify it detected Elasticsearch
        self.assertEqual(client.backend_type, "elasticsearch")
        mock_requests_get.assert_called_once()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_auto_detect_opensearch_by_tagline(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test auto-detection of OpenSearch by tagline"""
        # Mock response with OpenSearch tagline
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "name": "node",
            "cluster_name": "cluster",
            "version": {"number": "2.0.0"},
            "tagline": "The OpenSearch Project",
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        self.assertEqual(client.backend_type, "opensearch")

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_auto_detect_fallback_to_elasticsearch(
        self, mock_elasticsearch_class, mock_requests_get
    ):
        """Test auto-detection falls back to Elasticsearch on error"""
        # Mock a failed request
        mock_requests_get.side_effect = Exception("Connection failed")

        mock_client = mock.MagicMock()
        mock_elasticsearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        # Should fall back to Elasticsearch
        self.assertEqual(client.backend_type, "elasticsearch")

    @mock.patch("krkn_lib.elastic.krkn_elastic.time.sleep")
    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_auto_detect_non_200_falls_back_to_elasticsearch(
        self, mock_elasticsearch_class, mock_requests_get, mock_sleep
    ):
        """Test auto-detection retries non-200 responses and falls back
        to Elasticsearch instead of leaving the client uninitialized"""
        # Mock the info endpoint responding with a non-200 status
        # (e.g. a backend that is still starting up)
        mock_response = mock.MagicMock()
        mock_response.status_code = 503
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_elasticsearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        # Non-200 responses must be retried...
        self.assertEqual(
            mock_requests_get.call_count, DETECT_BACKEND_MAX_ATTEMPTS
        )
        # ...and must still fall back to a working Elasticsearch client
        self.assertEqual(client.backend_type, "elasticsearch")
        self.assertIsNotNone(client.es)
        mock_elasticsearch_class.assert_called_once()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_auto_detect_malformed_json_falls_back_to_elasticsearch(
        self, mock_elasticsearch_class, mock_requests_get
    ):
        """Test auto-detection falls back to Elasticsearch when the
        info endpoint returns a 200 response with malformed JSON"""
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.side_effect = ValueError("Expecting value")
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_elasticsearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        self.assertEqual(client.backend_type, "elasticsearch")
        self.assertIsNotNone(client.es)
        mock_elasticsearch_class.assert_called_once()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.Elasticsearch")
    def test_auto_detect_bad_version_metadata_falls_back_to_elasticsearch(
        self, mock_elasticsearch_class, mock_requests_get
    ):
        """Test auto-detection falls back to Elasticsearch when the
        version metadata in a 200 response has an unexpected shape"""
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "version": {"distribution": 12345},
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_elasticsearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        self.assertEqual(client.backend_type, "elasticsearch")
        self.assertIsNotNone(client.es)
        mock_elasticsearch_class.assert_called_once()

    @mock.patch("krkn_lib.elastic.krkn_elastic.requests.get")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OpenSearch")
    @mock.patch("krkn_lib.elastic.krkn_elastic.OPENSEARCH_AVAILABLE", True)
    def test_auto_detect_opensearch_by_cluster_name(
        self, mock_opensearch_class, mock_requests_get
    ):
        """Test auto-detection of OpenSearch by cluster name"""
        # Mock response with opensearch in cluster name
        mock_response = mock.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "name": "node",
            "cluster_name": "my-opensearch-cluster",
            "version": {"number": "2.0.0"},
            "tagline": "You Know, for Search",
        }
        mock_requests_get.return_value = mock_response

        mock_client = mock.MagicMock()
        mock_opensearch_class.return_value = mock_client

        client = KrknElastic(
            SafeLogger(),
            "https://search.example.com",
            9200,
        )

        self.assertEqual(client.backend_type, "opensearch")
