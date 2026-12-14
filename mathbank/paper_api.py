"""Question basket and saved-paper routes for the MathBank workbench."""

import json
from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from mathbank.asset_lifecycle import serialize_asset_lifecycle
from mathbank.paper_archive import InvalidArchive, build_archive, paper_analysis, read_archive
from mathbank.database import FIGURE_SIZE_VALUES, Paper, PaperQuestion, Question, get_db
from mathbank.paper_layout import normalize_solution_space_cm, paper_question_overrides
from mathbank.question_ordering import sequence_mapping
from mathbank.question_references import export_reference_text, reference_payloads
from mathbank.question_types import normalize_section_order


class PaperInputError(ValueError):
    """Only user-facing, constant validation messages may leave this route."""


def _server_error():
    return JSONResponse(content={"status": "error", "message": "试卷操作失败，请检查数据库状态后重试。"}, status_code=500)


def create_paper_router(
    *,
    get_active_version_code: Callable[[], str],
    schedule_database_export: Callable[..., None],
    get_question_types: Callable[[], list] = list,
) -> APIRouter:
    """Attach the basket and paper history to the application's curriculum and export queue."""
    router = APIRouter()

    @router.get("/api/paper/questions")
    def get_paper_questions(ids: str = "", db: Session = Depends(get_db)):
        """获取指定 ID 列表的完整题目数据（组卷试题篮批量拉取）"""
        if not ids:
            return {"status": "success", "data": []}
        try:
            id_list = [int(i.strip()) for i in ids.split(",") if i.strip().isdigit()]
            if not id_list:
                return {"status": "success", "data": []}
            questions = db.query(Question).filter(Question.id.in_(id_list)).all()
            q_map = {q.id: q.to_dict(get_active_version_code()) for q in questions}
            refs_by_id = reference_payloads(db, questions)
            seq_map = sequence_mapping(db, id_list)
            result = [
                {**q_map[qid], "question_references": refs_by_id.get(qid, []), "seq_num": seq_map.get(qid)}
                for qid in id_list
                if qid in q_map
            ]
            return {"status": "success", "data": result}
        except Exception:
            return _server_error()

    @router.post("/api/paper/save")
    @serialize_asset_lifecycle
    def save_paper(payload: dict, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
        """保存动态引用或归档快照；只有动态引用计入 usage_count。"""
        try:
            if not isinstance(payload, dict):
                raise PaperInputError("试卷数据格式不正确。")
            archived = payload.get("archived", False)
            meta = payload.get("metadata", {})
            if not isinstance(meta, dict):
                meta = {}
            if (type(archived) is not bool or "archive" in payload or "archive" in meta
                    or "metadata_json" in payload or "archive_id" in payload):
                raise PaperInputError("归档快照只能由服务器生成。")
            title = str(payload.get("title", "未命名试卷")).strip()
            subtitle = str(payload.get("subtitle", "")).strip()
            paper_type = payload.get("paper_type", "exam")
            questions_payload = payload.get("questions", [])

            if not title or len(title) > 200 or len(subtitle) > 200:
                raise PaperInputError("试卷标题不能为空，且标题与副标题均不能超过 200 字。")
            if paper_type not in {"exam", "quiz", "exam_19"}:
                raise PaperInputError("不支持的试卷模板。")
            if not isinstance(questions_payload, list) or not questions_payload:
                raise PaperInputError("试卷中至少需要包含一道题目。")
            if len(questions_payload) > 200:
                raise PaperInputError("单份试卷不能超过 200 道题。")

            normalized_items = []
            question_overrides = {}
            seen_question_ids = set()
            for item in questions_payload:
                if not isinstance(item, dict):
                    raise PaperInputError("试卷题目数据格式不正确。")
                if "archive" in item or (archived and "question" in item):
                    raise PaperInputError("归档题目必须取自题库。")
                raw_id, raw_score = item.get("id"), item.get("score", 5)
                if not all(type(v) is int or (isinstance(v, str) and v.strip().isdecimal()) for v in (raw_id, raw_score)):
                    raise PaperInputError("试卷题目 ID 或分值格式不正确。")
                question_id, score = int(raw_id), int(raw_score)
                if not 0 < question_id < 2**63 or score < 0 or score > 100:
                    raise PaperInputError("题目 ID 或分值不在有效范围内。")
                if question_id in seen_question_ids:
                    raise PaperInputError("同一道题不能在一份试卷中重复出现。")
                seen_question_ids.add(question_id)
                normalized_items.append((question_id, score))
                overrides = paper_question_overrides(item)
                if overrides:
                    question_overrides[str(question_id)] = overrides

            if archived:
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            questions = db.query(Question).filter(
                Question.id.in_(seen_question_ids)
            ).all()
            question_map = {question.id: question for question in questions}
            missing_ids = sorted(seen_question_ids - set(question_map))
            if missing_ids:
                raise PaperInputError("试卷中包含已删除或不存在的题目。")

            if archived:
                for item, (qid, _) in zip(questions_payload, normalized_items):
                    current = question_map[qid]
                    stamp = current.created_at.isoformat() + 'Z' if current.created_at else None
                    if (('expected_revision' in item and (type(item['expected_revision']) is not int
                            or item['expected_revision'] != current.revision))
                            or item.get('expected_created_at', stamp) != stamp):
                        db.rollback()
                        return JSONResponse(status_code=409, content={'status': 'error',
                            'message': '题目在核验后发生变化，请重新加载卷面，核对后再归档。'})
            total_score = sum(score for _question_id, score in normalized_items)

            meta["show_secret"] = payload.get("show_secret", True)
            meta["show_notice"] = payload.get("show_notice", True)
            meta["section_order"] = normalize_section_order(payload.get("section_order", meta.get("section_order")))
            meta.pop("question_overrides", None)
            if question_overrides:
                meta["question_overrides"] = question_overrides
            if "solution_space_default" in payload:
                meta["solution_space_default"] = normalize_solution_space_cm(
                    payload["solution_space_default"], default=0 if paper_type == "exam_19" else 7,
                )

            if archived:
                if not all(type(meta[key]) is bool for key in ("show_secret", "show_notice")):
                    raise PaperInputError("试卷显示选项格式不正确。")
                meta["solution_space_default"] = normalize_solution_space_cm(
                    meta.get("solution_space_default"), default=0 if paper_type == "exam_19" else 7,
                )
                meta["archive"] = build_archive(
                    db, normalized_items, question_map, meta, paper_type, get_active_version_code(),
                    get_question_types(), title=title, subtitle=subtitle,
                )
            paper = Paper(
                title=title,
                subtitle=subtitle,
                paper_type=paper_type,
                total_score=total_score,
                metadata_json=json.dumps(meta, ensure_ascii=False, allow_nan=False)
            )
            db.add(paper)
            db.flush()

            for idx, (qid, score) in enumerate([] if archived else normalized_items):
                pq = PaperQuestion(
                    paper_id=paper.id,
                    question_id=qid,
                    order_index=idx + 1,
                    score=score
                )
                db.add(pq)
                question = question_map[qid]
                question.usage_count = (question.usage_count or 0) + 1

            paper_id = paper.id
            db.commit()
            schedule_database_export(background_tasks, operation="save_paper")
            return {"status": "success", "message": "试卷保存成功！", "paper_id": paper_id, "archived": archived}
        except (TypeError, ValueError, OverflowError) as e:
            db.rollback()
            return JSONResponse(
                content={"status": "error", "message": str(e) if isinstance(e, (PaperInputError, InvalidArchive)) else "试卷数据无效，请检查题目、分值与留白。"}, status_code=400
            )
        except Exception:
            db.rollback()
            return _server_error()

    @router.get("/api/papers")
    def list_papers(db: Session = Depends(get_db)):
        """获取所有历史试卷列表"""
        try:
            rows = (
                db.query(Paper, func.count(PaperQuestion.id))
                .outerjoin(PaperQuestion, PaperQuestion.paper_id == Paper.id)
                .group_by(Paper.id)
                .order_by(Paper.created_at.desc())
                .yield_per(10)
            )
            result = []
            for p, q_count in rows:
                d = p.to_dict()
                try:
                    archive = read_archive(p.metadata_json)
                except InvalidArchive:
                    d.pop("metadata_json", None)
                    d.update(archived=True, damaged=True, question_count=None)
                else:
                    d.update(archived=bool(archive), question_count=len(archive["questions"]) if archive else int(q_count))
                    if archive:
                        d.pop("metadata_json", None)
                result.append(d)
            return {"status": "success", "data": result}
        except Exception:
            return _server_error()

    @router.get("/api/papers/{paper_id}")
    def get_paper_detail(paper_id: int, db: Session = Depends(get_db)):
        """获取单张试卷的详细信息及关联题目列表（用于一键载入）"""
        try:
            paper = db.query(Paper).filter(Paper.id == paper_id).first()
            if not paper:
                return JSONResponse(content={"status": "error", "message": "试卷不存在"}, status_code=404)

            archive = read_archive(paper.metadata_json)
            result = paper.to_dict()
            result["archived"] = bool(archive)
            if archive:
                result.pop("metadata_json", None)
                result.update(archive["options"])
                result.update(questions=archive["questions"], section_order=archive["section_order"],
                              question_types=archive["question_types"], archive_digest=archive["digest"],
                              analysis=paper_analysis(archive["questions"]))
                return {"status": "success", "data": result}

            rows = (
                db.query(PaperQuestion, Question)
                .join(Question, Question.id == PaperQuestion.question_id)
                .filter(PaperQuestion.paper_id == paper_id)
                .order_by(PaperQuestion.order_index.asc())
                .all()
            )

            stored_meta = json.loads(paper.metadata_json or "{}")
            if not isinstance(stored_meta, dict):
                stored_meta = {}
            stored_overrides = stored_meta.get("question_overrides")
            if not isinstance(stored_overrides, dict):
                stored_overrides = {}
            if "solution_space_default" in stored_meta:
                result["solution_space_default"] = normalize_solution_space_cm(
                    stored_meta["solution_space_default"], default=0 if paper.paper_type == "exam_19" else 7,
                )

            def saved_overrides(question_id):
                entry = stored_overrides.get(str(question_id))
                if isinstance(entry, dict):
                    try:
                        return paper_question_overrides(entry)
                    except ValueError:
                        pass
                return {}

            questions_list = [
                {
                    **saved_overrides(question.id),
                    "id": question.id,
                    "score": paper_question.score,
                    "question": question.to_dict(get_active_version_code()),
                }
                for paper_question, question in rows
            ]

            result["questions"] = questions_list
            result["analysis"] = paper_analysis(questions_list)
            return {"status": "success", "data": result}
        except InvalidArchive:
            return JSONResponse(content={"status": "error", "message": "试卷元数据损坏，请从备份恢复。"}, status_code=409)
        except Exception:
            return _server_error()

    @router.delete("/api/papers/{paper_id}")
    @serialize_asset_lifecycle
    def delete_paper(paper_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
        """删除指定的历史试卷，并同步扣减关联题目的 usage_count"""
        try:
            paper = db.query(Paper).filter(Paper.id == paper_id).first()
            if not paper:
                return JSONResponse(content={"status": "error", "message": "试卷不存在"}, status_code=404)

            pqs = db.query(PaperQuestion).filter(PaperQuestion.paper_id == paper_id).all()
            reference_counts = {}
            for paper_question in pqs:
                reference_counts[paper_question.question_id] = (
                    reference_counts.get(paper_question.question_id, 0) + 1
                )
            questions = db.query(Question).filter(
                Question.id.in_(reference_counts)
            ).all()
            for question in questions:
                if question.usage_count:
                    question.usage_count = max(
                        0,
                        question.usage_count - reference_counts.get(question.id, 0),
                    )

            db.query(PaperQuestion).filter(PaperQuestion.paper_id == paper_id).delete()
            db.delete(paper)
            db.commit()
            schedule_database_export(background_tasks, operation="delete_paper")
            return {"status": "success", "message": "试卷记录已成功删除"}
        except Exception:
            db.rollback()
            return _server_error()

    return router

class PaperExportValidationError(ValueError):
    """Raised when a paper export request cannot describe a complete paper."""


def prepare_paper_export_questions(questions_input, db: Session, get_active_version_code: Callable[[], str]) -> list[dict]:
    """Validate an export cart and hydrate every referenced question in order."""
    if not isinstance(questions_input, list) or not questions_input:
        raise PaperExportValidationError("卷面为空，试卷中至少需要包含一道题目。")
    if len(questions_input) > 200:
        raise PaperExportValidationError("单份试卷不能超过 200 道题。")

    normalized_items = []
    seen_question_ids = set()
    for item in questions_input:
        if not isinstance(item, dict):
            raise PaperExportValidationError("试卷题目数据格式不正确。")
        raw_question_id = item.get("id")
        if isinstance(raw_question_id, bool):
            raise PaperExportValidationError("试卷中包含无效的题目 ID。")
        if isinstance(raw_question_id, int):
            question_id = raw_question_id
        elif isinstance(raw_question_id, str) and raw_question_id.strip().isdigit():
            question_id = int(raw_question_id.strip())
        else:
            raise PaperExportValidationError("试卷中包含无效的题目 ID。")
        if question_id <= 0:
            raise PaperExportValidationError("试卷中包含无效的题目 ID。")
        if question_id in seen_question_ids:
            raise PaperExportValidationError("同一道题不能在一份试卷中重复出现。")
        seen_question_ids.add(question_id)
        normalized_items.append((item, question_id))

    questions_db = db.query(Question).filter(
        Question.id.in_(seen_question_ids)
    ).all()
    question_map = {question.id: question.to_dict(get_active_version_code()) for question in questions_db}
    refs_by_id = reference_payloads(db, questions_db)
    if seen_question_ids - set(question_map):
        raise PaperExportValidationError("试卷中包含已删除或不存在的题目。")

    questions_data = []
    for item, question_id in normalized_items:
        question_data = dict(question_map[question_id])
        question_data["question_references"] = refs_by_id.get(question_id, [])
        question_data = export_reference_text(question_data)
        if item.get("figure_align"):
            question_data["figure_align"] = item.get("figure_align")
        if isinstance(item.get("figure_align_custom"), bool):
            question_data["figure_align_custom"] = item.get("figure_align_custom")
        if (
            isinstance(item.get("figure_size"), str)
            and item.get("figure_size") in FIGURE_SIZE_VALUES
        ):
            question_data["figure_size"] = item.get("figure_size")
        try:
            score = int(item.get("score", 5))
        except (TypeError, ValueError) as exc:
            raise PaperExportValidationError("试卷中包含无效的题目分值。") from exc
        export_item = {"question": question_data, "score": score}
        try:
            export_item.update(paper_question_overrides(item))
        except ValueError as exc:
            raise PaperExportValidationError(str(exc)) from exc
        questions_data.append(export_item)
    return questions_data
