from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime, timezone

import yaml

from krkn_lib.models.k8s import (
    AffectedNode,
    PodsStatus,
    VmisStatus,
    ResiliencyReport,
)
from krkn_lib.gpu.telemetry import GpuScenarioTelemetry


relevant_event_reasons: frozenset[str] = frozenset(
    [
        "Failed",
        "Killing",
        "Preempting",
        "ExceededGracePeriod",
        "FailedKillPod",
        "FailedCreatePodContainer",
        "NetworkNotReady",
        "InspectFailed",
        "ErrImageNeverPull",
        "BackOff",
        "NodeNotReady",
        "NodeNotSchedulable",
        "KubeletSetupFailed",
        "FailedAttachVolume",
        "FailedMount",
        "VolumeResizeFailed",
        "FileSystemResizeFailed",
        "ImageGCFailed",
        "FailedCreatePodSandBox",
        "FailedMountOnFilesystemMismatch",
        "FailedPrepareDynamicResources",
        "InvalidDiskCapacity",
        "FreeDiskSpaceFailed",
        "Unhealthy",
        "FailedSync",
        "FailedValidation",
        "FailedPostStartHook",
        "FailedPreStopHook",
    ]
)


@dataclass(order=False)
class ScenarioTelemetry:
    """
    Scenario Telemetry collection
    """

    start_timestamp: float
    """
    Timestamp when the Krkn run started
    """
    end_timestamp: float
    """
    Timestamp when the Krkn run ended
    """
    scenario: str
    """
    Scenario filename
    """
    scenario_type: str
    """
    Scenario type
    """
    exit_status: int
    """
    Exit Status of the Scenario Run
    """
    parameters_base64: str
    """
    Scenario configuration file base64 encoded
    """
    parameters: any
    """
    scenario parameters
    """
    affected_pods: PodsStatus
    """
    Pods affected by the chaos scenario
    """
    affected_vmis: VmisStatus
    """
    VMIs affected by the chaos scenario
    """
    affected_nodes: list[AffectedNode]
    """
    Nodes affected by the chaos scenario
    """
    cluster_events: list[ClusterEvent]
    """
    Cluster events collected during the chaos run
    """
    gpu: GpuScenarioTelemetry | None = None


    def set_cluster_events(self, events: list[ClusterEvent]):
        """
        Sets the cluster events filtering them by the accepted
        reasons

        :param events: a list of ClusterEvents
        """
        self.cluster_events = [
            evt for evt in events if evt.reason in relevant_event_reasons
        ]

    def __init__(self, json_object: any = None):
        if json_object is not None:
            self.start_timestamp = int(json_object.get("start_timestamp"))
            self.end_timestamp = int(json_object.get("end_timestamp"))
            self.scenario = json_object.get("scenario")
            self.scenario_type = json_object.get("scenario_type")
            self.exit_status = json_object.get("exit_status")
            self.parameters_base64 = json_object.get("parameters_base64")
            self.parameters = json_object.get("parameters")
            self.affected_pods = PodsStatus(
                json_object=json_object.get("affected_pods")
            )
            self.affected_vmis = VmisStatus(
                json_object=json_object.get("affected_vmis")
            )

            if json_object.get("affected_nodes") and isinstance(
                json_object.get("affected_nodes"), list
            ):
                self.affected_nodes = [
                    AffectedNode(json_object=node)
                    for node in json_object.get("affected_nodes")
                ]
            else:
                self.affected_nodes = []
            if json_object.get("cluster_events") and isinstance(
                json_object.get("cluster_events"), list
            ):
                self.cluster_events = [
                    ClusterEvent(json_dict=evt)
                    for evt in json_object.get("cluster_events")
                    if evt["reason"] in relevant_event_reasons
                ]
            else:
                self.cluster_events = []
            gpu = json_object.get("gpu")
            self.gpu = (
                gpu
                if isinstance(gpu, GpuScenarioTelemetry)
                else GpuScenarioTelemetry.from_dict(gpu)
                if isinstance(gpu, dict)
                else None
            )


            if (
                self.parameters_base64 is not None
                and self.parameters_base64 != ""
            ):
                try:
                    yaml_params = base64.b64decode(self.parameters_base64)
                    yaml_object = yaml.safe_load(yaml_params)
                    json_string = json.dumps(yaml_object, indent=2)
                    self.parameters = json.loads(json_string)
                    if not isinstance(
                        self.parameters, dict
                    ) and not isinstance(self.parameters, list):
                        raise Exception()
                    self.parameters_base64 = ""
                except Exception as e:
                    raise Exception(
                        "invalid parameters format: {0}".format(str(e))
                    )
        else:
            # if constructor is called without params
            # property are initialized so are available
            self.start_timestamp = 0
            self.end_timestamp = 0
            self.scenario = ""
            self.scenario_type = ""
            self.exit_status = 0
            self.parameters_base64 = ""
            self.parameters = {}
            self.affected_pods = PodsStatus()
            self.affected_vmis = VmisStatus()
            self.affected_nodes = []
            self.cluster_events = []
            self.gpu = None

    def to_json(self) -> str:
        return json.dumps(self, default=_telemetry_json_default, indent=4)


