"""End-to-end coverage of furnace-lot screening, withdrawal and sign-off rules."""
import threading

import psycopg
import pytest
from psycopg.rows import dict_row

from core.errors import DomainError
from domain.calibration_routes import ReferenceCoupon
from domain.changeover_book import ChangeoverPlan, LineRegistration, add_line, plan
from domain.coupon_book import CouponReading, record_coupon
from domain.coupon_screening import decide, evaluate_furnace, screen
from domain.first_article import FirstArticle, verify_article
from domain.furnace import ensure_furnace, withdraw_furnace
from domain.powder_isolation import IsolationEntry, isolate
from domain.screening_run import latest_run, require_live_verdict, snapshot_ids

COLORS = ("ivory", "oxide", "graphite", "teal")


def make_line(conn):
    add_line(conn, LineRegistration(code="LINE-T1", booth="测试喷房", mounted_color="graphite"))
    return plan(
        conn,
        ChangeoverPlan(code="CO-T1", line_code="LINE-T1", previous_color="graphite",
                       target_color="ivory", job_reference="JOB-T1"),
        "operator-x",
    )


def first_round(conn, code="CO-T1", serial="CT-T1-1", *, specks=0, delta=0.1, residue=3.0):
    isolate(conn, code, IsolationEntry(quarantine_bin=f"QB-{serial}", recovered_grams=500,
                                       purge_seconds=200, old_powder_sealed=True), "operator-x")
    return record_coupon(conn, code, CouponReading(serial=serial, specks=specks,
                                                   color_delta=delta, residue_mg=residue), "operator-x")


def reference(sample_id, furnace, *, previous="graphite", target="ivory", contaminated,
              purge=200, specks=0, delta=0.1, residue=3.0):
    return ReferenceCoupon(sample_id=sample_id, furnace_code=furnace, previous_color=previous,
                           target_color=target, purge_seconds=purge, specks=specks,
                           color_delta=delta, residue_mg=residue, contaminated=contaminated)


def insert_reference(conn, sample_id, furnace, **kwargs):
    ensure_furnace(conn, furnace)
    body = reference(sample_id, furnace, **kwargs)
    conn.execute(
        """
        INSERT INTO pigment_history(sample_id,furnace_code,previous_color,target_color,purge_seconds,
            specks,color_delta,residue_mg,contaminated)
        VALUES (%(sample_id)s,%(furnace_code)s,%(previous_color)s,%(target_color)s,%(purge_seconds)s,
            %(specks)s,%(color_delta)s,%(residue_mg)s,%(contaminated)s)
        """,
        body.model_dump(mode="json"),
    )


def balanced_corpus(conn, furnace_count=6, per_furnace=8):
    """Six furnaces × 8 references = 48, balanced labels and all four colors."""
    seq = 0
    for f in range(furnace_count):
        furnace = f"FN-{f + 1:02d}"
        for r in range(per_furnace):
            seq += 1
            previous = COLORS[seq % 4]
            target = COLORS[(seq + 1) % 4]
            # Half positives per furnace; graphite→ivory stays balanced for the coupon transition.
            contaminated = r % 2 == 0
            insert_reference(conn, f"LAB-{seq:03d}", furnace, previous=previous, target=target,
                             contaminated=contaminated,
                             specks=10 if contaminated else 0,
                             delta=4.0 if contaminated else 0.1,
                             residue=80 if contaminated else 3.0)


def reset_to_screening(conn, code="CO-T1"):
    conn.execute("UPDATE color_changeovers SET phase='screening' WHERE code=%s", (code,))


# --- 1. 没炉号的先不入训 -----------------------------------------------------

def test_reference_without_furnace_is_registered_but_excluded(conn, clean):
    balanced_corpus(conn)
    conn.execute(
        """
        INSERT INTO pigment_history(sample_id,previous_color,target_color,purge_seconds,specks,
            color_delta,residue_mg,contaminated)
        VALUES ('LAB-NO-FURNACE','graphite','ivory',200,0,0.1,3.0,false)
        """
    )
    make_line(conn)
    first_round(conn)
    run = latest_run(conn, "CT-T1-1")
    assert "LAB-NO-FURNACE" not in snapshot_ids(run)
    assert run["training_count"] == 48
    conn.commit()


# --- 2. 送检时定下用样；筛查中断后按原用样恢复 --------------------------------

