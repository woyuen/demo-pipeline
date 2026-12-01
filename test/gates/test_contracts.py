"""Unit tests for the dotenv contract writer (pipeline-contracts spec).

A contract is a dotenv file of single-line KEY=VALUE pairs: data, never
code, never secret. The writer validates before it writes and fails closed,
naming the offending key.
"""

from pathlib import Path

import pytest
from gates import contracts


def test_writer_emits_single_line_key_value_pairs(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    contracts.write_contract(
        target,
        {"IMAGE_REF": "repo/app:v1@sha256:" + "a" * 64, "PUSHED_TAG": "repo/app:abc123"},
    )
    assert target.read_text(encoding="utf-8").splitlines() == [
        f"IMAGE_REF=repo/app:v1@sha256:{'a' * 64}",
        "PUSHED_TAG=repo/app:abc123",
    ]


def test_writer_preserves_insertion_order(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    contracts.write_contract(target, {"B": "2", "A": "1"})
    assert target.read_text(encoding="utf-8") == "B=2\nA=1\n"


def test_writer_rejects_a_line_break_naming_the_key(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    with pytest.raises(contracts.ContractError) as raised:
        contracts.write_contract(target, {"OK": "fine", "BAD": "line1\nline2"})
    assert "BAD" in str(raised.value)


def test_writer_writes_nothing_when_a_value_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    with pytest.raises(contracts.ContractError):
        contracts.write_contract(target, {"BAD": "line1\nline2"})
    assert not target.exists()


def test_writer_rejects_a_carriage_return_naming_the_key(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    with pytest.raises(contracts.ContractError) as raised:
        contracts.write_contract(target, {"BAD": "line1\rline2"})
    assert "BAD" in str(raised.value)


def test_writer_rejects_an_invalid_key_naming_it(tmp_path: Path) -> None:
    target = tmp_path / "contract.env"
    with pytest.raises(contracts.ContractError) as raised:
        contracts.write_contract(target, {"BAD KEY": "v"})
    assert "BAD KEY" in str(raised.value)


DIGEST = "a" * 64


def test_valid_tag_plus_digest_reference_passes() -> None:
    contracts.require_image_ref(f"node:26.13.1-bookworm-slim@sha256:{DIGEST}")


def test_valid_registry_port_reference_passes() -> None:
    contracts.require_image_ref(f"localhost:5000/repo/app:v1@sha256:{DIGEST}")


def test_bare_tag_is_rejected_naming_the_reference() -> None:
    with pytest.raises(contracts.ContractError) as raised:
        contracts.require_image_ref("node:26.13.1-bookworm-slim")
    assert "node:26.13.1-bookworm-slim" in str(raised.value)


def test_floating_tag_is_rejected_naming_the_reference() -> None:
    with pytest.raises(contracts.ContractError) as raised:
        contracts.require_image_ref("alpine:latest")
    assert "alpine:latest" in str(raised.value)


def test_unresolved_placeholder_is_rejected_naming_the_reference() -> None:
    with pytest.raises(contracts.ContractError) as raised:
        contracts.require_image_ref("${NODE_BUILD_IMAGE}")
    assert "${NODE_BUILD_IMAGE}" in str(raised.value)


def test_digest_without_a_tag_is_rejected_naming_the_reference() -> None:
    reference = f"gcr.io/distroless/nodejs26@sha256:{DIGEST}"
    with pytest.raises(contracts.ContractError) as raised:
        contracts.require_image_ref(reference)
    assert reference in str(raised.value)


def test_empty_reference_is_rejected() -> None:
    with pytest.raises(contracts.ContractError):
        contracts.require_image_ref("")


# --- resolve_baseline --------------------------------------------------------


def test_resolver_treats_an_empty_value_as_absent() -> None:
    assert contracts.resolve_baseline("BASELINE_COMMIT", "") is None


def test_resolver_treats_a_whitespace_value_as_absent() -> None:
    assert contracts.resolve_baseline("BASELINE_COMMIT", "   ") is None


def test_resolver_treats_an_all_zero_value_as_absent() -> None:
    assert contracts.resolve_baseline("BASELINE_COMMIT", "0" * 40) is None


def test_resolver_returns_a_valid_abbreviated_object_id() -> None:
    sha = "abc1234"
    assert contracts.resolve_baseline("BASELINE_COMMIT", sha) == sha


def test_resolver_returns_a_valid_full_object_id() -> None:
    sha = "a" * 40
    assert contracts.resolve_baseline("BASELINE_COMMIT", sha) == sha


def test_resolver_rejects_garbage_naming_the_key() -> None:
    with pytest.raises(contracts.ContractError) as raised:
        contracts.resolve_baseline("BASELINE_COMMIT", "not a sha")
    assert "BASELINE_COMMIT" in str(raised.value)