def _telemetry_json_default(value, include_gpu: bool = True):
    if isinstance(value, ScenarioTelemetry) and (
        value.gpu is None or not include_gpu
    ):
        # Older telemetry services reject the gpu field.
        data = value.__dict__.copy()
        data.pop("gpu", None)
        return data
    return value.__dict__


@dataclass(order=False)
class Taint:
    """
    Cluster Node Taint details
    """

    node_name: str = ""
    """
    node name
    """
    effect: str = ""
    """
    effect of the taint in the node
    """
    key: str = ""
    """
    Taint key
    """
    value: str = ""
    """
    Taint Value
    """

    def __init__(self, json_dict: dict = None):
        if json_dict is not None:
            self.node_name = (
                json_dict["node_name"] if "node_name" in json_dict else None
            )
            self.effect = (
                json_dict["effect"] if "effect" in json_dict else None
            )
            self.key = json_dict["key"] if "key" in json_dict else None
            self.value = json_dict["value"] if "value" in json_dict else None


@dataclass(order=False)
class NodeInfo:
    """
    Cluster node telemetry infos
    """

    count: int = 1
    """
    number of nodes of this kind
    """

    architecture: str = ""
    """
    CPU Architecture
    """
    instance_type: str = ""
    """
    Cloud instance type (if available)
    """
    nodes_type: str = ""
    """
    Node Type (worker/infra/master etc.)
    """
    kernel_version: str = ""
    "Node kernel version"
    kubelet_version: str = ""
    "Kubelet Version"
    os_version: str = ""
    "Operating system version"

    def __init__(self, json_dict: dict = None):
        self.count = 1
        if json_dict is not None:
            self.count = json_dict["count"] if "count" in json_dict else 1
            self.architecture = (
                json_dict["architecture"]
                if "architecture" in json_dict
                else None
            )
            self.instance_type = (
                json_dict["instance_type"]
                if "instance_type" in json_dict
                else None
            )
            self.nodes_type = (
                json_dict["nodes_type"] if "nodes_type" in json_dict else None
            )
            self.kernel_version = (
                json_dict["kernel_version"]
                if "kernel_version" in json_dict
                else None
            )
            self.kubelet_version = (
                json_dict["kubelet_version"]
                if "kubelet_version" in json_dict
                else None
            )
            self.os_version = (
                json_dict["os_version"] if "os_version" in json_dict else None
            )

    def __eq__(self, other):
        if isinstance(other, NodeInfo):
            return (
                other.architecture == self.architecture
                and other.instance_type == self.instance_type
                and other.nodes_type == self.nodes_type
                and other.kernel_version == self.kernel_version
                and other.kubelet_version == self.kubelet_version
                and other.os_version == self.os_version
            )
        else:
            return False

    def __repr__(self):
        return (
            f"{self.architecture} {self.instance_type} "
            f"{self.nodes_type} {self.kernel_version} "
            f"{self.kubelet_version} {self.os_version}"
        )

    def __hash__(self):
        return hash(self.__repr__())


