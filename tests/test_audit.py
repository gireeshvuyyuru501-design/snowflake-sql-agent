import json

from sqlagent.audit import AuditLog, verify_chain


def test_chain_verifies(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.write("sql_generated", "r1", sql="select 1")
    log.write("sql_allowed", "r1", sql="select 1 limit 200")
    log.write("answer_returned", "r1", row_count=1)
    assert verify_chain(log.path) == (True, None)


def test_editing_a_record_is_detected(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    for i in range(3):
        log.write("sql_generated", f"r{i}", sql=f"select {i}")
    lines = log.path.read_text().splitlines()
    record = json.loads(lines[1])
    record["sql"] = "select 'tampered'"
    lines[1] = json.dumps(record, sort_keys=True)
    log.path.write_text("\n".join(lines) + "\n")
    assert verify_chain(log.path) == (False, 2)


def test_deleting_a_record_is_detected(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    for i in range(3):
        log.write("sql_generated", f"r{i}", sql=f"select {i}")
    lines = log.path.read_text().splitlines()
    del lines[1]
    log.path.write_text("\n".join(lines) + "\n")
    ok, bad_line = verify_chain(log.path)
    assert not ok and bad_line == 2