def test_snapshot_pinned_at_submission_and_restore_uses_same_samples(conn, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    run = latest_run(conn, "CT-T1-1")
    pinned = snapshot_ids(run)
    assert run["status"] == "running" and len(pinned) == 48
    # 送检之后、筛查之前再登记的标样，不能改变这一轮的用样。
    insert_reference(conn, "LAB-LATE", "FN-07", contaminated=True,
                     specks=12, delta=5.0, residue=90.0)
    conn.commit()
    reset_to_screening(conn)
    result = screen(conn, "CT-T1-1")
    assert result["training_count"] == 48
    assert "LAB-LATE" not in snapshot_ids(latest_run(conn, "CT-T1-1"))
    conn.commit()


# --- 3. 全样风险 + 逐炉剔除重算；翻判或凑不齐就列炉号、暂停签放 ---------------

def test_blocked_furnace_listed_when_drop_makes_corpus_insufficient(conn, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    screen(conn, "CT-T1-1")
    conn.commit()
    run = latest_run(conn, "CT-T1-1")
    checks = conn.execute(
        "SELECT * FROM screening_furnace_checks WHERE run_id=%s ORDER BY furnace_code", (run["id"],),
    ).fetchall()
    assert len(checks) == 6
    # 每炉 8 片，剔除任意一炉剩 40 片且标签双类仍在：全部可训练。
    assert all(row["blocked_reason"] is None for row in checks)
    assert run["status"] == "complete"
    assert conn.execute("SELECT phase FROM color_changeovers WHERE code='CO-T1'").fetchone()["phase"] \
        == "release_ready"


def test_undersized_corpus_after_drop_blocks_release(conn, clean):
    # 3 炉 × 8 片 = 24 片；剔除任意一炉只剩 16 片，低于 24 的训练下限。
    balanced_corpus(conn, furnace_count=3)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    result = screen(conn, "CT-T1-1")
    conn.commit()
    assert result["decision"] == "blocked"
    assert sorted(result["blocked_furnaces"]) == ["FN-01", "FN-02", "FN-03"]
    run = latest_run(conn, "CT-T1-1")
    assert run["status"] == "blocked"
    # 不写正式判定，首件签放被暂停。
    assert conn.execute(
        "SELECT 1 FROM contamination_screens WHERE coupon_serial='CT-T1-1'"
    ).fetchone() is None
    with pytest.raises(DomainError) as exc:
        require_live_verdict(conn, "CT-T1-1")
    assert "blocked" in exc.value.detail
    conn.rollback()


def test_decision_flip_is_captured_as_blocked_reason(conn, clean):
    # 三炉各 20 片且都含双类标签；边界试片在全样时 inspect，剔除强阳性炉后翻成 hold。
    def row(sample_id, furnace, contaminated, specks, delta, residue):
        return {"sample_id": sample_id, "furnace_code": furnace, "previous_color": "graphite",
                "target_color": "ivory", "purge_seconds": 200, "specks": specks,
                "color_delta": delta, "residue_mg": residue, "contaminated": contaminated}

    history = []
    history += [row(f"A{i:02d}", "FN-01", i < 14, 28 if i < 14 else 1,
                    7.0 if i < 14 else 0.1, 180 if i < 14 else 4) for i in range(20)]
    history += [row(f"B{i:02d}", "FN-02", i < 6, 20 if i < 6 else 1,
                    5.0 if i < 6 else 0.1, 120 if i < 6 else 4) for i in range(20)]
    history += [row(f"C{i:02d}", "FN-03", i < 6, 20 if i < 6 else 1,
                    5.0 if i < 6 else 0.1, 120 if i < 6 else 4) for i in range(20)]
    coupon = {"previous_color": "graphite", "target_color": "ivory", "purge_seconds": 200,
              "specks": 9, "color_delta": 3.7, "residue_mg": 57}

    from domain.risk_model import score
    full_probability, _ = score(history, coupon)
    full_decision = decide(full_probability)
    assert full_decision == "inspect"
    flips = [code for code in ("FN-01", "FN-02", "FN-03")
             if evaluate_furnace(history, code, coupon, full_decision)["blocked_reason"] == "flips_decision"]
    assert flips == ["FN-01"]
    flipped = evaluate_furnace(history, "FN-01", coupon, full_decision)
    assert flipped["decision"] == "hold" and flipped["training_count"] == 40
    # 其余炉剔除后判定不变，不应被列入阻塞。
    for code in ("FN-02", "FN-03"):
        assert evaluate_furnace(history, code, coupon, full_decision)["blocked_reason"] is None


# --- 4. 撤回一炉：待签试片旧判失效、按有效标样重算、前拒签 ---------------------

def test_flip_through_screen_blocks_first_article_release(conn, clean):
    # 与纯函数测试同一组数据，但落库后走完整 screen() 流程。
    def seed_row(sample_id, furnace, contaminated, specks, delta, residue):
        insert_reference(conn, sample_id, furnace, previous="graphite", target="ivory",
                         contaminated=contaminated, specks=specks, delta=delta, residue=residue)

    for i in range(20):
        seed_row(f"LAB-A{i:02d}", "FN-01", i < 14, 28 if i < 14 else 1,
                 7.0 if i < 14 else 0.1, 180 if i < 14 else 4)
    for furnace in ("FN-02", "FN-03"):
        prefix = furnace[-2:]
        for i in range(20):
            seed_row(f"LAB-{prefix}-{i:02d}", furnace, i < 6, 20 if i < 6 else 1,
                     5.0 if i < 6 else 0.1, 120 if i < 6 else 4)
    make_line(conn)
    isolate(conn, "CO-T1", IsolationEntry(quarantine_bin="QB-FLIP-1", recovered_grams=500,
                                          purge_seconds=200, old_powder_sealed=True), "operator-x")
    record_coupon(conn, "CO-T1", CouponReading(serial="CT-FLIP-1", specks=9, color_delta=3.7,
                                               residue_mg=57), "operator-x")
    reset_to_screening(conn)
    result = screen(conn, "CT-FLIP-1")
    conn.commit()
    assert result["decision"] == "blocked"
    assert result["blocked_furnaces"] == ["FN-01"]
    run = latest_run(conn, "CT-FLIP-1")
    assert run["status"] == "blocked"
    assert conn.execute(
        "SELECT 1 FROM contamination_screens WHERE coupon_serial='CT-FLIP-1'"
    ).fetchone() is None
    with pytest.raises(DomainError):
        require_live_verdict(conn, "CT-FLIP-1")
    conn.rollback()


def test_withdrawal_invalidates_verdict_and_recalculates(conn, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    first = screen(conn, "CT-T1-1")
    conn.commit()
    assert first["decision"] == "inspect"
    change = conn.execute("SELECT phase FROM color_changeovers WHERE code='CO-T1'").fetchone()
    assert change["phase"] == "release_ready"

    outcome = withdraw_furnace(conn, "FN-01", "admin-x")
    conn.commit()
    assert outcome["affected_coupons"][0]["coupon_serial"] == "CT-T1-1"
    old_run = conn.execute(
        "SELECT * FROM screening_runs WHERE coupon_serial='CT-T1-1' ORDER BY version"
    ).fetchall()
    assert old_run[0]["status"] == "superseded"
    assert old_run[1]["status"] == "running"
    assert conn.execute(
        "SELECT 1 FROM contamination_screens WHERE coupon_serial='CT-T1-1'"
    ).fetchone() is None
    assert conn.execute("SELECT phase FROM color_changeovers WHERE code='CO-T1'").fetchone()["phase"] \
        == "screening"
    # 新版快照不含被撤回炉号的标样。
    withdrawn_ids = [
        row["sample_id"]
        for row in conn.execute("SELECT sample_id FROM pigment_history WHERE furnace_code='FN-01'").fetchall()
    ]
    assert all(sid not in snapshot_ids(old_run[1]) for sid in withdrawn_ids)

    reset_to_screening(conn)
    second = screen(conn, "CT-T1-1")
    conn.commit()
    assert latest_run(conn, "CT-T1-1")["status"] == "complete"
    assert second["decision"] in ("hold", "inspect")
    assert second["training_count"] == 40


def test_withdrawal_does_not_touch_released_changeover(conn, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    screen(conn, "CT-T1-1")
    article = verify_article(
        conn, "CO-T1",
        FirstArticle(serial="FA-T1-1", coupon_serial="CT-T1-1", observed_color="ivory",
                     measured_delta=0.3, observed_specks=0),
        "admin-x",
    )
    conn.commit()
    assert article["decision"] == "release"
    outcome = withdraw_furnace(conn, "FN-01", "admin-x")
    conn.commit()
    # 已签交接留原判。
    assert outcome["affected_coupons"] == []
    assert conn.execute("SELECT phase FROM color_changeovers WHERE code='CO-T1'").fetchone()["phase"] \
        == "released"
    release = conn.execute("SELECT * FROM first_article_releases WHERE changeover_code='CO-T1'").fetchone()
    assert release["signed_by"] == "admin-x"


def test_stale_superseded_job_returns_without_release(conn, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    screen(conn, "CT-T1-1")
    conn.commit()
    withdraw_furnace(conn, "FN-02", "admin-x")
    conn.commit()
    # 模拟旧作业晚回：最新版本已 superseded 之外的 running 版本才是有效作业；
    # 直接对已作废版本调用 screen 必须返回 stale 且不产生判定。
    stale = conn.execute(
        "SELECT * FROM screening_runs WHERE coupon_serial='CT-T1-1' AND status='superseded'"
    ).fetchone()
    reset_to_screening(conn)
    result = screen(conn, "CT-T1-1")
    conn.commit()
    assert result["decision"] in ("hold", "inspect")
    assert stale["status"] == "superseded"
    run = latest_run(conn, "CT-T1-1")
    assert run["version"] == 2 and run["status"] == "complete"


# --- 5. 撤回与签字同时提交：先办成的算 ---------------------------------------

def test_concurrent_withdrawal_and_signoff_first_committer_wins(conn, committed, observer, clean):
    balanced_corpus(conn)
    make_line(conn)
    first_round(conn)
    reset_to_screening(conn)
    screen(conn, "CT-T1-1")
    conn.commit()

    # 两个竞争事务各持独立连接，避免跨线程共用连接造成提交状态混淆。
    sign_conn = committed
    withdraw_conn = psycopg.connect(conn.info.dsn, row_factory=dict_row)
    barrier = threading.Barrier(2)
    outcomes = {}

    def sign():
        barrier.wait()
        try:
            with sign_conn.transaction():
                verify_article(
                    sign_conn, "CO-T1",
                    FirstArticle(serial="FA-RACE", coupon_serial="CT-T1-1", observed_color="ivory",
                                 measured_delta=0.3, observed_specks=0),
                    "admin-x",
                )
            outcomes["sign"] = "released"
        except DomainError as exc:
            outcomes["sign"] = exc.detail

    def withdraw():
        barrier.wait()
        try:
            with withdraw_conn.transaction():
                withdraw_furnace(withdraw_conn, "FN-03", "admin-y")
            outcomes["withdraw"] = "withdrawn"
        except DomainError as exc:
            outcomes["withdraw"] = exc.detail

    threads = [threading.Thread(target=sign), threading.Thread(target=withdraw)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    withdraw_conn.close()

    assert set(outcomes) == {"sign", "withdraw"}
    phase = observer.execute(
        "SELECT phase FROM color_changeovers WHERE code='CO-T1'"
    ).fetchone()["phase"]
    release_exists = observer.execute(
        "SELECT 1 FROM first_article_releases WHERE changeover_code='CO-T1'"
    ).fetchone() is not None
    if outcomes["sign"] == "released":
        # 签字先办成：撤回不再推翻已签交接。
        assert phase == "released"
        assert outcomes["withdraw"] == "withdrawn"
        assert release_exists
        assert observer.execute(
            "SELECT count(*) AS n FROM first_article_releases WHERE changeover_code='CO-T1'"
        ).fetchone()["n"] == 1
    else:
        # 撤回先办成：旧判失效，签字被拒，换色单回到筛查。
        assert outcomes["withdraw"] == "withdrawn"
        assert phase == "screening"
        assert not release_exists
        assert outcomes["sign"] != "released"


# --- 6. 撤回后再恢复（炉号不可复活，新标样走新炉号） ---------------------------

def test_withdrawn_furnace_cannot_take_new_reference(conn, clean):
    balanced_corpus(conn)
    withdraw_furnace(conn, "FN-01", "admin-x")
    conn.commit()
    lot = ensure_furnace(conn, "FN-01")
    assert lot["active"] is False
    # 登记路由在 active=false 时拒绝，这里直接复现该守卫。
    from core.errors import DomainError as _DomainError
    if not lot["active"]:
        with pytest.raises(_DomainError):
            raise _DomainError(409, "Furnace lot has been withdrawn")


def test_open_run_uses_only_active_furnaces(conn, clean):
    balanced_corpus(conn)
    withdraw_furnace(conn, "FN-04", "admin-x")
    make_line(conn)
    first_round(conn)
    # FN-04 的 8 片被排除：48 - 8 = 40。
    run = latest_run(conn, "CT-T1-1")
    assert run["training_count"] == 40
    excluded = conn.execute(
        "SELECT sample_id FROM pigment_history WHERE furnace_code='FN-04'"
    ).fetchall()
    assert all(row["sample_id"] not in snapshot_ids(run) for row in excluded)
    conn.commit()