@dataclass(order=False)
class ClusterEvent:
    """
    Summary of cluster event more relevant fields
    """

    name: str
    """ Event name assigned by the cluster"""
    creation: str
    """ Event creation date time"""
    reason: str
    """ Reason of the event trigger """
    message: str
    """ Message associated to the event """
    namespace: str
    """ Event namespace """
    source_component: str
    """ Cluster component that triggered the event """
    involved_object_kind: str
    """ Kind of the object that triggered the event """
    involved_object_name: str
    """ Name of the object that triggered the event"""
    involved_object_namespace: str
    """ Namespace of the object that triggered the event """
    type: str
    """ Event severity"""

    def __init__(
        self,
        k8s_json_dict: any = None,
        json_dict: any = None,
        k8s_obj: any = None,
    ):
        self.name = ""
        self.creation = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        self.reason = ""
        self.message = ""
        self.namespace = ""
        self.source_component = ""
        self.involved_object_kind = ""
        self.involved_object_name = ""
        self.involved_object_namespace = ""
        self.type = ""

        if k8s_obj:
            # This parses CoreV1Event
            # https://github.com/kubernetes-client/python/blob/master/
            # kubernetes/docs/CoreV1Event.md
            self.name = k8s_obj.metadata.name
            self.creation = str(k8s_obj.metadata.creation_timestamp)
            self.reason = k8s_obj.reason
            self.message = k8s_obj.message
            self.namespace = k8s_obj.metadata.namespace
            self.source_component = k8s_obj.source.component
            self.involved_object_kind = k8s_obj.involved_object.kind
            self.involved_object_name = k8s_obj.involved_object.name
            self.involved_object_namespace = k8s_obj.involved_object.namespace
            self.type = k8s_obj.type

        if k8s_json_dict:
            self.name = k8s_json_dict["metadata"]["name"]
            self.creation = str(k8s_json_dict["metadata"]["creationTimestamp"])
            self.reason = k8s_json_dict["reason"]
            self.message = k8s_json_dict["message"]
            self.namespace = k8s_json_dict["metadata"]["namespace"]
            self.source_component = k8s_json_dict["source"]["component"]
            self.involved_object_kind = k8s_json_dict["involvedObject"]["kind"]
            self.involved_object_name = k8s_json_dict["involvedObject"]["name"]
            self.involved_object_namespace = k8s_json_dict["involvedObject"][
                "namespace"
            ]
            self.type = k8s_json_dict["type"]

        if json_dict:
            self.name = json_dict["name"]
            self.namespace = json_dict["namespace"]
            self.creation = str(json_dict["creation"])
            self.reason = json_dict["reason"]
            self.message = json_dict["message"]
            self.source_component = json_dict["source_component"]
            self.involved_object_name = json_dict["involved_object_name"]
            self.involved_object_namespace = json_dict[
                "involved_object_namespace"
            ]
            self.involved_object_kind = json_dict["involved_object_kind"]
            self.type = json_dict["type"]

    def to_json(self) -> str:
        return json.dumps(self, default=lambda o: o.__dict__, indent=4)


@dataclass(order=False)
class HealthCheck:
    """
    Health checks Response for application endpoints
    """

    url: str
    """
    URL of application endpoint
    """
    status: bool
    """
    Status of application
    """
    status_code: str
    """
    Status code of application
    """
    start_timestamp: str
    """
    start time stamp of health check
    """
    end_timestamp: str
    """
    end time stamp of health check
    """
    duration: float
    """
    Denotes the time between start time and end time
    """
    phase: str
    """
    Chaos phase when this check was performed: 'pre', 'during', or 'post'
    """

    def __init__(self, json_dict: dict = None):
        if json_dict is not None:
            self.url = json_dict["url"]
            self.status = json_dict["status"]
            self.status_code = json_dict["status_code"]
            self.start_timestamp = json_dict["start_timestamp"]
            self.end_timestamp = json_dict["end_timestamp"]
            self.duration = json_dict["duration"]
            self.phase = json_dict.get("phase", "during")


