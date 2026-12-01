import datetime

from elasticsearch_dsl import (
    Boolean,
    Date,
    Document,
    Float,
    InnerDoc,
    Integer,
    Keyword,
    Nested,
    Object,
    Text,
)

from krkn_lib.models.telemetry import ChaosRunTelemetry


class ElasticAlert(Document):
    run_uuid = Keyword()
    severity = Text()
    alert = Text()
    created_at = Date()
    phase = Keyword()

    def __init__(
        self,
        run_uuid: str = None,
        severity: str = None,
        alert: str = None,
        created_at: datetime = None,
        phase: str = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.run_uuid = run_uuid
        self.severity = severity
        self.alert = alert
        self.created_at = created_at
        self.phase = phase

    def to_dict(self, **kwargs):
        """Override to_dict to ensure ISO 8601 datetime format"""
        d = super().to_dict(**kwargs)
        # Convert datetime objects or string dates to ISO 8601 format
        if "created_at" in d and d["created_at"] is not None:
            if isinstance(d["created_at"], datetime.datetime):
                d["created_at"] = d["created_at"].isoformat()
            elif isinstance(d["created_at"], str) and " " in d["created_at"]:
                # Fix space-separated datetime strings to ISO format
                d["created_at"] = d["created_at"].replace(" ", "T")
        return d


class ElasticMetric(Document):
    run_uuid = Keyword()
    timestamp = Date()

    def __init__(
        self,
        run_uuid: str,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.run_uuid = run_uuid

    def to_dict(self, **kwargs):
        """Override to_dict to ensure ISO 8601 datetime format"""
        d = super().to_dict(**kwargs)
        # Convert datetime objects or string dates to ISO 8601 format
        if "timestamp" in d and d["timestamp"] is not None:
            if isinstance(d["timestamp"], datetime.datetime):
                d["timestamp"] = d["timestamp"].isoformat()
            elif isinstance(d["timestamp"], str) and " " in d["timestamp"]:
                # Fix space-separated datetime strings to ISO format
                d["timestamp"] = d["timestamp"].replace(" ", "T")
        return d


# Telemetry models
class ElasticAffectedPod(InnerDoc):
    pod_name = Text(fields={"keyword": Keyword()})
    namespace = Text()
    total_recovery_time = Float()
    pod_readiness_time = Float()
    pod_rescheduling_time = Float()


class ElasticPodsStatus(InnerDoc):
    recovered = Nested(ElasticAffectedPod, multi=True)
    unrecovered = Nested(ElasticAffectedPod, multi=True)
    error = Text()


class ElasticAffectedVMI(InnerDoc):
    vmi_name = Text(fields={"keyword": Keyword()})
    namespace = Text()
    total_recovery_time = Float()
    vmi_readiness_time = Float()
    vmi_rescheduling_time = Float()
    guest_reachable_time = Float()


class ElasticVmisStatus(InnerDoc):
    recovered = Nested(ElasticAffectedVMI, multi=True)
    unrecovered = Nested(ElasticAffectedVMI, multi=True)
    error = Text()


class ElasticAffectedNodes(InnerDoc):
    node_name = Text(fields={"keyword": Keyword()})
    node_id = Text()
    not_ready_time = Float()
    ready_time = Float()
    stopped_time = Float()
    running_time = Float()
    terminating_time = Float()


class ElasticScenarioParameters(InnerDoc):
    pass


class ElasticResiliencyReport(InnerDoc):
    scenarios = Nested(InnerDoc)
    resiliency_score = Integer()
    passed_slos = Integer()
    total_slos = Integer()


class ElasticScenarioTelemetry(InnerDoc):
    start_timestamp = Float()
    end_timestamp = Float()
    scenario = Text(fields={"keyword": Keyword()})
    scenario_type = Text(fields={"keyword": Keyword()})
    exit_status = Integer()
    parameters_base64 = Text()
    parameters = Nested(ElasticScenarioParameters)
    affected_pods = Nested(ElasticPodsStatus)
    affected_vmis = Nested(ElasticVmisStatus)
    affected_nodes = Nested(ElasticAffectedNodes, multi=True)
    gpu = Object(enabled=False)


class ElasticNodeInfo(InnerDoc):
    count = Integer()
    architecture = Text()
    instance_type = Text()
    nodes_type = Text()
    kernel_version = Text()
    kubelet_version = Text()
    os_version = Text()


class ElasticTaint(InnerDoc):
    key = Text()
    value = Text()
    effect = Text()


class ElasticHealthChecks(InnerDoc):
    url = Text()
    status = Boolean()
    status_code = Text()
    start_timestamp = Date()
    end_timestamp = Date()
    duration = Float()
    phase = Text(fields={"keyword": Keyword()})


class ElasticVirtChecks(InnerDoc):
    vm_name = Text()
    ip_address = Text()
    new_ip_address = Text()
    namespace = Text()
    node_name = Text()
    ssh_status = Boolean()
    vmi_ready = Boolean()
    status = Boolean()
    check_type = Text(fields={"keyword": Keyword()})
    start_timestamp = Date()
    end_timestamp = Date()
    duration = Float()
    phase = Text(fields={"keyword": Keyword()})


class ElasticErrorLog(InnerDoc):
    timestamp = Text()
    message = Text()


class ElasticObjectStateCheck(InnerDoc):
    check_name = Text(fields={"keyword": Keyword()})
    kind = Text(fields={"keyword": Keyword()})
    namespace = Text()
    object_name = Text()
    condition_type = Text()
    condition_status = Text()
    passed = Boolean()
    objects_checked = Integer()
    objects_failed = Integer()
    start_timestamp = Date()
    end_timestamp = Date()
    duration = Float()
    message = Text()
    phase = Text(fields={"keyword": Keyword()})


class ElasticChaosRunTelemetry(Document):
    scenarios = Nested(ElasticScenarioTelemetry, multi=True)
    node_summary_infos = Nested(ElasticNodeInfo, multi=True)
    node_taints = Nested(ElasticTaint, multi=True)
    kubernetes_objects_count = Nested(InnerDoc)
    network_plugins = Text(multi=True)
    timestamp = Text()
    total_node_count = Integer()
    cloud_infrastructure = Text()
    cloud_type = Text()
    cluster_version = Text()
    major_version = Text()
    build_url = Text()
    tag = Text()
    fips_enabled = Boolean()
    etcd_encryption_enabled = Boolean()
    ipsec_enabled = Boolean()
    job_status = Boolean()
    run_uuid = Text(fields={"keyword": Keyword()})
    health_checks = Nested(ElasticHealthChecks, multi=True)
    virt_checks = Nested(ElasticVirtChecks, multi=True)
    object_state_checks = Nested(ElasticObjectStateCheck, multi=True)
    error_logs = Nested(ElasticErrorLog, multi=True)
    overall_resiliency_report = Nested(ElasticResiliencyReport)

    class Index:
        name = "chaos_run_telemetry"

    @classmethod
    def index_mapping(cls) -> dict:
        """Return the mapping for provisioning a telemetry index."""
        return cls._index.to_dict()["mappings"]

    def __init__(
        self, chaos_run_telemetry: ChaosRunTelemetry = None, **kwargs
    ):
        super().__init__(**kwargs)
        # cheap trick to avoid reinventing the wheel :-)
        if chaos_run_telemetry is None and kwargs:
            chaos_run_telemetry = ChaosRunTelemetry(json_dict=kwargs)
        self.scenarios = [
            ElasticScenarioTelemetry(
                start_timestamp=sc.start_timestamp,
                end_timestamp=sc.end_timestamp,
                scenario=sc.scenario,
                scenario_type=sc.scenario_type,
                gpu=sc.gpu.to_dict() if sc.gpu is not None else None,
                exit_status=sc.exit_status,
                parameters_base64=sc.parameters_base64,
                parameters=sc.parameters,
                affected_pods=ElasticPodsStatus(
                    recovered=[
                        ElasticAffectedPod(
                            pod_name=pod.pod_name,
                            namespace=pod.namespace,
                            total_recovery_time=(pod.total_recovery_time),
                            pod_readiness_time=pod.pod_readiness_time,
                            pod_rescheduling_time=(pod.pod_rescheduling_time),
                        )
                        for pod in sc.affected_pods.recovered
                    ],
                    unrecovered=[
                        ElasticAffectedPod(
                            pod_name=pod.pod_name, namespace=pod.namespace
                        )
                        for pod in sc.affected_pods.unrecovered
                    ],
                    error=sc.affected_pods.error,
                ),
                affected_vmis=ElasticVmisStatus(
                    recovered=[
                        ElasticAffectedVMI(
                            vmi_name=vmi.vmi_name,
                            namespace=vmi.namespace,
                            total_recovery_time=vmi.total_recovery_time,
                            vmi_readiness_time=vmi.vmi_readiness_time,
                            vmi_rescheduling_time=vmi.vmi_rescheduling_time,
                            # Requires AffectedVMI.guest_reachable_time (krkn-lib 7.0.4+)
                            guest_reachable_time=vmi.guest_reachable_time,
                        )
                        for vmi in sc.affected_vmis.recovered
                    ],
                    unrecovered=[
                        ElasticAffectedVMI(
                            vmi_name=vmi.vmi_name, namespace=vmi.namespace
                        )
                        for vmi in sc.affected_vmis.unrecovered
                    ],
                    error=sc.affected_vmis.error,
                ),
                affected_nodes=[
                    ElasticAffectedNodes(
                        node_name=node.node_name,
                        node_id=node.node_id,
                        not_ready_time=node.not_ready_time,
                        ready_time=node.ready_time,
                        stopped_time=node.stopped_time,
                        running_time=node.running_time,
                        terminating_time=node.terminating_time,
                    )
                    for node in sc.affected_nodes
                ],
            )
            for sc in chaos_run_telemetry.scenarios
        ]

        self.node_summary_infos = [
            ElasticNodeInfo(
                count=info.count,
                nodes_type=info.nodes_type,
                architecture=info.architecture,
                instance_type=info.instance_type,
                kernel_version=info.kernel_version,
                kubelet_version=info.kubelet_version,
                os_version=info.os_version,
            )
            for info in chaos_run_telemetry.node_summary_infos
        ]
        self.node_taints = [
            ElasticTaint(key=taint.key, value=taint.value, effect=taint.effect)
            for taint in chaos_run_telemetry.node_taints
        ]
        self.kubernetes_objects_count = (
            chaos_run_telemetry.kubernetes_objects_count
        )
        self.network_plugins = chaos_run_telemetry.network_plugins

        if chaos_run_telemetry.health_checks:
            self.health_checks = [
                ElasticHealthChecks(
                    url=info.url,
                    status=info.status,
                    status_code=info.status_code,
                    start_timestamp=datetime.datetime.fromisoformat(
                        str(info.start_timestamp)
                    ) if info.start_timestamp else None,
                    end_timestamp=datetime.datetime.fromisoformat(
                        str(info.end_timestamp)
                    ) if info.end_timestamp else None,
                    duration=info.duration,
                    phase=info.phase,
                )
                for info in chaos_run_telemetry.health_checks
            ]
        else:
            self.health_checks = None

        if chaos_run_telemetry.virt_checks:
            self.virt_checks = [
                ElasticVirtChecks(
                    vm_name=info.vm_name,
                    ip_address=info.ip_address,
                    new_ip_address=info.new_ip_address,
                    namespace=info.namespace,
                    node_name=info.node_name,
                    ssh_status=info.ssh_status,
                    vmi_ready=info.vmi_ready,
                    status=info.status,
                    check_type=info.check_type,
                    start_timestamp=datetime.datetime.fromisoformat(
                        str(info.start_timestamp)
                    ) if info.start_timestamp else None,
                    end_timestamp=datetime.datetime.fromisoformat(
                        str(info.end_timestamp)
                    ) if info.end_timestamp else None,
                    duration=info.duration,
                    phase=info.phase,
                )
                for info in chaos_run_telemetry.virt_checks
            ]
        else:
            self.virt_checks = None

        if chaos_run_telemetry.object_state_checks:
            self.object_state_checks = [
                ElasticObjectStateCheck(
                    check_name=check.check_name,
                    kind=check.kind,
                    namespace=check.namespace,
                    object_name=check.object_name,
                    condition_type=check.condition_type,
                    condition_status=check.condition_status,
                    passed=check.passed,
                    objects_checked=check.objects_checked,
                    objects_failed=check.objects_failed,
                    start_timestamp=datetime.datetime.fromisoformat(
                        str(check.start_timestamp)
                    ) if check.start_timestamp else None,
                    end_timestamp=datetime.datetime.fromisoformat(
                        str(check.end_timestamp)
                    ) if check.end_timestamp else None,
                    duration=check.duration,
                    message=check.message,
                    phase=check.phase,
                )
                for check in chaos_run_telemetry.object_state_checks
            ]
        else:
            self.object_state_checks = None

        self.timestamp = chaos_run_telemetry.timestamp
        self.total_node_count = chaos_run_telemetry.total_node_count
        self.cloud_infrastructure = chaos_run_telemetry.cloud_infrastructure
        self.cloud_type = chaos_run_telemetry.cloud_type
        self.cluster_version = chaos_run_telemetry.cluster_version
        self.run_uuid = chaos_run_telemetry.run_uuid
        self.job_status = chaos_run_telemetry.job_status
        self.major_version = chaos_run_telemetry.major_version
        self.build_url = chaos_run_telemetry.build_url
        self.tag = chaos_run_telemetry.tag
        self.fips_enabled = chaos_run_telemetry.fips_enabled
        self.etcd_encryption_enabled = (
            chaos_run_telemetry.etcd_encryption_enabled
        )
        self.ipsec_enabled = chaos_run_telemetry.ipsec_enabled

        if chaos_run_telemetry.error_logs:
            self.error_logs = [
                ElasticErrorLog(
                    timestamp=error.get("timestamp"),
                    message=error.get("message"),
                )
                for error in chaos_run_telemetry.error_logs
            ]
        else:
            self.error_logs = None

        if chaos_run_telemetry.overall_resiliency_report:
            overall_report = chaos_run_telemetry.overall_resiliency_report
            self.overall_resiliency_report = ElasticResiliencyReport(
                scenarios=(overall_report.scenarios),
                resiliency_score=(overall_report.resiliency_score),
                passed_slos=(overall_report.passed_slos),
                total_slos=(overall_report.total_slos),
            )
        else:
            self.overall_resiliency_report = None

    def to_dict(self, **kwargs):
        """Override to_dict to ensure ISO 8601 datetime format"""
        d = super().to_dict(**kwargs)
        # Recursively convert datetime objects to ISO 8601 format
        d = self._convert_datetimes_to_iso(d)
        return d

    @staticmethod
    def _convert_datetimes_to_iso(obj):
        """Recursively convert datetime objects to ISO 8601 strings"""
        if isinstance(obj, datetime.datetime):
            return obj.isoformat()
        elif isinstance(obj, str) and " " in obj and len(obj) >= 19:
            # Fix space-separated datetime strings to ISO format
            # Check if it looks like a datetime (has space, length >= 19)
            try:
                # Try to parse and reformat
                datetime.datetime.strptime(obj[:19], "%Y-%m-%d %H:%M:%S")
                return obj.replace(" ", "T")
            except ValueError:
                # Not a datetime string, return as-is
                return obj
        elif isinstance(obj, dict):
            return {
                k: ElasticChaosRunTelemetry._convert_datetimes_to_iso(v)
                for k, v in obj.items()
            }
        elif isinstance(obj, (list, tuple)):
            return [
                ElasticChaosRunTelemetry._convert_datetimes_to_iso(item)
                for item in obj
            ]
        else:
            return obj
