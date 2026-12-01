"""`access.python_interpreter`의 스키마 규칙과 런타임 필터 규칙이 같다(최종 리뷰 5차 5번).

put·Periodic Check(스키마)가 통과시킨 값이 실행(필터)에서 실패하거나 그 반대가 되면 안 된다.
"""

import openbao_validation as ov
import pytest
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import python_interpreter_problem

CASES = [
    "/usr/bin/python3",
    "/usr/local/bin/python3.11",
    "/opt/py/bin/python",
    "/opt/python+x/bin/python",
    "python3",
    "/srv/semaphore/venv/bin/python",
    "/opt/Semaphore/bin/python",
    "/home/x/.venv/bin/python",
    "/home/x/.VENV/bin/python",
    "/tmp/py/python",
    "/TMP/py/python",
    "/var/tmp/py/python",
    "auto_silent",
    "/usr/bin/../bin/python",
    "/usr/bin/..",
    "/../python",
    "/usr/bin/python3; rm",
    "/usr/bin/pyth on",
    "/usr/bin/python3\n",
    "",
]


@pytest.mark.parametrize("value", CASES)
def test_schema_and_filter_agree_on_every_case(value):
    asset = {"description": "d", "access": {"python_interpreter": value}}
    schema_ok = ov.validate_document("inventory/assets/ns0001", asset) == []
    filter_ok = value != "" and python_interpreter_problem(value) is None
    assert schema_ok == filter_ok, (value, schema_ok, filter_ok)