@dataclass(order=False)
class VirtCheck:
    """
    Virt checks Response for VMI endpoints
    """

    vm_name: str
    """
    Vm name
    """
    ip_address: str
    """
    Vm ip address
    """
    new_ip_address: str
    """
    New Ip address when vm restarts
    """
    namespace: str
    """
    Namespace
    """
    node_name: str
    """
    Node Name
    """
    ssh_status: bool
    """
    SSH access check result
    """
    vmi_ready: bool
    """
    VMI readiness check result (Running phase with Ready=True condition)
    """
    status: bool
    """
    Overall health: True only when both ssh_status and vmi_ready are True
    """
    check_type: str
    """
    Which check(s) are failing: 'ssh_access', 'vmi_ready', 'both', or 'healthy'
    """
    start_timestamp: str
    """
    start time stamp of virt check
    """
    end_timestamp: str
    """
    end time stamp of virt check
    """
    duration: float
    """
    Denotes the time between start time and end time
    """
    phase: str
    """
    Chaos phase when this check was performed: 'pre', 'during', or 'post'
    """

    def __init__(self, json_dict: dict = None):
        if json_dict is not None:
            self.node_name = json_dict["node_name"]
            self.ip_address = json_dict["ip_address"]
            self.namespace = json_dict["namespace"]
            self.vm_name = json_dict["vm_name"]
            self.ssh_status = json_dict.get("ssh_status", True)
            self.vmi_ready = json_dict.get("vmi_ready", True)
            self.status = json_dict.get("status", self.ssh_status and self.vmi_ready)
            default_check_type = (
                "both" if not self.ssh_status and not self.vmi_ready
                else "ssh_access" if not self.ssh_status
                else "vmi_ready" if not self.vmi_ready
                else "healthy"
            )
            self.check_type = json_dict.get("check_type", default_check_type)
            self.start_timestamp = json_dict.get("start_timestamp", "")
            self.end_timestamp = json_dict.get("end_timestamp", "")
            self.duration = json_dict.get("duration", "")
            self.new_ip_address = json_dict.get("new_ip_address", "")
            self.phase = json_dict.get("phase", "during")


@dataclass(order=False)
class ObjectStateCheck:
    """
    Object state health checks for Kubernetes resources
    """

    check_name: str
    """
    Descriptive name of the check (e.g., "etcd-pods-ready")
    """
    kind: str
    """
    Kubernetes resource kind (Pod, Deployment, StatefulSet, etc.)
    """
    namespace: str
    """
    Namespace of the checked object(s)
    """
    object_name: str
    """
    Name or regex pattern of object(s) checked
    """
    condition_type: str
    """
    Condition type checked (Ready, Available, Progressing, etc.)
    """
    condition_status: str
    """
    Expected condition status (True, False, Unknown)
    """
    passed: bool
    """
    Whether all checked objects passed the condition check
    """
    objects_checked: int
    """
    Number of objects that matched the criteria and were checked
    """
    objects_failed: int
    """
    Number of objects that failed the condition check
    """
    start_timestamp: str
    """
    Start timestamp of the check period
    """
    end_timestamp: str
    """
    End timestamp of the check period
    """
    duration: float
    """
    Duration of the check period in seconds
    """
    message: str
    """
    Detailed message about the check results
    """

    phase: str
    """
    Chaos phase when this check was performed: 'pre', 'during', or 'post'
    """

    def __init__(self, json_dict: dict = None):
        if json_dict is not None:
            self.check_name = json_dict.get("check_name", "")
            self.kind = json_dict.get("kind", "")
            self.namespace = json_dict.get("namespace", "")
            self.object_name = json_dict.get("object_name", "")
            self.condition_type = json_dict.get("condition_type", "")
            self.condition_status = json_dict.get("condition_status", "")
            self.passed = json_dict.get("passed", False)
            self.objects_checked = json_dict.get("objects_checked", 0)
            self.objects_failed = json_dict.get("objects_failed", 0)
            self.start_timestamp = json_dict.get("start_timestamp", "")
            self.end_timestamp = json_dict.get("end_timestamp", "")
            self.duration = json_dict.get("duration", 0.0)
            self.message = json_dict.get("message", "")
            self.phase = json_dict.get("phase", "during")
        else:
            self.check_name = ""
            self.kind = ""
            self.namespace = ""
            self.object_name = ""
            self.condition_type = ""
            self.condition_status = ""
            self.passed = False
            self.objects_checked = 0
            self.objects_failed = 0
            self.start_timestamp = ""
            self.end_timestamp = ""
            self.duration = 0.0
            self.message = ""
            self.phase = "during"

    def to_json(self) -> str:
        return json.dumps(self, default=lambda o: o.__dict__, indent=4)


