"""Self-contained saved papers. Never hydrate archive slots by live question ID."""
import hashlib
import json
from collections import Counter

from .paper_layout import paper_question_overrides
from .question_types import PAPER_TYPE_ORDER, custom_type_labels, paper_type_order


class InvalidArchive(ValueError):
    """A damaged snapshot must not silently become an empty/dynamic paper."""


def _digest(snapshot):
    data = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def build_archive(db, normalized_items, question_map, meta, paper_type, version_code, question_types, *, title, subtitle):
    """Freeze the DB fields, resolved reference evidence and layout under the writer lock."""
    # Keep offline asset traversal independent of ORM initialization.
    from .question_references import reference_payloads
    from .question_history import validate_snapshot_fields

    references = reference_payloads(db, list(question_map.values()))
    slots = []
    for qid, score in normalized_items:
        validate_snapshot_fields(question_map[qid])
        question = question_map[qid].to_dict(version_code)
        question["question_references"] = references.get(qid, [])
        if not (question["content"] or "").strip():
            raise InvalidArchive("空题干不能归档。")
        if paper_type == "exam_19" and question["question_type"] not in PAPER_TYPE_ORDER:
            raise InvalidArchive("高考 19 题模板不能归档自定义题型。")
        overrides = meta.get("question_overrides", {}).get(str(qid), {})
        slot = {"id": qid, "score": score, "question": question, **overrides}
        if not overrides:
            slot["solution_space"] = meta.get("solution_space_default", 0 if paper_type == "exam_19" else 7)
        slots.append(slot)
    labels = custom_type_labels(question_types)
    types = [{"value": value, "label": label} for value, label in labels.items()]
    order = paper_type_order([s["question"]["question_type"] for s in slots], paper_type, types, meta["section_order"])
    options = {"title": title, "subtitle": subtitle, "paper_type": paper_type,
               "show_secret": meta["show_secret"], "show_notice": meta["show_notice"],
               "solution_space_default": meta.get("solution_space_default", 0 if paper_type == "exam_19" else 7)}
    snapshot = {"version": 1, "questions": slots, "question_types": types, "section_order": order,
                "options": options}
    return {**snapshot, "digest": _digest(snapshot)}


def read_archive(metadata_json):
    """Return None for ordinary papers, including old papers without metadata."""
    try:
        meta = json.loads(metadata_json or "{}")
        if not isinstance(meta, dict) or "archive" not in meta:
            return None
        snapshot = meta["archive"]
        if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
            raise InvalidArchive
        digest = snapshot.pop("digest")
        if (not isinstance(snapshot.get("options"), dict) or not isinstance(snapshot.get("question_types"), list)
                or not isinstance(snapshot.get("section_order"), list) or _digest(snapshot) != digest):
            raise InvalidArchive
        slots = snapshot["questions"]
        if not isinstance(slots, list) or not 1 <= len(slots) <= 200:
            raise InvalidArchive
        seen = set()
        for slot in slots:
            qid = slot["id"]
            if (type(qid) is not int or qid <= 0 or qid in seen or slot["question"]["id"] != qid
                    or type(slot["score"]) is not int or not 0 <= slot["score"] <= 100):
                raise InvalidArchive
            paper_question_overrides(slot)
            seen.add(qid)
        snapshot["digest"] = digest
        return snapshot
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise InvalidArchive("试卷元数据或归档快照损坏，无法安全读取。") from exc


def archived_questions(metadata_json):
    """Asset owners for backup/retention. Propagate corruption instead of losing images."""
    archive = read_archive(metadata_json)
    if archive:
        for slot in archive["questions"]:
            yield slot["question"]


def paper_analysis(slots):
    """Count each confirmed knowledge point once per question, not AI suggestions."""
    types, difficulties, points = Counter(), Counter(), Counter()
    missing = 0
    for slot in slots:
        q = slot["question"]
        score = slot["score"]
        types[q.get("question_type") or "未分类"] += score
        difficulties[q.get("difficulty") or "未标注"] += score
        names = {p["name"] for p in q.get("knowledge_points", []) if p.get("status") == "confirmed" and p.get("name")}
        points.update(sorted(names))
        missing += not (q.get("answer_markdown") or "").strip()
    return {"type_scores": dict(types), "difficulty_scores": dict(difficulties),
            "knowledge_counts": dict(points), "missing_answers": missing}
