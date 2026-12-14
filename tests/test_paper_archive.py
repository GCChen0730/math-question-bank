"""Regression tests for server-owned saved paper snapshots (synthetic data only)."""
import io
import json
import shutil
import subprocess
import zipfile
from unittest.mock import patch

import pytest

import main
from frontend_sources import read_paper_source
from mathbank.database import Paper, PaperQuestion, Question
from mathbank.paper_archive import InvalidArchive, archived_questions, paper_analysis

HEADERS = {"X-Local-Token": main.LOCAL_TOKEN}


def _create_question(db):
    q = Question(content="归档题干 $x$", answer_markdown="原解析", review="原评析",
                 question_type="detailed_answer", difficulty="normal")
    db.add(q)
    db.commit()
    return q


def _save(client, qid, **options):
    return client.post("/api/paper/save", headers=HEADERS, json={
        "title": "历史测验", "archived": True, "solution_space_default": 2,
        "questions": [{"id": qid, "score": 0, "solution_space_lines": 0}], **options})


def test_archived_paper_survives_edit_delete_and_all_exports(client, db_session):
    q = _create_question(db_session)
    qid = q.id
    saved = _save(client, qid)
    assert saved.status_code == 200, saved.text
    pid = saved.json()["paper_id"]
    assert db_session.query(PaperQuestion).count() == 0
    assert db_session.get(Question, qid).usage_count == 0
    assert list(archived_questions(db_session.get(Paper, pid).metadata_json))[0]["review"] == "原评析"
    listing = client.get("/api/papers").json()["data"][0]
    assert listing["archived"] and listing["question_count"] == 1
    assert "metadata_json" not in listing and "归档题干" not in json.dumps(listing, ensure_ascii=False)
    dynamic = _save(client, qid, archived=False).json()["paper_id"]
    assert db_session.get(Question, qid).usage_count == 1
    assert list(archived_questions(db_session.get(Paper, dynamic).metadata_json)) == []
    q.content = "已改题干"
    db_session.commit()
    assert client.get(f"/api/papers/{dynamic}").json()["data"]["questions"][0]["question"]["content"] == "已改题干"
    assert client.delete(f"/api/questions/{qid}", headers=HEADERS).status_code == 200
    assert client.get(f"/api/papers/{dynamic}").json()["data"]["questions"] == []
    detail = client.get(f"/api/papers/{pid}").json()["data"]
    assert detail["questions"][0]["question"]["content"] == "归档题干 $x$"
    assert detail["solution_space_default"] == 2
    assert detail["questions"][0]["solution_space_lines"] == detail["total_score"] == 0
    assert detail["analysis"]["difficulty_scores"] == {"normal": 0}
    assert detail["analysis"]["missing_answers"] == 0
    payload = {"archive_id": pid, "archive_digest": detail["archive_digest"], "title": "伪造标题"}
    with patch("main._prepare_paper_export_questions", side_effect=AssertionError("live lookup")):
        res = client.post("/api/paper/export/tex", headers=HEADERS, json=payload)
        assert res.status_code == 200, res.text
        with zipfile.ZipFile(io.BytesIO(res.content)) as package:
            text = package.read("试卷正文.tex").decode()
            assert "归档题干" in text and "伪造标题" not in text and "原解析" not in text
            assert "原解析" in package.read("参考答案与解析.tex").decode()
        with patch("main.compile_tex_to_pdf", return_value=(b"%PDF-1.7 mock", "")) as compile_pdf:
            for target in ("pdf", "bundle"):
                assert client.post(f"/api/paper/export/{target}", headers=HEADERS, json=payload).status_code == 200
            assert "归档题干" in compile_pdf.call_args.args[0]
        with patch("main.build_word_document", return_value=(b"mock", {})) as build_word:
            assert client.post("/api/paper/export/word", headers=HEADERS, json=payload).status_code == 200
            assert build_word.call_args.args[3][0]["question"]["answer_markdown"] == "原解析"
    assert client.delete(f"/api/papers/{pid}", headers=HEADERS).status_code == 200
    assert client.post("/api/paper/export/tex", headers=HEADERS, json=payload).status_code == 400