@dataclass(order=False)
class Alerts:
    """
    A Prometheus alert evaluation performed during the chaos run
    """

    name: str = ""
    """ Alert name """
    severity: str = ""
    """ Alert severity (critical, warning, info) """
    message: str = ""
    """ Alert message or description """
    starts_at: str = ""
    """ Timestamp when the alert started firing """
    status: bool = False
    """Whether the alert expression passed"""
    phase: str = "during"
    """Chaos lifecycle phase when the alert was detected"""

    def __init__(self, json_dict: dict = None, **kwargs):
        values = {**(json_dict or {}), **kwargs}
        self.name = values.get("name", "")
        self.severity = values.get("severity", "")
        self.message = values.get("message", "")
        self.starts_at = values.get("starts_at", "")
        self.status = values.get("status", False)
        self.phase = values.get("phase", "during")

    def to_json(self) -> str:
        return json.dumps(self, default=lambda o: o.__dict__, indent=4)


@dataclass(order=False)
class ChaosRunTelemetry:
    """
    Root object for the Telemetry Collection
    """

    scenarios: list[ScenarioTelemetry]
    """
    List of the scenarios performed during the chaos run
    """
    node_summary_infos: list[NodeInfo]
    """
    Summary of node Infos collected from the target cluster.
    It will report all the master and infra nodes and only one
    of the workers that usually are configured to have the same
    resources.
    """
    node_taints: list[Taint]
    """
    The list of node taints detected
    """

    kubernetes_objects_count: dict[str, int]
    """
    Dictionary containing the number of objects deployed
    in the cluster during the chaos run
    """
    network_plugins: list[str]
    """
    Network plugins deployed in the target cluster
    """
    total_node_count: int = 0
    """
    Number of all kind of nodes in the target cluster
    """
    cloud_infrastructure: str = "Unknown"
    """
    Cloud infrastructure (if available) of the target cluster
    """
    cluster_version: str = "Unknown"
    """
    K8s or OCP version
    """
    major_version: float = 0.0
    """
    Major cluster version to group similar results
    """
    cloud_type: str = "self-managed"
    """
    Cloud Type (if available) of the target cluster: self-managed, rosa, etc
    """
    run_uuid: str = ""
    """
    Run uuid generated by Krkn for the Run
    """
    timestamp: str = ""
    """
    Current time stamp of run
    """
    health_checks: list[HealthCheck] = None
    """
    Health checks of application endpoint
    """
    virt_checks: list[VirtCheck] = None
    """
    Virt checks of VMIs (includes pre, during, and post phases differentiated by phase field)
    """
    object_state_checks: list[ObjectStateCheck] = None
    """
    Object state health checks for Kubernetes resources
    """
    job_status: bool = True
    """
    Overall job status, will take all scenario's exit status
    """
    build_url: str = "manual"
    """
    Build url if run in CI
    """
    tag: str = ""
    """
    Tag to compare similar job
    """
    fips_enabled: bool = False
    """
    Whether FIPS (Federal Information Processing Standards) is enabled
    in the cluster
    """
    etcd_encryption_enabled: bool = False
    """
    Whether etcd encryption is enabled in the cluster
    """
    ipsec_enabled: bool = False
    """
    Whether IPsec is enabled in the cluster
    """
    error_logs: list[dict] = None
    """
    Error logs collected during chaos run
    """
    overall_resiliency_report: ResiliencyReport = None
    """
    Overall resiliency report for the chaos run
    """
    alerts: list[Alerts] = None
    """
    Prometheus alerts that fired during the chaos run
    """

    def __init__(self, json_dict: any = None):
        self.scenarios = list[ScenarioTelemetry]()
        self.node_summary_infos = list[NodeInfo]()
        self.node_taints = list[Taint]()
        self.kubernetes_objects_count = dict[str, int]()
        self.network_plugins = ["Unknown"]
        self.timestamp = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        self.health_checks = list[HealthCheck]()
        self.virt_checks = list[VirtCheck]()
        self.object_state_checks = list[ObjectStateCheck]()
        self.error_logs = []
        self.overall_resiliency_report = ResiliencyReport()
        self.alerts = []
        if json_dict is not None:
            scenarios = json_dict.get("scenarios")
            if scenarios is None or isinstance(scenarios, list) is False:
                raise Exception("scenarios param must be a list of object")

            self.scenarios = [ScenarioTelemetry(s) for s in scenarios]

            self.node_summary_infos = [
                NodeInfo(j) for j in (json_dict.get("node_summary_infos") or [])
            ]
            self.node_taints = [
                Taint(t) for t in (json_dict.get("node_taints") or [])
            ]
            self.total_node_count = json_dict.get("total_node_count")
            self.cloud_infrastructure = json_dict.get("cloud_infrastructure")
            self.cloud_type = json_dict.get("cloud_type")
            self.cluster_version = json_dict.get("cluster_version")
            self.major_version = json_dict.get("major_version")
            self.kubernetes_objects_count = json_dict.get(
                "kubernetes_objects_count"
            )
            self.network_plugins = json_dict.get("network_plugins")
            self.run_uuid = json_dict.get("run_uuid")
            self.timestamp = json_dict.get("timestamp")
            self.health_checks = (
                [HealthCheck(k) for k in json_dict.get("health_checks")]
                if json_dict.get("health_checks")
                else None
            )
            # Read virt_checks from new unified field
            virt_checks = []
            if json_dict.get("virt_checks"):
                virt_checks = [VirtCheck(k) for k in json_dict.get("virt_checks")]

            # Backward compatibility: merge old post_virt_checks into virt_checks
            if json_dict.get("post_virt_checks"):
                for check_dict in json_dict.get("post_virt_checks"):
                    # Ensure phase is set to "post" for backward compatibility
                    if isinstance(check_dict, dict) and "phase" not in check_dict:
                        check_dict["phase"] = "post"
                    virt_checks.append(VirtCheck(check_dict))

            self.virt_checks = virt_checks if virt_checks else None
            self.object_state_checks = (
                [ObjectStateCheck(k) for k in json_dict.get("object_state_checks")]
                if json_dict.get("object_state_checks")
                else None
            )
            self.job_status = json_dict.get("job_status")
            self.build_url = json_dict.get("build_url")
            self.tag = json_dict.get("tag")
            self.fips_enabled = json_dict.get("fips_enabled", False)
            self.etcd_encryption_enabled = json_dict.get(
                "etcd_encryption_enabled", False
            )
            self.ipsec_enabled = json_dict.get("ipsec_enabled", False)
            self.error_logs = json_dict.get("error_logs")

            if json_dict.get("overall_resiliency_report"):
                report_data = json_dict.get("overall_resiliency_report")
                self.overall_resiliency_report = ResiliencyReport(
                    json_object=report_data,
                    resiliency_score=report_data.get("resiliency_score", 0),
                    passed_slos=report_data.get("passed_slos", 0),
                    total_slos=report_data.get("total_slos", 0),
                )
            raw_alerts = json_dict.get("alerts", json_dict.get("failed_alerts"))
            self.alerts = [Alerts(a) for a in raw_alerts] if raw_alerts else []

    def to_json(self, *, include_gpu: bool = True) -> str:
        return json.dumps(
            self,
            default=lambda value: _telemetry_json_default(value, include_gpu),
            indent=4,
        )


@dataclass(order=False)
class S3BucketObject:
    """
    Class that represents an S3 bucket object provided
    by the telemetry webservice
    """

    type: str
    """
    can be "folder" or "file"
    """

    path: str
    """
    the path or the filename wit
    """

    size: int
    """
    if it's a file represents the file size
    """

    modified: str
    """
    if it's a file represents the date when the file
    has been created/modified
    """
