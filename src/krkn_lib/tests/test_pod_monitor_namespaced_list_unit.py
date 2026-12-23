#!/usr/bin/env python3

"""
Unit tests for namespaced vs cluster-wide pod list selection in pod_monitor.

CHAOS-1003: when a scenario targets a concrete namespace (krkn builds
`^{re.escape(ns)}$`, or pod scenarios use `^ns$`), monitoring must call
list_namespaced_pod instead of list_pod_for_all_namespaces.

Run:
  python -m unittest src/krkn_lib/tests/test_pod_monitor_namespaced_list_unit.py -v
"""

import re
import unittest
from functools import partial
from unittest.mock import MagicMock, patch

from kubernetes.client.exceptions import ApiException

from krkn_lib.k8s.pod_monitor.pod_monitor import (
    _exact_namespace_from_pattern,
    _monitor_pods,
    _pod_list_partial,
    select_and_monitor_by_namespace_pattern_and_label,
)
from krkn_lib.models.pod_monitor.models import PodsSnapshot


class ExactNamespaceFromPatternTests(unittest.TestCase):
    def test_re_escaped_exact_namespace(self):
        ns = "openshift-etcd"
        self.assertEqual(
            _exact_namespace_from_pattern(f"^{re.escape(ns)}$"),
            ns,
        )

    def test_hand_written_exact_namespace(self):
        # Pod scenario files often omit re.escape hyphen escaping.
        self.assertEqual(
            _exact_namespace_from_pattern("^openshift-etcd$"),
            "openshift-etcd",
        )

    def test_wildcards_are_not_exact(self):
        self.assertIsNone(_exact_namespace_from_pattern(".*"))
        self.assertIsNone(_exact_namespace_from_pattern("*"))
        self.assertIsNone(_exact_namespace_from_pattern("^openshift-.*$"))
        self.assertIsNone(_exact_namespace_from_pattern("^test-ns-2-.*$"))
        self.assertIsNone(_exact_namespace_from_pattern("^a.b$"))
        self.assertIsNone(_exact_namespace_from_pattern(r"^ns\d$"))

    def test_unanchored_pattern_is_not_exact(self):
        self.assertIsNone(_exact_namespace_from_pattern("openshift-etcd"))


class PodListPartialTests(unittest.TestCase):
    def test_exact_namespace_uses_namespaced_api(self):
        client = MagicMock()
        partial_fn = _pod_list_partial(
            client,
            f"^{re.escape('openshift-etcd')}$",
            label_selector="k8s-app=etcd",
            field_selector="status.phase=Running",
        )
        partial_fn()
        client.list_namespaced_pod.assert_called_once_with(
            "openshift-etcd",
            label_selector="k8s-app=etcd",
            field_selector="status.phase=Running",
        )
        client.list_pod_for_all_namespaces.assert_not_called()

    def test_hand_written_exact_namespace_uses_namespaced_api(self):
        client = MagicMock()
        partial_fn = _pod_list_partial(
            client,
            "^openshift-etcd$",
            label_selector="k8s-app=etcd",
        )
        partial_fn()
        client.list_namespaced_pod.assert_called_once_with(
            "openshift-etcd",
            label_selector="k8s-app=etcd",
        )
        client.list_pod_for_all_namespaces.assert_not_called()

    def test_regex_namespace_uses_cluster_wide_api(self):
        client = MagicMock()
        partial_fn = _pod_list_partial(
            client,
            "^openshift-.*$",
            label_selector="k8s-app=etcd",
        )
        partial_fn()
        client.list_pod_for_all_namespaces.assert_called_once_with(
            label_selector="k8s-app=etcd",
        )
        client.list_namespaced_pod.assert_not_called()


class MonitorPods410Tests(unittest.TestCase):
    @patch("krkn_lib.k8s.pod_monitor.pod_monitor.watch.Watch")
    def test_410_refresh_preserves_namespaced_args(self, mock_watch_cls):
        client = MagicMock()
        refreshed = MagicMock()
        refreshed.metadata.resource_version = "99"
        client.list_namespaced_pod.return_value = refreshed

        monitor_partial = partial(
            client.list_namespaced_pod,
            "openshift-etcd",
            label_selector="k8s-app=etcd",
            resource_version="1",
        )
        snapshot = PodsSnapshot()
        snapshot.resource_version = "1"

        watch_inst = MagicMock()
        mock_watch_cls.return_value = watch_inst
        stream_calls = {"n": 0}

        def stream_side_effect(*_args, **_kwargs):
            stream_calls["n"] += 1
            if stream_calls["n"] == 1:
                raise ApiException(status=410, reason="Gone")
            return iter([])

        watch_inst.stream.side_effect = stream_side_effect

        _monitor_pods(
            monitor_partial,
            snapshot,
            max_timeout=5,
            namespace_pattern="^openshift-etcd$",
            max_retries=3,
        )

        self.assertGreaterEqual(client.list_namespaced_pod.call_count, 1)
        refresh_call = client.list_namespaced_pod.call_args_list[0]
        self.assertEqual(refresh_call.args[0], "openshift-etcd")
        self.assertEqual(
            refresh_call.kwargs.get("label_selector"),
            "k8s-app=etcd",
        )
        self.assertNotIn("resource_version", refresh_call.kwargs)
        self.assertEqual(snapshot.resource_version, "99")
        # Reconnected watch must still bind the namespace positionally.
        self.assertEqual(stream_calls["n"], 2)
        reconnect_partial = watch_inst.stream.call_args_list[1].args[0]
        self.assertEqual(reconnect_partial.args, ("openshift-etcd",))
        self.assertEqual(
            reconnect_partial.keywords.get("resource_version"),
            "99",
        )


class SelectAndMonitorNamespacedTests(unittest.TestCase):
    @patch(
        "krkn_lib.k8s.pod_monitor.pod_monitor.ThreadPoolExecutor"
    )
    @patch("krkn_lib.k8s.pod_monitor.pod_monitor._monitor_pods")
    @patch("krkn_lib.k8s.pod_monitor.pod_monitor._select_pods")
    def test_select_and_monitor_exact_ns_uses_namespaced_list(
        self, mock_select, mock_monitor, mock_pool
    ):
        snapshot = PodsSnapshot()
        snapshot.resource_version = "42"
        mock_select.return_value = snapshot
        pool = MagicMock()
        mock_pool.return_value = pool
        pool.submit.return_value = MagicMock(name="future")

        client = MagicMock()
        # Make list calls return empty list objects if invoked via partial
        empty = MagicMock()
        empty.items = []
        empty.metadata.resource_version = "42"
        client.list_namespaced_pod.return_value = empty

        select_and_monitor_by_namespace_pattern_and_label(
            namespace_pattern=f"^{re.escape('openshift-etcd')}$",
            label_selector="k8s-app=etcd",
            v1_client=client,
            max_timeout=30,
        )

        select_partial = mock_select.call_args.args[0]
        select_partial()
        client.list_namespaced_pod.assert_called()
        client.list_pod_for_all_namespaces.assert_not_called()

        monitor_partial = pool.submit.call_args.args[1]
        client.list_namespaced_pod.reset_mock()
        monitor_partial()
        client.list_namespaced_pod.assert_called()
        client.list_pod_for_all_namespaces.assert_not_called()


if __name__ == "__main__":
    unittest.main()
