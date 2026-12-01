"""otelcol 선택 기능의 렌더링: 꺼진 호스트에는 수신기가 없고, 켠 호스트에는 해당 수신기·파이프라인이 있다.

원본: infra-automation tests/test_host_agents.py(optional receivers, app telemetry switch).
"""

import pytest
from otelcol_render import _render_config

SECURE = [{"path": "/var/log/secure", "stream": "security_logs", "service": "auth"}]


@pytest.mark.spec("MON-004-CONF")
def test_config_optional_receivers_are_off_by_default(tmp_path):
    cfg, _ = _render_config(tmp_path)
    assert {"journald", "docker_stats", "otlp"}.isdisjoint(cfg["receivers"])
    on, _ = _render_config(
        tmp_path,
        host_agents_journald=True,
        host_agents_inputs={"otel_docker_metrics": True, "otel_app_telemetry": True, "otel_logs": SECURE},
    )
    assert {"journald", "docker_stats", "otlp"} <= set(on["receivers"])
    pipes = on["service"]["pipelines"]
    assert pipes["metrics/docker"]["receivers"] == ["docker_stats"]
    assert "resource/docker" in pipes["metrics/docker"]["processors"]
    # OTLP로 들어온 앱 지표는 SDK가 정한 service.name을 유지한다: 그 파이프라인에는 service.name 프로세서가 없다
    assert pipes["metrics/otlp"]["receivers"] == ["otlp"]
    assert not {"resource/hostmetrics", "resource/docker"} & set(pipes["metrics/otlp"]["processors"])
    assert {"metrics/docker", "metrics/otlp", "traces/otlp"}.isdisjoint(cfg["service"]["pipelines"])


@pytest.mark.spec("MON-004-CONF")
def test_app_telemetry_switch_opens_only_the_otlp_http_receiver_on_all_addresses(tmp_path):
    on, _ = _render_config(
        tmp_path, host_agents_inputs={"otel_docker_metrics": False, "otel_app_telemetry": True, "otel_logs": []}
    )
    protocols = on["receivers"]["otlp"]["protocols"]
    assert list(protocols) == ["http"]  # gRPC 없음
    assert protocols["http"]["endpoint"].startswith("0.0.0.0:")
    pipes = on["service"]["pipelines"]
    assert pipes["traces/otlp"]["receivers"] == ["otlp"]
    assert pipes["traces/otlp"]["processors"] == ["memory_limiter", "resource/host", "tail_sampling", "batch"]
    assert pipes["traces/otlp"]["exporters"] == ["otlphttp/app_traces"]
    assert pipes["metrics/otlp"]["processors"] == ["memory_limiter", "resource/host", "filter/app_metrics", "batch"]
    assert pipes["metrics/otlp"]["exporters"] == ["otlphttp/metrics"]
    exp = on["exporters"]["otlphttp/app_traces"]
    assert exp["headers"]["stream-name"] == "app_traces"
    assert exp["sending_queue"]["enabled"] is True and "storage" not in exp["sending_queue"]  # 메모리 큐
    assert "otlp" not in pipes["logs/in"]["receivers"]  # OTLP 로그는 내보내지 않는다


@pytest.mark.spec("MON-004-CONF")
def test_switch_off_renders_no_otlp_receiver_traces_pipeline_or_trace_exporter(tmp_path):
    off, text = _render_config(tmp_path, otel_otlp_enabled=True)  # 폐기된 롤 변수는 효과가 없다
    assert "otlp" not in off["receivers"] and "otlp" not in off["service"]["pipelines"]["logs/in"]["receivers"]
    assert not [p for p in off["service"]["pipelines"] if p.startswith("traces")]
    assert "otlphttp/app_traces" not in off["exporters"] and "app_traces" not in text