def test_archive_rejects_client_snapshots_and_corruption(client, db_session):
    q = _create_question(db_session)
    for values in ({"metadata": {"archive": {}}}, {"archive": {}}, {"archived": 1},
                   {"metadata_json": "{}"}, {"questions": [{"id": q.id, "question": {}}]}):
        assert _save(client, q.id, **values).status_code == 400
    for stale in ({'expected_revision': 2}, {'expected_created_at': 'old'}):
        assert _save(client, q.id, questions=[{'id': q.id, **stale}]).status_code == 409
    assert db_session.query(Paper).count() == 0
    pid = _save(client, q.id).json()["paper_id"]
    dynamic = _save(client, q.id, archived=False).json()["paper_id"]
    for payload in ({"archive_id": dynamic}, {"archive_id": True}, {"archive_id": pid, "questions": []},
                    {"archive_id": pid, "archive_digest": "stale"}, {"archive": {}}):
        assert client.post("/api/paper/export/tex", headers=HEADERS, json=payload).status_code == 400
    paper = db_session.get(Paper, pid)
    meta = json.loads(paper.metadata_json)
    meta["archive"]["questions"][0]["question"]["content"] = "修改"
    paper.metadata_json = json.dumps(meta)
    db_session.commit()
    with pytest.raises(InvalidArchive):
        list(archived_questions(paper.metadata_json))
    assert client.get(f"/api/papers/{pid}").status_code == 409
    assert client.post("/api/paper/export/tex", headers=HEADERS, json={"archive_id": pid}).status_code == 400
    assert any(p.get("damaged") for p in client.get("/api/papers").json()["data"])


def test_paper_errors_are_sanitized(client, db_session):
    q = _create_question(db_session)
    private = "PRIVATE_FAIL_MARKER"
    with patch("main.build_latex_document", side_effect=RuntimeError(private)):
        res = client.post("/api/paper/export/tex", headers=HEADERS, json={"questions": [{"id": q.id}]})
        assert res.status_code == 500 and private not in res.text
    assert private not in _save(client, q.id, questions=[{"id": private}]).text
    with patch.object(db_session, "query", side_effect=RuntimeError(private)):
        res = client.get("/api/papers")
        assert res.status_code == 500 and private not in res.text


def test_analysis_uses_only_confirmed_points():
    points = [{"name": "导数", "status": "confirmed"}, {"name": "极值", "status": "suggested"}]
    result = paper_analysis([{"question": {"knowledge_points": points}, "score": 9}])
    assert result["knowledge_counts"] == {"导数": 1}
    assert result["missing_answers"] == 1


def test_preview_does_not_load_archive_into_cart_or_export_live_ids():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    source = read_paper_source()
    script = r'''
const assert = require('node:assert/strict');
const paper = {archived:true, id:3, archive_digest:'valid', questions:[{id:7}]};
let preview = null, payload = null;
const window = {PaperStore: {cart:[{id:5}]}, open(){return null;}};
function showSavedPaperPreview(p) { preview=p; }
function setPdfTabLoadingState() {}
function beginPaperAction(){return true;}
function finishPaperAction(){}
async function fetch(url, options){
 if (options) {payload=JSON.parse(options.body);return {ok:false,json:async()=>({})};}
 return {json:async()=>({status:'success',data:paper})};
}
''' + source[source.index('    window.loadSavedPaper = async function'):source.index('    // Dynamic Helper utilities')] + r'''
(async()=>{
  await window.loadSavedPaper(3);
  assert.equal(preview,paper);
  assert.deepEqual(window.PaperStore.cart,[{id:5}]);
  await window.quickExportPaperPdf(3);
  assert.deepEqual(payload,{archive_id:3,archive_digest:'valid'});
})().catch(e=>{console.error(e); process.exitCode=1;});
'''
    subprocess.run([node, "-"], input=script, encoding="utf-8", check=True)
