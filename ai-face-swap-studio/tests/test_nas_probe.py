from scripts.probe_nas_inference_readiness import decision, parse_probe


def test_nas_probe_fails_fast_for_python_38_without_container_runtime() -> None:
    probe = parse_probe(
        "\n".join(
            [
                "kernel\tLinux 4.4.302+ x86_64",
                "python\tPython 3.8.15",
                "docker\tsh: docker: command not found",
                "memory_total_kb\t32841952",
                "memory_available_kb\t27244444",
            ]
        )
    )
    outcome = decision(probe, 0)

    assert probe["memoryTotalBytes"] == 32841952 * 1024
    assert outcome["nasInference"] == "no_go"
    assert outcome["deploymentRole"] == "storage_and_api_only"
    assert outcome["inferenceExecuted"] is False
